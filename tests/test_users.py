"""Tests for UC-02 user management (create, read, update, deactivate).

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase

NEW_DOCTOR = {
    "full_name": "Dr. Karim Ahmed",
    "username": "dr.karim",
    "password": "secret1",
    "role": "Doctor",
    "department": "Surgery",
}


class UserManagementTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        self.login("admin.tahmina")
        self.admin_id = self.client.get("/api/me").get_json()["user"]["id"]

    def user_id(self, username):
        conn = self.db()
        row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        return row["id"]

    def create(self, **changes):
        return self.client.post("/api/users", json={**NEW_DOCTOR, **changes})

    def update(self, user_id, **fields):
        current = next(u for u in self.client.get("/api/users").get_json()["users"]
                       if u["id"] == user_id)
        body = {key: current[key] for key in ("full_name", "username", "role", "department")}
        body.update(fields)
        return self.client.put(f"/api/users/{user_id}", json=body)

    # --- permissions ---------------------------------------------------------

    def test_only_admin_can_use_user_api(self):
        self.client.post("/api/logout")
        self.assertEqual(self.client.get("/api/users").status_code, 401)

        for username in ("dr.anwar", "nurse.sadia"):
            with self.subTest(username=username):
                self.login(username)
                self.assertEqual(self.client.get("/api/users").status_code, 403)
                self.assertEqual(self.create().status_code, 403)
                self.assertEqual(self.client.patch(
                    f"/api/users/{self.admin_id}/status", json={"is_active": False}
                ).status_code, 403)
                self.client.post("/api/logout")

    # --- read ----------------------------------------------------------------

    def test_list_users(self):
        users = self.client.get("/api/users").get_json()["users"]
        self.assertEqual(len(users), 6)
        self.assertNotIn("password_hash", users[0])
        mizanur = next(u for u in users if u["username"] == "nurse.mizanur")
        self.assertFalse(mizanur["is_active"])

    # --- create --------------------------------------------------------------

    def test_create_user_and_log_in_as_them(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        user = response.get_json()["user"]
        self.assertNotIn("rank", user)
        self.assertTrue(user["is_active"])

        self.client.post("/api/logout")
        login = self.login("dr.karim", "secret1")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["redirect"], "/doctor.html")

    def test_password_is_stored_hashed(self):
        self.create()
        conn = self.db()
        stored = conn.execute(
            "SELECT password_hash FROM users WHERE username = 'dr.karim'"
        ).fetchone()[0]
        conn.close()
        self.assertNotEqual(stored, "secret1")
        self.assertNotIn("secret1", stored)

    def test_username_is_normalised(self):
        response = self.create(username="  Dr.Karim ")
        self.assertEqual(response.get_json()["user"]["username"], "dr.karim")

    def test_duplicate_username_rejected(self):
        response = self.create(username="dr.anwar")
        self.assertEqual(response.status_code, 409)

    def test_invalid_input_rejected(self):
        cases = {
            "no name": {"full_name": "  "},
            "bad username": {"username": "a b"},
            "short username": {"username": "ab"},
            "no password": {"password": ""},
            "short password": {"password": "12345"},
            "bad role": {"role": "Surgeon"},
            "doctor in Administration": {"department": "Administration"},
            "admin in Medicine": {"role": "Admin", "department": "Medicine"},
            "unknown department": {"department": "Dermatology"},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                response = self.create(**changes)
                self.assertEqual(response.status_code, 400, response.get_json())
                self.assertIn("error", response.get_json())
        self.assertEqual(len(self.client.get("/api/users").get_json()["users"]), 6)

    def test_rank_sent_by_browser_is_ignored(self):
        response = self.create(rank=5)  # doctors no longer have a rank
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("rank", response.get_json()["user"])

    # --- update --------------------------------------------------------------

    def test_update_user(self):
        farhana = self.user_id("dr.farhana")
        response = self.update(farhana, full_name="Dr. Farhana Islam Chowdhury")
        self.assertEqual(response.status_code, 200)
        user = response.get_json()["user"]
        self.assertEqual(user["full_name"], "Dr. Farhana Islam Chowdhury")

    def test_blank_password_keeps_old_password(self):
        sadia = self.user_id("nurse.sadia")
        self.update(sadia, password="")
        self.client.post("/api/logout")
        self.assertEqual(self.login("nurse.sadia").status_code, 200)

    def test_admin_can_reset_password(self):
        sadia = self.user_id("nurse.sadia")
        self.assertEqual(self.update(sadia, password="newpass1").status_code, 200)
        self.client.post("/api/logout")
        self.assertEqual(self.login("nurse.sadia").status_code, 401)
        self.assertEqual(self.login("nurse.sadia", "newpass1").status_code, 200)

    def test_update_to_taken_username_rejected(self):
        sadia = self.user_id("nurse.sadia")
        self.assertEqual(self.update(sadia, username="dr.anwar").status_code, 409)

    def test_update_validates_input(self):
        farhana = self.user_id("dr.farhana")
        self.assertEqual(self.update(farhana, full_name="  ").status_code, 400)

    def test_update_missing_user(self):
        response = self.client.put("/api/users/999", json=NEW_DOCTOR)
        self.assertEqual(response.status_code, 404)

    def test_admin_cannot_remove_own_admin_role(self):
        response = self.update(self.admin_id, role="Nurse", department="Medicine")
        self.assertEqual(response.status_code, 400)

    def test_doctor_with_patients_cannot_change_role(self):
        anwar = self.user_id("dr.anwar")   # attending doctor of the seeded patients
        response = self.update(anwar, role="Nurse")
        self.assertEqual(response.status_code, 409)
        self.assertIn("attending", response.get_json()["error"])

    def test_doctor_without_patients_can_change_role(self):
        imran = self.user_id("dr.imran")
        response = self.update(imran, role="Nurse")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["user"]["role"], "Nurse")

    # --- deactivate / activate (soft delete) ---------------------------------

    def test_deactivate_blocks_login_and_activate_restores_it(self):
        sadia = self.user_id("nurse.sadia")
        response = self.client.patch(f"/api/users/{sadia}/status", json={"is_active": False})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["user"]["is_active"])

        self.client.post("/api/logout")
        self.assertEqual(self.login("nurse.sadia").status_code, 403)

        self.login("admin.tahmina")
        self.client.patch(f"/api/users/{sadia}/status", json={"is_active": True})
        self.client.post("/api/logout")
        self.assertEqual(self.login("nurse.sadia").status_code, 200)

    def test_deactivated_user_is_kept_in_database(self):
        sadia = self.user_id("nurse.sadia")
        self.client.patch(f"/api/users/{sadia}/status", json={"is_active": False})
        users = self.client.get("/api/users").get_json()["users"]
        self.assertTrue(any(u["id"] == sadia for u in users))

    def test_admin_cannot_deactivate_self(self):
        response = self.client.patch(
            f"/api/users/{self.admin_id}/status", json={"is_active": False}
        )
        self.assertEqual(response.status_code, 400)

    def test_status_must_be_boolean(self):
        sadia = self.user_id("nurse.sadia")
        for value in ("no", 0, None):
            with self.subTest(value=value):
                response = self.client.patch(
                    f"/api/users/{sadia}/status", json={"is_active": value}
                )
                self.assertEqual(response.status_code, 400)

    def test_status_missing_user(self):
        response = self.client.patch("/api/users/999/status", json={"is_active": False})
        self.assertEqual(response.status_code, 404)


class RankMigrationTestCase(CareConnectTestCase):
    def test_upgrade_removes_rank_and_keeps_users(self):
        import sqlite3
        from db import upgrade_schema
        conn = sqlite3.connect(self.db_path)
        before = conn.execute("SELECT id, username FROM users ORDER BY id").fetchall()
        conn.executescript("""
            PRAGMA foreign_keys = OFF;
            CREATE TABLE users_old (
                id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, full_name TEXT NOT NULL, role TEXT NOT NULL,
                rank INTEGER, department TEXT NOT NULL REFERENCES departments(name),
                is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                CHECK ((role = 'Doctor' AND rank IS NOT NULL) OR (role <> 'Doctor' AND rank IS NULL)));
            INSERT INTO users_old SELECT id, username, password_hash, full_name, role,
                CASE role WHEN 'Doctor' THEN 5 END, department, is_active, created_at FROM users;
            DROP TABLE users;
            ALTER TABLE users_old RENAME TO users;
        """)
        conn.close()
        upgrade_schema(self.db_path)
        upgrade_schema(self.db_path)  # safe to run twice
        conn = sqlite3.connect(self.db_path)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(users)")]
        after = conn.execute("SELECT id, username FROM users ORDER BY id").fetchall()
        problems = conn.execute("PRAGMA foreign_key_check").fetchall()
        conn.close()
        self.assertNotIn("rank", columns)
        self.assertEqual(after, before)
        self.assertEqual(problems, [])
        self.assertEqual(self.login("dr.anwar").status_code, 200)


if __name__ == "__main__":
    unittest.main()
