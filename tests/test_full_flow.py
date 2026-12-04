"""End-to-end API flow across every use case:
login -> admit -> vitals -> alert -> acknowledge -> SOAP -> review -> handover.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase


class FullFlowTestCase(CareConnectTestCase):
    def switch(self, username):
        self.client.post("/api/logout")
        response = self.login(username)
        self.assertEqual(response.status_code, 200, username)

    def test_full_flow(self):
        c = self.client

        # UC-01/03: the admin logs in and admits a patient to the free bed B12.
        self.switch("admin.tahmina")
        doctors = c.get("/api/doctors?department=Medicine").get_json()["doctors"]
        farhana = next(d["id"] for d in doctors if d["full_name"] == "Dr. Farhana Islam")
        patient = c.post("/api/patients", json={
            "full_name": "Rahim Uddin", "age": 54, "gender": "Male", "diagnosis": "Suspected pneumonia",
            "department": "Medicine", "bed_id": "B12", "attending_doctor_id": farhana,
        }).get_json()["patient"]

        # UC-05: nurse records high-risk vitals; the server scores them.
        self.switch("nurse.sadia")
        vital = c.post(f"/api/patients/{patient['id']}/vitals", json={
            "temperature": 38.6, "pulse": 112, "systolic": 98, "diastolic": 62, "spo2": 93, "resp_rate": 24,
        }).get_json()["vital"]
        self.assertEqual((vital["ews"], vital["risk"]), (9, "High"))

        # UC-06: doctor sees the alert and acknowledges it.
        self.switch("dr.farhana")
        alerts = c.get("/api/alerts").get_json()["alerts"]
        self.assertIn(vital["id"], [a["vital_id"] for a in alerts])
        self.assertEqual(c.post(f"/api/alerts/{vital['id']}/ack").status_code, 201)

        # UC-07: doctor writes and submits a SOAP note.
        note = c.post("/api/notes", json={
            "patient_id": patient["id"], "subjective": "Cough, fever", "objective": "EWS 9",
            "assessment": "Community-acquired pneumonia", "plan": "IV antibiotics, O2, repeat obs 1 h",
        }).get_json()["note"]
        self.assertEqual(c.post(f"/api/notes/{note['id']}/submit").status_code, 200)

        # UC-08: senior doctor approves it.
        self.switch("dr.anwar")
        queued = c.get("/api/reviews/queue").get_json()["notes"]
        opened = next(n for n in queued if n["id"] == note["id"])
        review = c.post(f"/api/notes/{note['id']}/review", json={
            "decision": "Approved", "comment": "Agree", "updated_at": opened["updated_at"]})
        self.assertEqual(review.status_code, 200)

        # UC-09: nurse generates the handover; everything above is in it.
        self.switch("nurse.sadia")
        snap = c.post("/api/handovers", json={"department": "Medicine", "shift": "Night"}
                      ).get_json()["handover"]["snapshot"]
        row = next(p for p in snap["patients"] if p["patient_id"] == patient["id"])
        self.assertEqual(row["latest_vital"]["ews"], 9)
        self.assertEqual(row["latest_vital"]["acknowledged_by"], "Dr. Farhana Islam")
        self.assertEqual(row["unacknowledged_alerts"], 0)
        self.assertEqual(row["approved_note"]["approved_by"], "Dr. Anwar Rahman")
        self.assertEqual(row["pending_notes"], 0)


if __name__ == "__main__":
    unittest.main()
