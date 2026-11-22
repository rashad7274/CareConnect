"""SQLite connection helpers for CareConnect."""

import sqlite3
from pathlib import Path

from flask import current_app, g

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "instance" / "careconnect.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"


def connect(path=DATABASE_PATH):
    """Open a connection with foreign keys enabled and dict-like rows."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    """Return the connection for the current request (opened once per request)."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def create_schema(conn):
    """Drop and recreate every table from schema.sql."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


def rows_to_dicts(rows):
    return [dict(row) for row in rows]
