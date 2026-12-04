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


# Same as in schema.sql; added to databases created before notifications existed.
NOTIFICATIONS_TABLE = """
CREATE TABLE notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    kind        TEXT    NOT NULL,
    title       TEXT    NOT NULL,
    body        TEXT    NOT NULL DEFAULT '',
    link        TEXT,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    read_at     TEXT
);
CREATE INDEX idx_notifications_user ON notifications(user_id, id);
"""


# Users without the old doctor "rank" column (removed: any doctor of the department may review).
USERS_WITHOUT_RANK = """
CREATE TABLE users_new (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    full_name     TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('Doctor', 'Nurse', 'Admin')),
    department    TEXT    NOT NULL REFERENCES departments(name),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
INSERT INTO users_new (id, username, password_hash, full_name, role, department, is_active, created_at)
    SELECT id, username, password_hash, full_name, role, department, is_active, created_at FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
"""


def drop_user_rank(conn):
    """Rebuild the users table without "rank" (SQLite cannot drop a column used in a CHECK).
    Ids are kept, so every patient, vital, note and review still points at the same person."""
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.executescript("BEGIN;" + USERS_WITHOUT_RANK + "COMMIT;")
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            raise RuntimeError(f"Foreign key problems after removing rank: {broken[:5]}")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def upgrade_schema(path):
    """Bring an older database up to date without losing data (safe to run every start)."""
    if not Path(path).exists():
        return
    conn = connect(path)
    try:
        has_beds = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'beds'").fetchone()
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(beds)")}
        if has_beds and "is_active" not in columns:
            conn.execute("ALTER TABLE beds ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1 "
                         "CHECK (is_active IN (0, 1))")
            conn.commit()
        has_users = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone()
        has_notifications = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'notifications'").fetchone()
        if has_users and not has_notifications:
            conn.executescript(NOTIFICATIONS_TABLE)
        user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "rank" in user_columns:
            drop_user_rank(conn)
    finally:
        conn.close()


def rows_to_dicts(rows):
    return [dict(row) for row in rows]
