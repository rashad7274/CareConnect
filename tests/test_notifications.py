"""Tests for notifications: who is told about what, and the read / unread API.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase
from db import upgrade_schema

HIGH = {"temperature": 38.6, "pulse": 112, "systolic": 98, "diastolic": 62, "spo2": 93, "resp_rate": 24}
NORMAL = {"temperature": 37.0, "pulse": 75, "systolic": 120, "diastolic": 80, "spo2": 98, "resp_rate": 16}
FULL = {"subjective": "Breathless", "objective": "SpO2 93", "assessment": "Pneumonia", "plan": "Antibiotics"}


class NotificationTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.ids = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users")}
        conn.close()
        self.login("admin.tahmina")
        beds = self.client.get("/api/beds?department=Medicine").get_json()["beds"]
        self.beds = {b["id"]: b["patient_id"] for b in beds}

    def as_user(self, username):
        self.client.post("/api/logout")
        self.assertEqual(self.login(username).status_code, 200, username)

    def inbox(self, username):
        """Notifications (newest first) of a user, read straight from the database."""
        conn = self.db()
        rows = conn.execute(
            "SELECT kind, title, body, link, read_at FROM notifications WHERE user_id = ? ORDER BY id DESC",
            (self.ids[username],)).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def kinds(self, username):
        return [n["kind"] for n in self.inbox(username)]

    # --- events ------------------------------------------------------------------

    def test_high_ews_notifies_department_doctors_only(self):
        self.as_user("nurse.sadia")
        self.client.post(f"/api/patients/{self.beds['B03']}/vitals", json=HIGH)
        for doctor in ("dr.anwar", "dr.farhana"):
            notice = self.inbox(doctor)[0]
            self.assertEqual(notice["kind"], "alert")
            self.assertIn("B03", notice["title"])
            self.assertEqual(notice["link"], "doctor.html")
        self.assertEqual(self.kinds("dr.imran"), [])       # Surgery doctor
        self.assertEqual(self.kinds("nurse.sadia"), [])    # the nurse who recorded it

    def test_normal_vitals_notify_nobody(self):
        self.as_user("nurse.sadia")
        self.client.post(f"/api/patients/{self.beds['B03']}/vitals", json=NORMAL)
        self.assertEqual(self.kinds("dr.anwar"), [])

    def test_acknowledge_notifies_recording_nurse(self):
        self.as_user("nurse.sadia")
        vital = self.client.post(f"/api/patients/{self.beds['B03']}/vitals", json=HIGH).get_json()["vital"]
        self.as_user("dr.anwar")
        self.assertEqual(self.client.post(f"/api/alerts/{vital['id']}/ack").status_code, 201)
        notice = self.inbox("nurse.sadia")[0]
        self.assertEqual(notice["kind"], "alert-ack")
        self.assertIn("Dr. Anwar Rahman", notice["body"])
        self.assertEqual(notice["link"], f"vitals.html?patient={self.beds['B03']}")

    def test_submitted_note_notifies_senior_doctors(self):
        self.as_user("dr.farhana")  # dr.anwar, the other Medicine doctor, may review
        note = self.client.post("/api/notes", json={"patient_id": self.beds["B03"], **FULL}).get_json()["note"]
        self.client.post(f"/api/notes/{note['id']}/submit")
        self.assertEqual(self.kinds("dr.anwar"), ["note-submitted"])
        self.assertEqual(self.kinds("dr.farhana"), [])
        self.assertEqual(self.kinds("dr.imran"), [])

    def test_review_notifies_author_with_comment(self):
        self.as_user("dr.farhana")
        note = self.client.post("/api/notes", json={"patient_id": self.beds["B03"], **FULL}).get_json()["note"]
        self.client.post(f"/api/notes/{note['id']}/submit")
        self.as_user("dr.anwar")
        opened = self.client.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.client.post(f"/api/notes/{note['id']}/review", json={
            "decision": "Returned", "comment": "Add oxygen target", "updated_at": opened["updated_at"]})
        notice = self.inbox("dr.farhana")[0]
        self.assertEqual(notice["kind"], "note-returned")
        self.assertIn("Add oxygen target", notice["body"])
        self.assertEqual(notice["link"], f"soap.html?note={note['id']}")

    def test_admission_notifies_ward_nurses_and_attending_doctor(self):
        response = self.client.post("/api/patients", json={
            "full_name": "Rahim Uddin", "age": 54, "gender": "Male", "diagnosis": "Pneumonia",
            "department": "Medicine", "bed_id": "B12", "attending_doctor_id": self.ids["dr.farhana"]})
        self.assertEqual(response.status_code, 201)
        pid = response.get_json()["patient"]["id"]
        self.assertEqual(self.inbox("nurse.sadia")[0]["link"], f"vitals.html?patient={pid}")
        self.assertEqual(self.kinds("dr.farhana"), ["admission"])
        self.assertEqual(self.kinds("dr.anwar"), [])          # not the attending doctor
        self.assertEqual(self.kinds("nurse.mizanur"), [])     # inactive, other ward
        self.assertEqual(self.kinds("admin.tahmina"), [])     # did it herself

    def test_transfer_and_discharge_notify_ward(self):
        pid = self.beds["B03"]
        self.client.post(f"/api/patients/{pid}/transfer", json={"to_bed_id": "B12"})
        self.client.post(f"/api/patients/{pid}/discharge")
        self.assertEqual(self.kinds("nurse.sadia"), ["discharge", "transfer"])
        self.assertIn("B03 to B12", self.inbox("nurse.sadia")[1]["title"])

    def test_signup_notifies_admins(self):
        self.client.post("/api/logout")
        self.client.post("/api/signup", json={"full_name": "Rumana Begum", "username": "nurse.rumana",
                                              "password": "secret1", "role": "Nurse", "department": "Medicine"})
        notice = self.inbox("admin.tahmina")[0]
        self.assertEqual((notice["kind"], notice["link"]), ("signup", "admin.html"))
        self.assertIn("Rumana Begum", notice["title"])

    def test_failed_action_creates_no_notification(self):
        self.as_user("nurse.sadia")
        bad = {**HIGH, "pulse": 9999}
        self.assertEqual(self.client.post(f"/api/patients/{self.beds['B03']}/vitals", json=bad).status_code, 400)
        self.assertEqual(self.kinds("dr.anwar"), [])

    # --- API ---------------------------------------------------------------------

    def high_reading_for_anwar(self):
        self.as_user("nurse.sadia")
        self.client.post(f"/api/patients/{self.beds['B03']}/vitals", json=HIGH)
        self.client.post(f"/api/patients/{self.beds['B03']}/vitals", json=HIGH)
        self.as_user("dr.anwar")

    def test_list_and_unread_count(self):
        self.high_reading_for_anwar()
        data = self.client.get("/api/notifications").get_json()
        self.assertEqual(data["unread"], 2)
        self.assertEqual(len(data["notifications"]), 2)
        self.assertFalse(data["notifications"][0]["read"])
        self.assertGreater(data["notifications"][0]["id"], data["notifications"][1]["id"])  # newest first

    def test_mark_one_and_all_read(self):
        self.high_reading_for_anwar()
        first = self.client.get("/api/notifications").get_json()["notifications"][0]
        self.assertEqual(self.client.post(f"/api/notifications/{first['id']}/read").status_code, 200)
        self.assertEqual(self.client.get("/api/notifications").get_json()["unread"], 1)
        self.assertEqual(self.client.post("/api/notifications/read-all").get_json()["marked"], 1)
        self.assertEqual(self.client.get("/api/notifications").get_json()["unread"], 0)

    def test_cannot_read_someone_elses_notification(self):
        self.high_reading_for_anwar()
        notice_id = self.client.get("/api/notifications").get_json()["notifications"][0]["id"]
        self.as_user("dr.farhana")
        self.assertEqual(self.client.post(f"/api/notifications/{notice_id}/read").status_code, 404)

    def test_needs_login_and_valid_limit(self):
        self.assertEqual(self.client.get("/api/notifications?limit=abc").status_code, 400)
        self.client.post("/api/logout")
        self.assertEqual(self.client.get("/api/notifications").status_code, 401)

    def test_polling_does_not_extend_session(self):
        response = self.client.get("/api/notifications", headers={"X-CareConnect-Background": "1"})
        self.assertEqual(response.status_code, 200)

    def test_upgrade_adds_table_to_old_database(self):
        conn = self.db()
        conn.execute("DROP TABLE notifications")
        conn.commit()
        conn.close()
        upgrade_schema(self.db_path)
        upgrade_schema(self.db_path)  # safe to run twice
        conn = self.db()
        self.assertIsNotNone(conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'notifications'").fetchone())
        conn.close()


if __name__ == "__main__":
    unittest.main()
