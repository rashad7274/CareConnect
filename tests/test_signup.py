"""Tests for self sign-up: new Doctor/Nurse accounts start inactive until an Admin activates them.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase

NEW_NURSE = {
    "full_name": "Rumana Begum",
    "username": "nurse.rumana",
    "password": "secret1",
    "role": "Nurse",
    "department": "Medicine",
}


class SignupTestCase(CareConnectTestCase):
    def signup(self, **changes):
        return self.client.post("/api/signup", json={**NEW_NURSE, **changes})

    def stored(self, username):
        conn = self.db()
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        return row

    def test_signup_page_is_public(self):
        self.assertEqual(self.get("/signup.html").status_code, 200)

    def test_departments_list_is_public_and_clinical_only(self):
        response = self.client.get("/api/signup/departments")
        self.assertEqual(response.status_code, 200)
        names = response.get_json()["departments"]
        self.assertIn("Medicine", names)
        self.assertNotIn("Administration", names)

    def test_new_account_is_inactive_and_cannot_log_in(self):
        self.assertEqual(self.signup().status_code, 201)
        row = self.stored("nurse.rumana")
        self.assertEqual(row["is_active"], 0)
        self.assertIsNone(row["rank"])
        self.assertEqual(self.login("nurse.rumana", "secret1").status_code, 403)

    def test_admin_activation_allows_login(self):
        self.signup()
        user_id = self.stored("nurse.rumana")["id"]
        self.login("admin.tahmina")
        response = self.client.patch(f"/api/users/{user_id}/status", json={"is_active": True})
        self.assertEqual(response.status_code, 200)
        self.client.post("/api/logout")
        response = self.login("nurse.rumana", "secret1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["redirect"], "/vitals.html")

    def test_doctor_needs_rank(self):
        self.assertEqual(self.signup(role="Doctor", username="dr.new").status_code, 400)
        self.assertEqual(self.signup(role="Doctor", username="dr.new", rank=3).status_code, 201)
        self.assertEqual(self.stored("dr.new")["rank"], 3)

    def test_cannot_request_admin_account(self):
        response = self.signup(role="Admin", department="Administration")
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.stored("nurse.rumana"))

    def test_duplicate_username_rejected(self):
        self.assertEqual(self.signup(username="dr.anwar").status_code, 409)

    def test_invalid_fields_rejected(self):
        self.assertEqual(self.signup(password="123").status_code, 400)
        self.assertEqual(self.signup(department="Administration").status_code, 400)
        self.assertEqual(self.signup(username="No Spaces").status_code, 400)


if __name__ == "__main__":
    unittest.main()
