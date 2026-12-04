"""Business-rule fixes: doctors with patients, note withdrawal, reviewer availability,
discharge warnings, navigation counts, background requests and as-of handovers.

Run from the project folder:  python -m unittest discover tests -v
"""

import time
import unittest
from datetime import datetime, timedelta, timezone

from base import CareConnectTestCase
from auth import BACKGROUND_HEADER

FULL = {"subjective": "S", "objective": "O", "assessment": "A", "plan": "P"}


class RulesTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.ids = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users")}
        self.beds = {r["bed_id"]: r["id"] for r in conn.execute("SELECT id, bed_id FROM patients")}
        conn.close()

    def switch(self, username):
        self.client.post("/api/logout")
        self.assertEqual(self.login(username).status_code, 200)

    def user_body(self, username, **changes):
        self.switch("admin.tahmina")
        users = self.client.get("/api/users").get_json()["users"]
        current = next(u for u in users if u["username"] == username)
        body = {k: current[k] for k in ("full_name", "username", "role", "department")}
        body.update(changes)
        return body

    # --- doctors who attend patients -----------------------------------------

    def test_cannot_deactivate_doctor_with_patients(self):
        self.switch("admin.tahmina")
        response = self.client.patch(f"/api/users/{self.ids['dr.anwar']}/status", json={"is_active": False})
        self.assertEqual(response.status_code, 409)
        self.assertIn("Reassign", response.get_json()["error"])
        # A doctor with no admitted patients can be deactivated.
        response = self.client.patch(f"/api/users/{self.ids['dr.imran']}/status", json={"is_active": False})
        self.assertEqual(response.status_code, 200)

    def test_cannot_move_doctor_with_patients_to_other_department(self):
        body = self.user_body("dr.anwar", department="Surgery")
        self.assertEqual(self.client.put(f"/api/users/{self.ids['dr.anwar']}", json=body).status_code, 409)
        body = self.user_body("dr.anwar", full_name="Dr. Anwar Rahman Khan")  # other changes are still fine
        self.assertEqual(self.client.put(f"/api/users/{self.ids['dr.anwar']}", json=body).status_code, 200)

    # --- notes: reviewer availability and withdrawal --------------------------

    def submit_as(self, username, bed="B03"):
        self.switch(username)
        note = self.client.post("/api/notes", json={"patient_id": self.beds[bed], **FULL}).get_json()["note"]
        return self.client.post(f"/api/notes/{note['id']}/submit").get_json()["note"]

    def test_submit_reports_reviewer_availability(self):
        self.assertEqual(self.submit_as("dr.farhana")["reviewers_available"], 1)  # dr.anwar
        self.assertEqual(self.submit_as("dr.anwar")["reviewers_available"], 1)    # dr.farhana
        conn = self.db()  # with dr.farhana inactive, nobody else in Medicine can review
        conn.execute("UPDATE users SET is_active = 0 WHERE username = 'dr.farhana'")
        conn.commit()
        conn.close()
        self.assertEqual(self.submit_as("dr.anwar", bed="B11")["reviewers_available"], 0)

    def test_author_can_withdraw_submitted_note(self):
        note = self.submit_as("dr.anwar")
        response = self.client.post(f"/api/notes/{note['id']}/withdraw")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["note"]["status"], "Draft")
        # It was part of the record once, so it still cannot be deleted.
        self.assertEqual(self.client.delete(f"/api/notes/{note['id']}").status_code, 409)
        self.assertEqual(self.client.post(f"/api/notes/{note['id']}/withdraw").status_code, 409)

    def test_withdraw_rules(self):
        note = self.submit_as("dr.farhana")
        self.switch("dr.anwar")
        self.assertEqual(self.client.post(f"/api/notes/{note['id']}/withdraw").status_code, 403)
        opened = self.client.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.client.post(f"/api/notes/{note['id']}/review",
                         json={"decision": "Approved", "comment": "", "updated_at": opened["updated_at"]})
        self.switch("dr.farhana")
        self.assertEqual(self.client.post(f"/api/notes/{note['id']}/withdraw").status_code, 409)

    def test_review_after_withdrawal_is_refused(self):
        note = self.submit_as("dr.farhana")
        self.switch("dr.anwar")
        opened = self.client.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.switch("dr.farhana")
        self.client.post(f"/api/notes/{note['id']}/withdraw")
        self.switch("dr.anwar")
        response = self.client.post(f"/api/notes/{note['id']}/review",
                                    json={"decision": "Approved", "comment": "", "updated_at": opened["updated_at"]})
        self.assertEqual(response.status_code, 409)

    # --- discharge warning data ----------------------------------------------

    def test_patient_detail_has_open_alerts_and_pending_notes(self):
        self.submit_as("dr.farhana", bed="B11")
        patient = self.client.get(f"/api/patients/{self.beds['B11']}").get_json()["patient"]
        self.assertEqual((patient["open_alerts"], patient["pending_notes"]), (1, 1))

    # --- navigation badges -----------------------------------------------------

    def test_nav_counts(self):
        self.submit_as("dr.farhana")
        self.switch("dr.anwar")
        counts = self.client.get("/api/nav-counts").get_json()["counts"]
        self.assertEqual(counts, {"doctor.html": 1, "review.html": 1})
        self.switch("nurse.sadia")
        self.assertEqual(self.client.get("/api/nav-counts").get_json()["counts"], {})

    # --- background requests do not keep the session alive --------------------

    def test_background_requests_do_not_count_as_activity(self):
        self.switch("dr.anwar")
        old = time.time() - 600
        with self.client.session_transaction() as s:
            s["last_activity"] = old
        self.client.get("/api/dashboard", headers={BACKGROUND_HEADER: "1"})
        with self.client.session_transaction() as s:
            self.assertEqual(s["last_activity"], old)
        self.client.get("/api/dashboard")  # a real user action does count
        with self.client.session_transaction() as s:
            self.assertGreater(s["last_activity"], old)

    def test_background_polling_cannot_prevent_expiry(self):
        self.switch("dr.anwar")
        with self.client.session_transaction() as s:
            s["last_activity"] = time.time() - 16 * 60
        response = self.client.get("/api/dashboard", headers={BACKGROUND_HEADER: "1"})
        self.assertEqual(response.status_code, 401)

    # --- handovers are built as of their time ------------------------------------

    def test_snapshot_as_of_past_time(self):
        from handovers import build_snapshot
        conn = self.db()
        past = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=2)
        snap = build_snapshot("Medicine", past, db=conn)
        conn.close()
        khan = next(p for p in snap["patients"] if p["bed_id"] == "B11")
        # The high reading 1 h ago did not exist 2 h ago; the 7 h old one did.
        self.assertLess(khan["latest_vital"]["ews"], 7)
        self.assertEqual(khan["unacknowledged_alerts"], 0)


if __name__ == "__main__":
    unittest.main()
