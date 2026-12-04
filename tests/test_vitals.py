"""Tests for UC-05 vital signs and server-side EWS.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase
from ews import calculate_ews, risk_level


class EwsTestCase(unittest.TestCase):
    def test_normal_vitals_score_zero(self):
        self.assertEqual(calculate_ews(37.0, 80, 120, 98, 16), 0)

    def test_seeded_high_reading(self):
        # R. Khan (B11): 3 resp + 3 spo2 + 2 bp + 2 pulse + 1 temp
        self.assertEqual(calculate_ews(38.4, 114, 96, 91, 25), 11)

    def test_risk_bands(self):
        self.assertEqual(risk_level(4), "Low")
        self.assertEqual(risk_level(5), "Medium")
        self.assertEqual(risk_level(6), "Medium")
        self.assertEqual(risk_level(7), "High")


class VitalsTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.beds = {row["bed_id"]: row["id"] for row in conn.execute(
            "SELECT id, bed_id FROM patients WHERE status = 'Admitted'")}
        conn.close()
        self.login("nurse.sadia")

    def reading(self, **changes):
        body = {"temperature": 37.0, "pulse": 80, "systolic": 120, "diastolic": 80,
                "spo2": 98, "resp_rate": 16}
        body.update(changes)
        return body

    def record(self, bed="B03", **changes):
        return self.client.post(f"/api/patients/{self.beds[bed]}/vitals", json=self.reading(**changes))

    def vitals_for(self, bed):
        return self.client.get(f"/api/patients/{self.beds[bed]}/vitals").get_json()["vitals"]

    def as_user(self, username):
        self.client.post("/api/logout")
        self.login(username)

    # --- permissions ---------------------------------------------------------

    def test_needs_login(self):
        self.client.post("/api/logout")
        self.assertEqual(self.client.get(f"/api/patients/{self.beds['B03']}/vitals").status_code, 401)
        self.assertEqual(self.record().status_code, 401)

    def test_admin_cannot_record(self):
        self.as_user("admin.tahmina")
        self.assertEqual(self.record().status_code, 403)

    def test_doctor_cannot_record(self):
        self.as_user("dr.anwar")  # Medicine doctor: can read vitals, only nurses record them
        self.assertEqual(self.record().status_code, 403)
        self.assertEqual(self.client.get(f"/api/patients/{self.beds['B03']}/vitals").status_code, 200)

    def test_cannot_record_for_other_department(self):
        conn = self.db()  # the only Surgery nurse in the base data is inactive
        conn.execute("UPDATE users SET is_active = 1 WHERE username = 'nurse.mizanur'")
        conn.commit()
        conn.close()
        self.as_user("nurse.mizanur")  # Surgery nurse, patient is in Medicine
        response = self.record()
        self.assertEqual(response.status_code, 403)
        self.assertIn("Surgery", response.get_json()["error"])

    # --- read ----------------------------------------------------------------

    def test_list_newest_first_with_names(self):
        vitals = self.vitals_for("B11")
        self.assertEqual(len(vitals), 2)
        self.assertGreater(vitals[0]["recorded_at"], vitals[1]["recorded_at"])
        self.assertEqual(vitals[0]["ews"], 11)
        self.assertEqual(vitals[0]["risk"], "High")
        self.assertEqual(vitals[0]["recorded_by_name"], "Sadia Akter")

    def test_patient_with_no_vitals(self):
        self.assertEqual(self.vitals_for("B01"), [])

    def test_unknown_patient(self):
        self.assertEqual(self.client.get("/api/patients/999/vitals").status_code, 404)
        self.assertEqual(self.client.post("/api/patients/999/vitals", json=self.reading()).status_code, 404)

    def test_limit(self):
        url = f"/api/patients/{self.beds['B11']}/vitals"
        self.assertEqual(len(self.client.get(url + "?limit=1").get_json()["vitals"]), 1)
        self.assertEqual(self.client.get(url + "?limit=abc").status_code, 400)

    # --- create --------------------------------------------------------------

    def test_record_saves_reading(self):
        response = self.record(bed="B01", temperature=38.6, pulse=112, systolic=98, diastolic=62,
                               spo2=93, resp_rate=24)
        self.assertEqual(response.status_code, 201)
        vital = response.get_json()["vital"]
        self.assertEqual(vital["ews"], 9)
        self.assertEqual(vital["risk"], "High")
        self.assertTrue(vital["recorded_at"].endswith("Z"))
        self.assertEqual(vital["recorded_by_name"], "Sadia Akter")
        self.assertEqual([v["id"] for v in self.vitals_for("B01")], [vital["id"]])

    def test_server_ignores_ews_from_browser(self):
        vital = self.record(ews=99).get_json()["vital"]
        self.assertEqual(vital["ews"], 0)

    def test_numbers_as_strings_are_accepted(self):
        response = self.record(temperature="37.25", pulse="80")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["vital"]["temperature"], 37.2)

    def test_vitals_follow_patient_after_transfer(self):
        patient_id = self.beds["B03"]
        self.as_admin("post", f"/api/patients/{patient_id}/transfer", json={"to_bed_id": "B12"})
        self.assertEqual(self.record(bed="B03").status_code, 201)  # same patient id, new bed
        vitals = self.client.get(f"/api/patients/{patient_id}/vitals").get_json()["vitals"]
        self.assertEqual(len(vitals), 2)

    def test_cannot_record_for_discharged_patient(self):
        self.as_admin("post", f"/api/patients/{self.beds['B03']}/discharge")
        self.assertEqual(self.record().status_code, 409)
        # history stays readable
        self.assertEqual(len(self.vitals_for("B03")), 1)

    def test_invalid_values_rejected(self):
        cases = {
            "temperature too low": {"temperature": 24.9},
            "temperature too high": {"temperature": 45.1},
            "pulse too high": {"pulse": 251},
            "pulse not whole": {"pulse": 80.5},
            "spo2 over 100": {"spo2": 101},
            "resp rate zero": {"resp_rate": 0},
            "systolic too low": {"systolic": 39},
            "diastolic too high": {"diastolic": 201},
            "diastolic not below systolic": {"systolic": 120, "diastolic": 120},
            "missing": {"pulse": None},
            "text": {"pulse": "fast"},
            "empty string": {"spo2": ""},
            "boolean": {"pulse": True},
            "not a number": {"temperature": "nan"},
            "infinity": {"temperature": "inf"},
            "list": {"pulse": [80]},
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.assertEqual(self.record(**change).status_code, 400)
        self.assertEqual(len(self.vitals_for("B03")), 1)  # nothing was saved

    def test_empty_body_rejected(self):
        response = self.client.post(f"/api/patients/{self.beds['B03']}/vitals", data="not json")
        self.assertEqual(response.status_code, 400)

    def test_boundary_values_accepted(self):
        self.assertEqual(self.record(temperature=25, pulse=20, systolic=40, diastolic=20,
                                     spo2=0, resp_rate=1).status_code, 201)
        self.assertEqual(self.record(temperature=45, pulse=250, systolic=300, diastolic=200,
                                     spo2=100, resp_rate=70).status_code, 201)


if __name__ == "__main__":
    unittest.main()
