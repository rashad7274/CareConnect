"""Departments: the list, new wards, and the rule "view any department, act only in your own".

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase

VITALS = {"temperature": 38.6, "pulse": 112, "systolic": 98, "diastolic": 62, "spo2": 93, "resp_rate": 24}


class DepartmentTestCase(CareConnectTestCase):
    def switch(self, username):
        self.client.post("/api/logout")
        self.assertEqual(self.login(username).status_code, 200, username)

    def add_user(self, **body):
        self.switch("admin.tahmina")
        base = {"password": "secret1"}
        base.update(body)
        response = self.client.post("/api/users", json=base)
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()["user"]["id"]

    def test_department_list(self):
        self.switch("nurse.sadia")
        data = self.client.get("/api/departments").get_json()
        names = [d["name"] for d in data["departments"]]
        self.assertEqual(names, ["Medicine", "Surgery", "Cardiology", "Paediatrics", "Orthopaedics",
                                 "Gynaecology", "Emergency", "Administration"])
        by_name = {d["name"]: d for d in data["departments"]}
        self.assertEqual((by_name["Cardiology"]["beds"], by_name["Cardiology"]["bed_prefix"]), (12, "C"))
        self.assertFalse(by_name["Administration"]["is_clinical"])
        self.assertTrue(by_name["Medicine"]["is_mine"])
        self.assertEqual(data["mine"], "Medicine")

    def test_beds_for_new_departments(self):
        self.switch("nurse.sadia")
        beds = self.client.get("/api/beds?department=Paediatrics").get_json()["beds"]
        self.assertEqual([b["id"] for b in beds][:2], ["P01", "P02"])
        self.assertEqual(len(beds), 12)

    def test_staff_and_admission_in_new_department(self):
        doctor = self.add_user(full_name="Dr. Test Cardio", username="dr.cardio", role="Doctor",
                               department="Cardiology")
        self.add_user(full_name="Nurse Peds", username="nurse.peds", role="Nurse", department="Paediatrics")
        # A doctor cannot be put in Administration, an admin cannot be in a ward.
        self.assertEqual(self.client.post("/api/users", json={
            "full_name": "X", "username": "dr.x", "password": "secret1", "role": "Doctor",
            "department": "Administration"}).status_code, 400)

        # The admission desk (admin, still logged in) may admit to any department.
        body = {"full_name": "Heart Patient", "age": 60, "gender": "Male", "diagnosis": "Chest pain",
                "department": "Cardiology", "bed_id": "C01", "attending_doctor_id": doctor}
        response = self.client.post("/api/patients", json=body)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["patient"]["department"], "Cardiology")
        # Bed must belong to the chosen ward; doctor must be of that ward.
        self.assertEqual(self.client.post("/api/patients", json={**body, "bed_id": "B12"}).status_code, 409)
        self.assertEqual(self.client.post("/api/patients", json={**body, "bed_id": "C02", "attending_doctor_id": 1}).status_code, 400)
        cardiology = self.client.get("/api/patients?department=Cardiology").get_json()["patients"]
        self.assertEqual([p["full_name"] for p in cardiology], ["Heart Patient"])

    def test_view_other_department_read_only(self):
        self.switch("dr.imran")   # Surgery doctor views Medicine
        data = self.client.get("/api/dashboard?department=Medicine").get_json()
        self.assertEqual((data["department"], data["own_department"]), ("Medicine", False))
        self.assertEqual(len(data["patients"]), 8)
        self.assertIsNone(data["counts"]["notes_awaiting"])
        alert = data["alerts"][0]
        self.assertEqual(self.client.post(f"/api/alerts/{alert['vital_id']}/ack").status_code, 403)
        self.assertEqual(self.client.get("/api/dashboard?department=Dermatology").status_code, 400)
        own = self.client.get("/api/dashboard").get_json()
        self.assertEqual((own["department"], own["own_department"]), ("Surgery", True))

    def test_cannot_act_in_other_department(self):
        self.switch("dr.imran")
        beds = self.client.get("/api/beds?department=Medicine").get_json()["beds"]
        patient = next(b["patient_id"] for b in beds if b["patient_id"])
        self.assertEqual(self.client.post(f"/api/patients/{patient}/vitals", json=VITALS).status_code, 403)
        self.assertEqual(self.client.post("/api/notes", json={"patient_id": patient}).status_code, 403)
        self.assertEqual(self.client.post("/api/handovers", json={"department": "Medicine", "shift": "Night"}).status_code, 403)
        # ...but reading is fine.
        self.assertEqual(self.client.get(f"/api/patients/{patient}/vitals").status_code, 200)
        self.assertEqual(self.client.get(f"/api/notes?patient_id={patient}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
