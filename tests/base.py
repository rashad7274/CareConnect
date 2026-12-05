"""Shared setup for CareConnect tests.

The tests run against the PostgreSQL database in DATABASE_URL, but only inside
temporary schemas named careconnect_test_*, which are deleted when the run ends.
The "public" schema, where the real app keeps its data, is never changed.

A seeded template is built once per run; before each test it is copied into a
working schema, so every test starts with fresh data.
"""

import atexit
import os
import sys
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("CARECONNECT_SECRET_KEY", "test-only")  # importing app needs one

from psycopg import sql  # noqa: E402

from app import create_app  # noqa: E402
from db import close_pools, connect, create_schema, database_url  # noqa: E402
import seed  # noqa: E402

PREFIX = "careconnect_test_"
RUN = PREFIX + uuid.uuid4().hex[:8]
WORK = RUN + "_work"

# Parents before children, so rows can be copied in this order.
TABLES = ("departments", "users", "beds", "patients", "transfers", "vitals", "alert_acks",
          "soap_notes", "note_reviews", "handovers", "notifications")
NUMBERED = tuple(t for t in TABLES if t not in ("departments", "beds"))  # tables with auto ids

# Demo and base times are relative to "now", so an old template is rebuilt.
MAX_TEMPLATE_AGE = 5 * 60

_templates = {}   # demo flag -> (schema name, time built)
_schemas = set()  # everything this run created
_admin = None


def admin():
    """One autocommit connection used to manage the test schemas."""
    global _admin
    if _admin is None or _admin.closed:
        _admin = connect()
        _admin.autocommit = True
        _admin.execute("SET lock_timeout = '30s'")  # fail instead of hanging
    return _admin


def build_schema(schema, demo=None):
    """(Re)create the tables in a test schema; seed them when demo is True or False."""
    assert schema.startswith(PREFIX), schema
    admin().execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
    _schemas.add(schema)
    conn = connect(schema=schema)
    try:
        # schema.sql drops tables, so never continue unless we are inside the test schema.
        current = conn.execute("SELECT current_schema()").fetchone()[0]
        if current != schema:
            raise RuntimeError(f"Refusing to build tables: current schema is {current!r}, not {schema!r}")
        if demo is None:
            create_schema(conn)
            conn.commit()
        else:
            seed.seed(conn, demo=demo)
    finally:
        conn.close()


def template(demo):
    name, built = _templates.get(demo, (None, 0))
    if name is None or time.time() - built > MAX_TEMPLATE_AGE:
        name = f"{RUN}_{'demo' if demo else 'base'}"
        built = time.time()
        build_schema(name, demo=demo)
        _templates[demo] = (name, built)
    return name


def tables_in(schema):
    return admin().execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s", (schema,)
    ).fetchone()[0]


def fresh_database(demo=False):
    """Fill the working schema with a copy of the template and return its name."""
    source = template(demo)
    if tables_in(WORK) != len(TABLES):  # first test, or a test dropped a table
        build_schema(WORK)

    # Every table name is written with its test schema, in one round trip.
    def table(schema, name):
        return sql.Identifier(schema, name)

    statements = [sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(table(WORK, t) for t in TABLES))]
    statements += [sql.SQL("INSERT INTO {} SELECT * FROM {}").format(table(WORK, t), table(source, t))
                   for t in TABLES]
    statements += [
        sql.SQL("SELECT setval(pg_get_serial_sequence({}, 'id'), COALESCE(max(id), 0) + 1, false) FROM {}")
        .format(sql.Literal(f"{WORK}.{t}"), table(WORK, t))
        for t in NUMBERED
    ]
    admin().execute(sql.SQL("; ").join(statements))
    return WORK


@atexit.register
def drop_test_schemas():
    close_pools()
    for schema in sorted(_schemas):
        assert schema.startswith(PREFIX), schema
        admin().execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
    _schemas.clear()
    if _admin is not None:
        _admin.close()


class CareConnectTestCase(unittest.TestCase):
    demo_data = False  # True: the full demo data set instead of the small base set

    def setUp(self):
        self.schema = fresh_database(self.demo_data)
        self.app = create_app({"DATABASE_URL": database_url(), "DB_SCHEMA": self.schema,
                               "TESTING": True, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def get(self, path):
        """GET a URL and close the response (avoids unclosed-file warnings)."""
        response = self.client.get(path)
        response.get_data()
        response.close()
        return response

    def login(self, username, password=seed.DEMO_PASSWORD):
        response = self.client.post("/api/login", json={"username": username, "password": password})
        if response.status_code == 200:
            self.current_login = (username, password)
        return response

    def as_admin(self, method, path, **kwargs):
        """Admission changes (admit, edit, transfer, discharge) are Admin-only.
        Do one request as the admin, then log back in as the previous user."""
        previous = getattr(self, "current_login", None)
        self.client.post("/api/logout")
        self.login("admin.tahmina")
        response = getattr(self.client, method)(path, **kwargs)
        self.client.post("/api/logout")
        if previous:
            self.login(*previous)
        return response

    def db(self):
        """A direct connection to the test database, for checking what was saved.
        Autocommit, so it never holds locks that would block the next test."""
        conn = connect(schema=self.schema)
        conn.autocommit = True
        return conn
