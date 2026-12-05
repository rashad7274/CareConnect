"""Tests for UC-03 admission and UC-04 bed management (admit, edit, transfer, discharge).

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase


class PatientTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.ids = {row["username"]: row["id"] for row in conn.execute("SELECT id, username FROM users")}
        conn.close()
        self.login("admin.tahmina")

    def new_patient(self, **changes):
        body = {
            "full_name": "Rahim Uddin",
            "age": 54,
            "gender": "Male",
            "diagnosis": "Suspected pneumonia",
            "department": "Medicine",
            "bed_id": "B12",
            "attending_doctor_id": self.ids["dr.farhana"],
        }
        body.update(changes)
        return body

    def admit(self, **changes):
        return self.client.post("/api/patients", json=self.new_patient(**changes))

    def patient_in(self, bed_id):
        beds = self.client.get("/api/beds").get_json()["beds"]
        return next(bed for bed in beds if bed["id"] == bed_id)["patient_id"]

    # --- permissions ---------------------------------------------------------

    def test_reading_needs_login(self):
        self.client.post("/api/logout")
        for url in ("/api/beds", "/api/doctors", "/api/patients", "/api/patients/1"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 401)

    def test_doctor_can_read_but_not_change_admissions(self):
        self.client.post("/api/logout")
        self.login("dr.anwar")
        self.assertEqual(self.client.get("/api/patients").status_code, 200)
        patient_id = self.patient_in("B03")
        self.assertEqual(self.admit().status_code, 403)
        self.assertEqual(self.client.post(f"/api/patients/{patient_id}/discharge").status_code, 403)
        self.assertEqual(self.client.post(
            f"/api/patients/{patient_id}/transfer", json={"to_bed_id": "B02"}).status_code, 403)
        self.assertEqual(self.client.put(
            f"/api/patients/{patient_id}", json=self.new_patient()).status_code, 403)

    def test_nurse_can_read_but_not_change_admissions(self):
        patient_id = self.patient_in("B03")
        self.client.post("/api/logout")
        self.login("nurse.sadia")
        self.assertEqual(self.client.get("/api/patients").status_code, 200)
        self.assertEqual(self.admit().status_code, 403)
        self.assertEqual(self.client.post(f"/api/patients/{patient_id}/discharge").status_code, 403)
        self.assertEqual(self.client.post(
            f"/api/patients/{patient_id}/transfer", json={"to_bed_id": "B02"}).status_code, 403)
        self.assertEqual(self.client.put(
            f"/api/patients/{patient_id}", json=self.new_patient()).status_code, 403)
        response = self.get("/admission.html")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/vitals.html"))

    def test_admin_can_admit(self):
        self.client.post("/api/logout")
        self.login("admin.tahmina")
        self.assertEqual(self.admit().status_code, 201)

    # --- read ----------------------------------------------------------------

    def test_bed_board(self):
        beds = self.client.get("/api/beds?department=Medicine").get_json()["beds"]
        self.assertEqual(len(beds), 20)
        occupied = [bed["id"] for bed in beds if bed["patient_id"]]
        self.assertEqual(occupied, ["B01", "B03", "B06", "B08", "B11", "B13", "B15", "B18"])
        surgery = self.client.get("/api/beds?department=Surgery").get_json()["beds"]
        self.assertTrue(all(bed["id"].startswith("S") and not bed["patient_id"] for bed in surgery))

    def test_bad_department_filter(self):
        self.assertEqual(self.client.get("/api/beds?department=Dermatology").status_code, 400)

    def test_doctor_list_only_active_doctors_of_ward(self):
        doctors = self.client.get("/api/doctors?department=Medicine").get_json()["doctors"]
        self.assertEqual([d["full_name"] for d in doctors], ["Dr. Anwar Rahman", "Dr. Farhana Islam"])
        surgery = self.client.get("/api/doctors?department=Surgery").get_json()["doctors"]
        self.assertEqual([d["full_name"] for d in surgery], ["Dr. Imran Hossain"])

    def test_patient_details(self):
        patient_id = self.patient_in("B03")
        patient = self.client.get(f"/api/patients/{patient_id}").get_json()["patient"]
        self.assertEqual(patient["full_name"], "K. Das")
        self.assertEqual(patient["attending_doctor"], "Dr. Anwar Rahman")
        self.assertEqual(self.client.get("/api/patients/999").status_code, 404)

    # --- create (admit) ------------------------------------------------------

    def test_admit_saves_every_field(self):
        response = self.admit()
        self.assertEqual(response.status_code, 201)
        patient = response.get_json()["patient"]
        self.assertEqual(
            (patient["full_name"], patient["age"], patient["gender"], patient["diagnosis"],
             patient["bed_id"], patient["attending_doctor"], patient["status"]),
            ("Rahim Uddin", 54, "Male", "Suspected pneumonia", "B12", "Dr. Farhana Islam", "Admitted"),
        )
        self.assertTrue(patient["admitted_at"].endswith("Z"))
        self.assertEqual(self.patient_in("B12"), patient["id"])

    def test_admit_records_who_admitted(self):
        patient_id = self.admit().get_json()["patient"]["id"]
        conn = self.db()
        admitted_by = conn.execute(
            "SELECT admitted_by FROM patients WHERE id = %s", (patient_id,)).fetchone()[0]
        conn.close()
        self.assertEqual(admitted_by, self.ids["admin.tahmina"])

    def test_admit_to_surgery(self):
        response = self.admit(department="Surgery", bed_id="s05",
                              attending_doctor_id=self.ids["dr.imran"])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["patient"]["bed_id"], "S05")

    def test_cannot_admit_to_occupied_bed(self):
        response = self.admit(bed_id="B03")
        self.assertEqual(response.status_code, 409)
        self.assertIn("occupied", response.get_json()["error"])

    def test_bed_must_exist_and_be_in_ward(self):
        self.assertEqual(self.admit(bed_id="B99").status_code, 409)
        self.assertEqual(self.admit(bed_id="S01").status_code, 409)

    def test_doctor_must_be_active_and_in_ward(self):
        cases = {
            "surgery doctor for medicine": self.ids["dr.imran"],
            "a nurse": self.ids["nurse.sadia"],
            "unknown id": 999,
            "missing": None,
        }
        for name, doctor_id in cases.items():
            with self.subTest(name):
                self.assertEqual(self.admit(attending_doctor_id=doctor_id).status_code, 400)

        conn = self.db()
        conn.execute("UPDATE users SET is_active = 0 WHERE username = 'dr.farhana'")
        conn.commit()
        conn.close()
        self.assertEqual(self.admit().status_code, 400)

    def test_invalid_details_rejected(self):
        cases = {
            "no name": {"full_name": " "},
            "age too high": {"age": 131},
            "negative age": {"age": -1},
            "age text": {"age": "old"},
            "bad gender": {"gender": "Unknown"},
            "no diagnosis": {"diagnosis": ""},
            "bad department": {"department": "Dermatology"},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                self.assertEqual(self.admit(**changes).status_code, 400)
        self.assertIsNone(self.patient_in("B12"))

    # --- update (edit details) -----------------------------------------------

    def test_edit_patient_details(self):
        patient_id = self.admit().get_json()["patient"]["id"]
        response = self.client.put(f"/api/patients/{patient_id}", json=self.new_patient(
            age=55, diagnosis="Confirmed pneumonia", attending_doctor_id=self.ids["dr.anwar"]))
        self.assertEqual(response.status_code, 200)
        patient = response.get_json()["patient"]
        self.assertEqual((patient["age"], patient["diagnosis"], patient["attending_doctor"]),
                         (55, "Confirmed pneumonia", "Dr. Anwar Rahman"))

    def test_edit_cannot_change_bed_or_ward(self):
        patient_id = self.admit().get_json()["patient"]["id"]
        response = self.client.put(f"/api/patients/{patient_id}",
                                   json=self.new_patient(bed_id="B02"))
        self.assertEqual(response.get_json()["patient"]["bed_id"], "B12")

    def test_edit_validates(self):
        patient_id = self.admit().get_json()["patient"]["id"]
        response = self.client.put(f"/api/patients/{patient_id}", json=self.new_patient(age=200))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.put("/api/patients/999", json=self.new_patient()).status_code, 404)

    # --- update (transfer) ---------------------------------------------------

    def test_transfer_moves_patient_and_records_history(self):
        patient_id = self.patient_in("B03")
        response = self.client.post(f"/api/patients/{patient_id}/transfer", json={"to_bed_id": "b02"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["patient"]["bed_id"], "B02")
        self.assertIsNone(self.patient_in("B03"))
        self.assertEqual(self.patient_in("B02"), patient_id)

        conn = self.db()
        history = conn.execute(
            "SELECT from_bed_id, to_bed_id, transferred_by FROM transfers WHERE patient_id = %s",
            (patient_id,)).fetchall()
        conn.close()
        self.assertEqual([tuple(row) for row in history], [("B03", "B02", self.ids["admin.tahmina"])])

    def test_transfer_keeps_vitals_linked(self):
        patient_id = self.patient_in("B11")   # seeded with vitals
        self.client.post(f"/api/patients/{patient_id}/transfer", json={"to_bed_id": "B02"})
        conn = self.db()
        count = conn.execute("SELECT COUNT(*) FROM vitals WHERE patient_id = %s", (patient_id,)).fetchone()[0]
        conn.close()
        self.assertEqual(count, 2)

    def test_transfer_rules(self):
        patient_id = self.patient_in("B03")
        cases = {
            "occupied bed": ("B06", 409),
            "same bed": ("B03", 400),
            "other ward": ("S01", 409),
            "unknown bed": ("B77", 409),
        }
        for name, (bed, status) in cases.items():
            with self.subTest(name):
                response = self.client.post(f"/api/patients/{patient_id}/transfer",
                                            json={"to_bed_id": bed})
                self.assertEqual(response.status_code, status)
        self.assertEqual(self.patient_in("B03"), patient_id)

    # --- delete (discharge) --------------------------------------------------

    def test_discharge_frees_bed_and_keeps_record(self):
        patient_id = self.patient_in("B03")
        response = self.client.post(f"/api/patients/{patient_id}/discharge")
        self.assertEqual(response.status_code, 200)
        patient = response.get_json()["patient"]
        self.assertEqual(patient["status"], "Discharged")
        self.assertTrue(patient["discharged_at"].endswith("Z"))
        self.assertIsNone(self.patient_in("B03"))

        # Still in the database, listed under Discharged.
        discharged = self.client.get("/api/patients?status=Discharged").get_json()["patients"]
        self.assertEqual([p["id"] for p in discharged], [patient_id])
        admitted = self.client.get("/api/patients").get_json()["patients"]
        self.assertNotIn(patient_id, [p["id"] for p in admitted])

    def test_freed_bed_can_be_reused(self):
        patient_id = self.patient_in("B03")
        self.client.post(f"/api/patients/{patient_id}/discharge")
        self.assertEqual(self.admit(bed_id="B03").status_code, 201)

    def test_discharged_patient_cannot_be_changed(self):
        patient_id = self.patient_in("B03")
        self.client.post(f"/api/patients/{patient_id}/discharge")
        self.assertEqual(self.client.post(f"/api/patients/{patient_id}/discharge").status_code, 409)
        self.assertEqual(self.client.post(
            f"/api/patients/{patient_id}/transfer", json={"to_bed_id": "B02"}).status_code, 409)
        self.assertEqual(self.client.put(
            f"/api/patients/{patient_id}", json=self.new_patient()).status_code, 409)

    def test_discharge_unknown_patient(self):
        self.assertEqual(self.client.post("/api/patients/999/discharge").status_code, 404)


if __name__ == "__main__":
    unittest.main()
