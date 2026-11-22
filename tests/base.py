"""Shared setup for CareConnect tests.

Each test gets its own temporary, freshly seeded database, so the real
instance/careconnect.db is never touched.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from db import connect  # noqa: E402
import seed  # noqa: E402


class CareConnectTestCase(unittest.TestCase):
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

    def db(self):
        """A direct connection to the test database, for checking what was saved."""
        return connect(self.db_path)
