"""Tests for UC-01 login, sessions and page protection.

Run from the project folder:  python -m unittest discover tests -v
Each test uses its own temporary database, so the real one is never touched.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from db import connect  # noqa: E402
import seed  # noqa: E402


class AuthTestCase(unittest.TestCase):
    def setUp(self):
        handle, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        conn = connect(self.db_path)
        seed.seed(conn)
        conn.close()

        self.app = create_app({"DATABASE": self.db_path, "TESTING": True, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        os.remove(self.db_path)

    def get(self, path):
        """GET a URL and close the response (avoids unclosed-file warnings)."""
        response = self.client.get(path)
        response.get_data()
        response.close()
        return response

    def login(self, username, password=seed.DEMO_PASSWORD):
        return self.client.post("/api/login", json={"username": username, "password": password})

    # --- login ---------------------------------------------------------------

    def test_valid_login_redirects_by_role(self):
        expected = {
            "admin.tahmina": "/admin.html",
            "nurse.sadia": "/vitals.html",
            "dr.anwar": "/doctor.html",
        }
        for username, page in expected.items():
            with self.subTest(username=username):
                response = self.login(username)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["redirect"], page)
                self.client.post("/api/logout")

    def test_username_is_case_insensitive(self):
        self.assertEqual(self.login("  DR.Anwar ").status_code, 200)

    def test_wrong_password_rejected(self):
        response = self.login("dr.anwar", "wrong")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error"], "Invalid username or password.")

    def test_unknown_user_gets_same_message(self):
        response = self.login("nobody")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["error"], "Invalid username or password.")

    def test_missing_fields_rejected(self):
        self.assertEqual(self.client.post("/api/login", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/login", data="not json").status_code, 400)

    def test_inactive_user_cannot_log_in(self):
        response = self.login("nurse.mizanur")
        self.assertEqual(response.status_code, 403)
        self.assertIn("deactivated", response.get_json()["error"])

    def test_password_hash_never_sent(self):
        self.login("dr.anwar")
        body = self.get("/api/me").get_data(as_text=True)
        self.assertNotIn("password", body)

    # --- /api/me and logout --------------------------------------------------

    def test_me_requires_login(self):
        self.assertEqual(self.get("/api/me").status_code, 401)

    def test_me_returns_current_user(self):
        self.login("dr.farhana")
        data = self.get("/api/me").get_json()
        self.assertEqual(data["user"]["full_name"], "Dr. Farhana Islam")
        self.assertEqual(data["user"]["rank"], 2)
        self.assertIn("soap.html", data["pages"])
        self.assertNotIn("admin.html", data["pages"])

    def test_logout_ends_session(self):
        self.login("dr.anwar")
        self.client.post("/api/logout")
        self.assertEqual(self.get("/api/me").status_code, 401)

    def test_deactivated_while_logged_in_is_logged_out(self):
        self.login("nurse.sadia")
        conn = connect(self.db_path)
        conn.execute("UPDATE users SET is_active = 0 WHERE username = 'nurse.sadia'")
        conn.commit()
        conn.close()
        self.assertEqual(self.get("/api/me").status_code, 401)

    # --- inactivity timeout --------------------------------------------------

    def set_last_activity(self, seconds_ago):
        with self.client.session_transaction() as sess:
            sess["last_activity"] = time.time() - seconds_ago

    def test_session_expires_after_15_idle_minutes(self):
        self.login("dr.anwar")
        self.set_last_activity(15 * 60 + 1)
        response = self.get("/api/me")
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.get_json()["expired"])

    def test_activity_keeps_session_alive(self):
        self.login("dr.anwar")
        self.set_last_activity(14 * 60)
        self.assertEqual(self.get("/api/me").status_code, 200)
        self.set_last_activity(14 * 60)
        self.assertEqual(self.get("/api/me").status_code, 200)

    def test_session_check_does_not_extend_session(self):
        self.login("dr.anwar")
        self.set_last_activity(10 * 60)
        self.assertEqual(self.get("/api/session").status_code, 200)
        with self.client.session_transaction() as sess:
            idle = time.time() - sess["last_activity"]
        self.assertGreaterEqual(idle, 10 * 60 - 1)

    def test_expired_page_visit_shows_expired_login(self):
        self.login("dr.anwar")
        self.set_last_activity(16 * 60)
        response = self.get("/doctor.html")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/?expired=1"))

    # --- page protection -----------------------------------------------------

    def test_pages_require_login(self):
        for page in ("admin.html", "admission.html", "vitals.html", "doctor.html",
                     "soap.html", "review.html", "handover.html"):
            with self.subTest(page=page):
                response = self.get("/" + page)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.headers["Location"].endswith("/"))

    def test_login_page_and_assets_are_public(self):
        self.assertEqual(self.get("/").status_code, 200)
        self.assertEqual(self.get("/login.html").status_code, 200)
        self.assertEqual(self.get("/js/auth.js").status_code, 200)

    def test_role_cannot_open_other_role_pages(self):
        self.login("nurse.sadia")
        response = self.get("/admin.html")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/vitals.html"))
        self.assertEqual(self.get("/review.html").status_code, 302)
        self.assertEqual(self.get("/handover.html").status_code, 200)

    def test_doctor_pages(self):
        self.login("dr.anwar")
        for page, status in (("doctor.html", 200), ("soap.html", 200), ("review.html", 200),
                             ("vitals.html", 200), ("admin.html", 302), ("admission.html", 302)):
            with self.subTest(page=page):
                self.assertEqual(self.get("/" + page).status_code, status)

    def test_logged_in_user_skips_login_page(self):
        self.login("admin.tahmina")
        response = self.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/admin.html"))

    def test_pages_are_not_cached(self):
        self.login("dr.anwar")
        self.assertEqual(self.get("/doctor.html").headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
