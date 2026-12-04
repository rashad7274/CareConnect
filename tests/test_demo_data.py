"""The full demo data set (python seed.py) must obey the same rules as the application.

Run from the project folder:  python -m unittest discover tests -v
"""

import json
import os
import tempfile
import unittest

from base import CareConnectTestCase
from app import create_app
from db import connect
from ews import HIGH_RISK, calculate_ews
import seed


class DemoDataTestCase(CareConnectTestCase):
    def setUp(self):
        handle, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        conn = connect(self.db_path)
        seed.seed(conn, demo=True)
        conn.close()
        self.app = create_app({"DATABASE": self.db_path, "TESTING": True, "SECRET_KEY": "test"})
        self.client = self.app.test_client()
        self.conn = self.db()

    def tearDown(self):
        self.conn.close()
        super().tearDown()

    def rows(self, sql, *args):
        return self.conn.execute(sql, args).fetchall()

    def switch(self, username):
        self.client.post("/api/logout")
        self.assertEqual(self.login(username).status_code, 200, username)

    # --- data rules ------------------------------------------------------------

    def test_every_department_has_staff_and_patients(self):
        departments = [r["name"] for r in self.rows("SELECT name FROM departments WHERE is_clinical = 1")]
        self.assertEqual(len(departments), 7)
        for dept in departments:
            with self.subTest(dept):
                doctors = self.rows("SELECT COUNT(*) FROM users WHERE role='Doctor' AND is_active=1 AND department=?", dept)
                nurses = self.rows("SELECT COUNT(*) FROM users WHERE role='Nurse' AND is_active=1 AND department=?", dept)
                patients = self.rows("SELECT COUNT(*) FROM patients WHERE status='Admitted' AND department=?", dept)
                handovers = self.rows("SELECT COUNT(*) FROM handovers WHERE department=?", dept)
                self.assertGreaterEqual(doctors[0][0], 2)
                self.assertGreaterEqual(nurses[0][0], 1)
                self.assertGreaterEqual(patients[0][0], 3)
                self.assertGreaterEqual(handovers[0][0], 1)

    def test_admitted_patients_are_consistent(self):
        for p in self.rows("""SELECT p.full_name, p.department, b.department AS bed_dept, d.role, d.is_active,
                                     d.department AS doctor_dept
                              FROM patients p JOIN beds b ON b.id = p.bed_id
                              JOIN users d ON d.id = p.attending_doctor_id WHERE p.status = 'Admitted'"""):
            with self.subTest(p["full_name"]):
                self.assertEqual(p["bed_dept"], p["department"])
                self.assertEqual((p["role"], p["is_active"], p["doctor_dept"]), ("Doctor", 1, p["department"]))

    def test_discharged_patients(self):
        rows = self.rows("SELECT admitted_at, discharged_at, discharged_by FROM patients WHERE status='Discharged'")
        self.assertGreaterEqual(len(rows), 4)
        for r in rows:
            self.assertGreater(r["discharged_at"], r["admitted_at"])
            self.assertIsNotNone(r["discharged_by"])

    def test_vitals_scores_and_variety(self):
        risks = set()
        for v in self.rows("SELECT * FROM vitals"):
            self.assertEqual(v["ews"], calculate_ews(v["temperature"], v["pulse"], v["systolic"], v["spo2"], v["resp_rate"]))
            risks.add("High" if v["ews"] >= 7 else "Medium" if v["ews"] >= 5 else "Low")
        self.assertEqual(risks, {"Low", "Medium", "High"})

    def test_acknowledgements_are_valid(self):
        for a in self.rows("""SELECT v.ews, v.recorded_at, a.acknowledged_at, d.department AS doc_dept,
                                     p.department AS pat_dept, d.role
                              FROM alert_acks a JOIN vitals v ON v.id = a.vital_id
                              JOIN patients p ON p.id = v.patient_id JOIN users d ON d.id = a.doctor_id"""):
            self.assertGreaterEqual(a["ews"], HIGH_RISK)
            self.assertEqual((a["role"], a["doc_dept"]), ("Doctor", a["pat_dept"]))
            self.assertGreater(a["acknowledged_at"], a["recorded_at"])

    def test_reviews_follow_the_rules(self):
        for r in self.rows("""SELECT r.decision, r.comment, r.reviewed_at, rv.department AS rv_dept,
                                     au.department AS au_dept, rv.id AS rv_id, au.id AS au_id
                              FROM note_reviews r JOIN soap_notes n ON n.id = r.note_id
                              JOIN users rv ON rv.id = r.reviewer_id JOIN users au ON au.id = n.author_id"""):
            self.assertEqual(r["rv_dept"], r["au_dept"])
            self.assertNotEqual(r["rv_id"], r["au_id"])
            if r["decision"] == "Returned":
                self.assertTrue(r["comment"].strip())

    def test_note_status_matches_history(self):
        statuses = set()
        for n in self.rows("SELECT * FROM soap_notes"):
            statuses.add(n["status"])
            latest = self.conn.execute(
                "SELECT decision FROM note_reviews WHERE note_id=? ORDER BY reviewed_at DESC LIMIT 1", (n["id"],)
            ).fetchone()
            if n["status"] in ("Approved", "Returned"):
                self.assertEqual(latest["decision"], n["status"])
            if n["status"] != "Draft":
                self.assertIsNotNone(n["submitted_at"])
            if n["status"] == "Submitted":
                self.assertTrue(all(n[s] for s in ("subjective", "objective", "assessment", "plan")))
        self.assertEqual(statuses, {"Draft", "Submitted", "Approved", "Returned"})

    def test_every_submitted_note_has_a_reviewer(self):
        for n in self.rows("""SELECT n.id, n.author_id, a.department FROM soap_notes n JOIN users a ON a.id = n.author_id
                              WHERE n.status = 'Submitted'"""):
            reviewers = self.conn.execute(
                "SELECT COUNT(*) FROM users WHERE role='Doctor' AND is_active=1 AND department=? AND id!=?",
                (n["department"], n["author_id"]),
            ).fetchone()[0]
            self.assertGreater(reviewers, 0, n["id"])

    def test_saved_handovers(self):
        rows = self.rows("SELECT * FROM handovers")
        self.assertGreaterEqual(len(rows), 10)
        for h in rows:
            snap = json.loads(h["snapshot_json"])
            self.assertEqual(snap["generated_at"], h["created_at"])
            self.assertEqual(snap["counts"]["patients"], len(snap["patients"]))

    # --- the pages' APIs work on the demo data -------------------------------

    def test_every_role_can_use_its_pages(self):
        for user in ("dr.anwar", "dr.nasrin", "dr.shirin", "dr.imran"):
            with self.subTest(user):
                self.switch(user)
                for url in ("/api/dashboard", "/api/alerts", "/api/reviews/queue", "/api/handovers", "/api/nav-counts"):
                    self.assertEqual(self.client.get(url).status_code, 200, url)
        for user in ("nurse.rina", "nurse.jamal", "admin.faruk"):
            self.switch(user)
            self.assertEqual(self.client.get("/api/beds").status_code, 200)

    def test_review_queues(self):
        self.switch("dr.nasrin")
        queue = [n["patient_name"] for n in self.client.get("/api/reviews/queue").get_json()["notes"]]
        self.assertIn("P. Barua", queue)      # dr.anwar's note: any other Medicine doctor may review
        self.assertIn("H. Rahman", queue)
        self.switch("dr.shirin")
        queue = [n["patient_name"] for n in self.client.get("/api/reviews/queue").get_json()["notes"]]
        self.assertEqual(sorted(queue), ["A. Hossain", "D. Roy", "R. Begum", "S. Khatun"])
        self.switch("dr.anwar")
        queue = self.client.get("/api/reviews/queue").get_json()["notes"]
        self.assertGreaterEqual(len(queue), 5)
        resubmitted = next(n for n in queue if n["patient_name"] == "T. Roy")
        self.assertEqual(resubmitted["latest_review"]["decision"], "Returned")   # shows review history

    def test_dashboards_show_open_alerts(self):
        self.switch("dr.anwar")
        names = {a["full_name"] for a in self.client.get("/api/alerts").get_json()["alerts"]}
        self.assertEqual(names, {"R. Khan", "H. Rahman"})
        self.switch("dr.shirin")
        names = {a["full_name"] for a in self.client.get("/api/alerts").get_json()["alerts"]}
        self.assertEqual(names, {"R. Begum"})

    def test_new_handover_marks_stale_vitals(self):
        self.switch("nurse.rina")
        snap = self.client.post("/api/handovers", json={"department": "Medicine", "shift": "Evening"}
                                ).get_json()["handover"]["snapshot"]
        akter = next(p for p in snap["patients"] if p["full_name"] == "L. Akter")
        self.assertTrue(akter["latest_vital"]["stale"])


if __name__ == "__main__":
    unittest.main()
