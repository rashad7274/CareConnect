"""Tests for UC-09 shift handover summaries.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest
from datetime import datetime, timedelta, timezone

from base import CareConnectTestCase

HIGH = {"temperature": 38.6, "pulse": 112, "systolic": 98, "diastolic": 62, "spo2": 93, "resp_rate": 24}
FULL = {"subjective": "S", "objective": "O", "assessment": "Improving", "plan": "Continue antibiotics"}


class HandoverTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.beds = {row["bed_id"]: row["id"] for row in conn.execute(
            "SELECT id, bed_id FROM patients WHERE status = 'Admitted'")}
        conn.close()
        self.login("nurse.sadia")

    def as_user(self, username):
        self.client.post("/api/logout")
        self.login(username)

    def create(self, shift="Morning", **extra):
        return self.client.post("/api/handovers", json={"department": "Medicine", "shift": shift, **extra})

    def snapshot(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        return response.get_json()["handover"]["snapshot"]

    def row(self, snapshot, bed):
        return next(p for p in snapshot["patients"] if p["bed_id"] == bed)

    # --- permissions ---------------------------------------------------------

    def test_roles(self):
        self.as_user("admin.tahmina")
        self.assertEqual(self.create().status_code, 403)
        self.assertEqual(self.client.get("/api/handovers").status_code, 403)
        self.as_user("dr.anwar")
        self.assertEqual(self.create().status_code, 201)
        self.client.post("/api/logout")
        self.assertEqual(self.client.get("/api/handovers").status_code, 401)

    def test_view_any_department_create_only_own(self):
        handover_id = self.create().get_json()["handover"]["id"]
        self.assertEqual(self.create(department="Surgery").status_code, 403)
        self.as_user("dr.imran")  # Surgery: may view Medicine's handovers, not create them
        self.assertEqual(self.client.get(f"/api/handovers/{handover_id}").status_code, 200)
        self.assertEqual(self.client.get("/api/handovers").get_json()["handovers"], [])  # own default
        listed = self.client.get("/api/handovers?department=Medicine").get_json()["handovers"]
        self.assertEqual([h["id"] for h in listed], [handover_id])
        self.assertEqual(self.client.get("/api/handovers?department=Dermatology").status_code, 400)

    def test_validation(self):
        self.assertEqual(self.create(shift="Lunch").status_code, 400)
        self.assertEqual(self.create(department="Dermatology").status_code, 400)
        self.assertEqual(self.client.get("/api/handovers/999").status_code, 404)

    # --- content -------------------------------------------------------------

    def test_summary_from_database(self):
        response = self.create()
        handover = response.get_json()["handover"]
        self.assertEqual((handover["department"], handover["shift"], handover["created_by"]),
                         ("Medicine", "Morning", "Sadia Akter"))
        snap = handover["snapshot"]
        self.assertEqual(snap["counts"], {"patients": 8, "high_ews": 1, "unacknowledged_alerts": 1,
                                          "notes_awaiting": 0})
        # Highest EWS first, patients without vitals last.
        self.assertEqual(snap["patients"][0]["bed_id"], "B11")
        self.assertIsNone(snap["patients"][-1]["latest_vital"])
        b11 = self.row(snap, "B11")
        self.assertEqual((b11["latest_vital"]["ews"], b11["latest_vital"]["recorded_by"]), (11, "Sadia Akter"))
        self.assertFalse(b11["latest_vital"]["stale"])
        self.assertEqual(b11["unacknowledged_alerts"], 1)

    def test_acknowledged_alert_shown(self):
        self.as_user("dr.anwar")
        vital_id = self.client.get("/api/alerts").get_json()["alerts"][0]["vital_id"]
        self.client.post(f"/api/alerts/{vital_id}/ack")
        b11 = self.row(self.snapshot(), "B11")
        self.assertEqual(b11["unacknowledged_alerts"], 0)
        self.assertEqual(b11["latest_vital"]["acknowledged_by"], "Dr. Anwar Rahman")

    def test_stale_vital_marked(self):
        old = (datetime.now(timezone.utc) - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = self.db()
        conn.execute("UPDATE vitals SET recorded_at = %s WHERE patient_id = %s", (old, self.beds["B06"]))
        conn.commit()
        conn.close()
        b06 = self.row(self.snapshot(), "B06")
        self.assertTrue(b06["latest_vital"]["stale"])
        self.assertEqual(b06["latest_vital"]["recorded_at"], old)

    def test_approved_and_pending_notes(self):
        self.as_user("dr.farhana")
        first = self.client.post("/api/notes", json={"patient_id": self.beds["B03"], **FULL}).get_json()["note"]
        self.client.post(f"/api/notes/{first['id']}/submit")
        second = self.client.post("/api/notes", json={"patient_id": self.beds["B03"], **FULL}).get_json()["note"]
        self.client.post(f"/api/notes/{second['id']}/submit")
        self.as_user("dr.anwar")
        note = self.client.get(f"/api/notes/{first['id']}").get_json()["note"]
        self.client.post(f"/api/notes/{first['id']}/review",
                         json={"decision": "Approved", "comment": "", "updated_at": note["updated_at"]})

        snap = self.snapshot()
        b03 = self.row(snap, "B03")
        self.assertEqual(b03["approved_note"]["id"], first["id"])
        self.assertEqual(b03["approved_note"]["approved_by"], "Dr. Anwar Rahman")
        self.assertEqual(b03["approved_note"]["plan"], "Continue antibiotics")
        self.assertFalse(b03["approved_note"]["stale"])
        self.assertEqual(b03["pending_notes"], 1)
        self.assertEqual(snap["counts"]["notes_awaiting"], 1)

    def test_saved_snapshot_does_not_change(self):
        handover_id = self.create().get_json()["handover"]["id"]
        self.as_admin("post", f"/api/patients/{self.beds['B01']}/discharge")
        saved = self.client.get(f"/api/handovers/{handover_id}").get_json()["handover"]
        self.assertEqual(saved["snapshot"]["counts"]["patients"], 8)
        self.assertEqual(self.snapshot()["counts"]["patients"], 7)

    def test_history_newest_first(self):
        first = self.create("Morning").get_json()["handover"]["id"]
        second = self.create("Evening").get_json()["handover"]["id"]
        listed = self.client.get("/api/handovers").get_json()["handovers"]
        self.assertEqual([h["id"] for h in listed], [second, first])
        self.assertNotIn("snapshot", listed[0])

    # --- navigation ----------------------------------------------------------

    def test_nav_pages_follow_role(self):
        pages = self.client.get("/api/me").get_json()["pages"]
        self.assertEqual(pages, ["handover.html", "vitals.html"])
        self.as_user("dr.anwar")
        pages = self.client.get("/api/me").get_json()["pages"]
        self.assertEqual(pages, ["doctor.html", "handover.html", "review.html", "soap.html"])

    def test_every_page_loads_shared_script(self):
        from pathlib import Path
        static = Path(__file__).resolve().parent.parent / "static"
        for page in ("admin", "admission", "vitals", "doctor", "soap", "review", "handover"):
            with self.subTest(page):
                html = (static / f"{page}.html").read_text(encoding="utf-8")
                self.assertIn('<script src="js/auth.js"></script>', html)
                self.assertIn("<header", html)
                self.assertNotIn("localStorage", html)


if __name__ == "__main__":
    unittest.main()
