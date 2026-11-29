"""Tests for Admin bed capacity: increase and decrease the number of beds in a ward.

Run from the project folder:  python -m unittest discover tests -v
"""

import sqlite3
import unittest

from base import CareConnectTestCase
from db import upgrade_schema


class BedCapacityTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        self.login("admin.tahmina")

    def ward(self, name):
        wards = self.client.get("/api/bed-capacity").get_json()["wards"]
        return next(w for w in wards if w["department"] == name)

    def set_beds(self, name, count):
        return self.client.put(f"/api/departments/{name}/beds", json={"count": count})

    def board(self, name):
        return [b["id"] for b in self.client.get(f"/api/beds?department={name}").get_json()["beds"]]

    def test_increase_adds_new_numbered_beds(self):
        before = self.ward("Cardiology")["beds"]
        response = self.set_beds("Cardiology", before + 3)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["ward"]["beds"], before + 3)
        self.assertIn(f"C{before + 3:02d}", self.board("Cardiology"))

    def test_decrease_removes_highest_free_beds_only(self):
        ward = self.ward("Medicine")
        target = ward["occupied"]
        self.assertEqual(self.set_beds("Medicine", target).status_code, 200)
        after = self.ward("Medicine")
        self.assertEqual(after["beds"], target)
        self.assertEqual(after["free"], 0)
        self.assertEqual(after["occupied"], ward["occupied"])  # no patient lost a bed

    def test_cannot_go_below_occupied(self):
        ward = self.ward("Medicine")
        self.assertGreater(ward["occupied"], 0)
        self.assertEqual(self.set_beds("Medicine", ward["occupied"] - 1).status_code, 409)
        self.assertEqual(self.ward("Medicine")["beds"], ward["beds"])

    def test_removed_bed_cannot_take_patients_and_comes_back(self):
        board = self.board("Cardiology")
        highest = board[-1]
        self.set_beds("Cardiology", len(board) - 1)
        self.assertNotIn(highest, self.board("Cardiology"))
        response = self.client.post("/api/patients", json={
            "full_name": "Test Patient", "age": 40, "gender": "Male", "diagnosis": "Test",
            "department": "Cardiology", "bed_id": highest})
        self.assertEqual(response.status_code, 400)
        self.set_beds("Cardiology", len(board))
        self.assertIn(highest, self.board("Cardiology"))  # same id is reused

    def test_department_counts_follow_active_beds(self):
        self.set_beds("Emergency", 4)
        depts = self.client.get("/api/departments").get_json()["departments"]
        self.assertEqual(next(d for d in depts if d["name"] == "Emergency")["beds"], 4)

    def test_validation(self):
        self.assertEqual(self.set_beds("Medicine", -1).status_code, 400)
        self.assertEqual(self.set_beds("Medicine", 100).status_code, 400)
        self.assertEqual(self.set_beds("Medicine", "5").status_code, 400)
        self.assertEqual(self.set_beds("Administration", 5).status_code, 404)

    def test_only_admin(self):
        self.client.post("/api/logout")
        self.login("nurse.sadia")
        self.assertEqual(self.set_beds("Medicine", 30).status_code, 403)
        self.assertEqual(self.client.get("/api/bed-capacity").status_code, 403)

    def test_bed_management_page_is_admin_only(self):
        self.assertEqual(self.get("/beds.html").status_code, 200)
        self.assertIn("beds.html", self.client.get("/api/me").get_json()["pages"])
        self.client.post("/api/logout")
        self.login("nurse.sadia")
        self.assertEqual(self.get("/beds.html").status_code, 302)
        self.assertNotIn("beds.html", self.client.get("/api/me").get_json()["pages"])

    def test_upgrade_adds_column_to_old_database(self):
        conn = sqlite3.connect(self.db_path)
        conn.executescript("""
            PRAGMA foreign_keys = OFF;
            CREATE TABLE beds_old (id TEXT PRIMARY KEY, department TEXT NOT NULL);
            INSERT INTO beds_old SELECT id, department FROM beds;
            DROP TABLE beds;
            ALTER TABLE beds_old RENAME TO beds;
        """)
        conn.close()
        upgrade_schema(self.db_path)
        upgrade_schema(self.db_path)  # safe to run twice
        conn = sqlite3.connect(self.db_path)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(beds)")]
        active = conn.execute("SELECT COUNT(*) FROM beds WHERE is_active = 1").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM beds").fetchone()[0]
        conn.close()
        self.assertIn("is_active", columns)
        self.assertEqual(active, total)


if __name__ == "__main__":
    unittest.main()
