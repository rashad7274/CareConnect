"""Behaviour that matters because the database is a separate cloud server.

Run from the project folder:  python -m unittest discover tests -v
"""

import unittest
from unittest import mock

from base import CareConnectTestCase
from db import use_schema


class CloudTestCase(CareConnectTestCase):
    def test_nul_character_is_a_clear_error(self):
        response = self.client.post("/api/login", json={"username": "a\u0000", "password": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_handover_uses_the_database_clock(self):
        self.login("nurse.sadia")
        with mock.patch("handovers.datetime", wraps=__import__("datetime").datetime) as app_clock:
            response = self.client.post("/api/handovers", json={"department": "Medicine", "shift": "Night"})
        self.assertEqual(response.status_code, 201)
        app_clock.now.assert_not_called()

    def test_static_files_need_no_database(self):
        self.login("nurse.sadia")
        with mock.patch("auth.get_db", side_effect=AssertionError("database used")):
            self.assertEqual(self.get("/js/auth.js").status_code, 200)

    def test_transaction_pooler_is_refused_for_test_schemas(self):
        conn = mock.Mock()
        conn.info.port = 6543
        with self.assertRaises(RuntimeError):
            use_schema(conn, "careconnect_test_x")
        conn.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
