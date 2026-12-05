"""Tests for UC-06 doctor dashboard and critical alert acknowledgement.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase

HIGH_READING = {"temperature": 38.6, "pulse": 112, "systolic": 98, "diastolic": 62,
                "spo2": 93, "resp_rate": 24}  # EWS 9
NORMAL_READING = {"temperature": 37.0, "pulse": 80, "systolic": 120, "diastolic": 80,
                  "spo2": 98, "resp_rate": 16}  # EWS 0


class DashboardTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.beds = {row["bed_id"]: row["id"] for row in conn.execute(
            "SELECT id, bed_id FROM patients WHERE status = 'Admitted'")}
        self.ids = {row["username"]: row["id"] for row in conn.execute("SELECT id, username FROM users")}
        conn.close()
        self.login("dr.anwar")

    def as_user(self, username):
        self.client.post("/api/logout")
        self.login(username)

    def record(self, bed, reading):
        """Record a reading as the Medicine nurse, then log back in as dr.anwar."""
        self.as_user("nurse.sadia")
        response = self.client.post(f"/api/patients/{self.beds[bed]}/vitals", json=reading)
        self.assertEqual(response.status_code, 201)
        self.as_user("dr.anwar")
        return response.get_json()["vital"]

    def alerts(self):
        return self.client.get("/api/alerts").get_json()["alerts"]

    def ack(self, vital_id):
        return self.client.post(f"/api/alerts/{vital_id}/ack")

    # --- permissions ---------------------------------------------------------

    def test_doctor_only(self):
        for username in ("nurse.sadia", "admin.tahmina"):
            with self.subTest(username):
                self.as_user(username)
                self.assertEqual(self.client.get("/api/dashboard").status_code, 403)
                self.assertEqual(self.client.get("/api/alerts").status_code, 403)
                self.assertEqual(self.ack(1).status_code, 403)
        self.client.post("/api/logout")
        self.assertEqual(self.client.get("/api/dashboard").status_code, 401)

    # --- dashboard -----------------------------------------------------------

    def test_dashboard_lists_ward_with_latest_vital(self):
        data = self.client.get("/api/dashboard").get_json()
        self.assertEqual(data["department"], "Medicine")
        self.assertEqual([p["bed_id"] for p in data["patients"]],
                         ["B01", "B03", "B06", "B08", "B11", "B13", "B15", "B18"])
        by_bed = {p["bed_id"]: p for p in data["patients"]}
        self.assertIsNone(by_bed["B01"]["latest_vital"])
        self.assertEqual(by_bed["B11"]["latest_vital"]["ews"], 11)  # newest of two readings
        self.assertEqual(by_bed["B11"]["latest_vital"]["risk"], "High")
        self.assertEqual(data["counts"], {"patients": 8, "alerts": 1, "notes_awaiting": 0})

    def test_no_invented_vitals(self):
        # The old page showed made-up readings; the server only has what was recorded.
        data = self.client.get("/api/dashboard").get_json()
        with_vitals = sorted(p["bed_id"] for p in data["patients"] if p["latest_vital"])
        self.assertEqual(with_vitals, ["B03", "B06", "B11"])

    def test_latest_vital_updates(self):
        vital = self.record("B03", HIGH_READING)
        data = self.client.get("/api/dashboard").get_json()
        b03 = next(p for p in data["patients"] if p["bed_id"] == "B03")
        self.assertEqual(b03["latest_vital"]["id"], vital["id"])

    def test_surgery_doctor_sees_only_surgery(self):
        self.as_user("dr.imran")
        data = self.client.get("/api/dashboard").get_json()
        self.assertEqual(data["department"], "Surgery")
        self.assertEqual(data["patients"], [])
        self.assertEqual(data["alerts"], [])

    # --- alerts --------------------------------------------------------------

    def test_seeded_alert(self):
        alerts = self.alerts()
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual((alert["bed_id"], alert["full_name"], alert["ews"], alert["risk"]),
                         ("B11", "R. Khan", 11, "High"))
        self.assertEqual(alert["recorded_by_name"], "Sadia Akter")

    def test_new_high_reading_creates_alert_normal_does_not(self):
        self.record("B03", NORMAL_READING)
        self.assertEqual(len(self.alerts()), 1)
        vital = self.record("B03", HIGH_READING)
        self.assertEqual([a["vital_id"] for a in self.alerts()][0], vital["id"])  # newest first
        self.assertEqual(len(self.alerts()), 2)

    def test_acknowledge(self):
        vital_id = self.alerts()[0]["vital_id"]
        response = self.ack(vital_id)
        self.assertEqual(response.status_code, 201)
        ack = response.get_json()["ack"]
        self.assertEqual(ack["acknowledged_by"], "Dr. Anwar Rahman")
        self.assertTrue(ack["acknowledged_at"].endswith("Z"))
        self.assertEqual(self.alerts(), [])
        self.assertEqual(self.client.get("/api/dashboard").get_json()["counts"]["alerts"], 0)

        conn = self.db()
        row = conn.execute("SELECT doctor_id FROM alert_acks WHERE vital_id = %s", (vital_id,)).fetchone()
        conn.close()
        self.assertEqual(row["doctor_id"], self.ids["dr.anwar"])

    def test_acknowledged_once_only(self):
        vital_id = self.alerts()[0]["vital_id"]
        self.ack(vital_id)
        self.as_user("dr.farhana")
        response = self.ack(vital_id)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["acknowledged_by"], "Dr. Anwar Rahman")

    def test_cannot_acknowledge_other_department(self):
        vital_id = self.alerts()[0]["vital_id"]
        self.as_user("dr.imran")
        self.assertEqual(self.ack(vital_id).status_code, 403)

    def test_cannot_acknowledge_normal_or_unknown_reading(self):
        vital = self.record("B03", NORMAL_READING)
        self.assertEqual(self.ack(vital["id"]).status_code, 400)
        self.assertEqual(self.ack(9999).status_code, 404)

    def test_discharged_patient_alert_disappears(self):
        self.as_user("nurse.sadia")
        self.as_admin("post", f"/api/patients/{self.beds['B11']}/discharge")
        self.as_user("dr.anwar")
        self.assertEqual(self.alerts(), [])

    def test_alert_follows_patient_after_transfer(self):
        self.as_user("nurse.sadia")
        self.as_admin("post", f"/api/patients/{self.beds['B11']}/transfer", json={"to_bed_id": "B12"})
        self.as_user("dr.anwar")
        alerts = self.alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["bed_id"], "B12")

    def test_doctor_page_protected(self):
        self.assertEqual(self.get("/doctor.html").status_code, 200)
        self.as_user("nurse.sadia")
        self.assertNotEqual(self.get("/doctor.html").status_code, 200)


if __name__ == "__main__":
    unittest.main()
