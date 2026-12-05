"""PostgreSQL (Supabase) connection helpers for CareConnect.

The connection string comes from the DATABASE_URL environment variable (or .env). Requests
borrow a connection from a small pool, so the app does not reconnect to the cloud
database every time.
"""

import atexit
import os
import threading
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from flask import current_app, g
from psycopg import sql
from psycopg_pool import ConnectionPool

BASE_DIR = Path(__file__).resolve().parent

# Local settings from .env (not in Git). On Render the variables are set in the dashboard.
load_dotenv(BASE_DIR / ".env", encoding="utf-8-sig")
SCHEMA_PATH = BASE_DIR / "schema.sql"

# The current UTC time as ISO-8601 text. Same expression as the defaults in schema.sql.
NOW_SQL = """to_char(timezone('UTC', statement_timestamp()), 'YYYY-MM-DD"T"HH24:MI:SS"Z"')"""

POOL_SIZE = 5
TRANSACTION_POOLER_PORT = 6543

_pools = {}
_pools_lock = threading.Lock()


class Row:
    """One result row, readable by column name or position: row["name"], row[0], dict(row)."""

    __slots__ = ("_names", "_values")

    def __init__(self, names, values):
        self._names = names
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return self._values[self._names.index(key)]
            except ValueError:
                raise KeyError(key) from None
        return self._values[key]

    def keys(self):
        return list(self._names)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"Row({dict(zip(self._names, self._values))})"


def row_factory(cursor):
    names = tuple(column.name for column in cursor.description or ())
    return lambda values: Row(names, values)


def database_url():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Set it to your Supabase connection string "
            "(Connect > Session pooler). See README.md."
        )
    return url


# prepare_threshold=None: no server-side prepared statements (poolers may not keep them).
CONNECT_OPTIONS = {"row_factory": row_factory, "prepare_threshold": None}


def use_schema(conn, schema):
    """Point a connection at another schema (the tests use their own, never "public")."""
    if conn.info.port == TRANSACTION_POOLER_PORT:
        # There the setting is not kept between transactions, so queries could reach "public".
        raise RuntimeError("Use the Supabase Session pooler (port 5432), not the Transaction pooler.")
    conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    conn.commit()


def connect(url=None, schema=None):
    """Open a new connection with dict-like rows. The caller closes it."""
    conn = psycopg.connect(url or database_url(), **CONNECT_OPTIONS)
    if schema:
        use_schema(conn, schema)
    return conn


def get_pool(url, schema=None):
    with _pools_lock:
        pool = _pools.get((url, schema))
        if pool is None:
            pool = ConnectionPool(
                url,
                min_size=1,
                max_size=POOL_SIZE,
                kwargs=CONNECT_OPTIONS,
                configure=(lambda conn: use_schema(conn, schema)) if schema else None,
                # Replaces connections the server closed while the app was idle.
                check=ConnectionPool.check_connection,
                open=True,
            )
            _pools[(url, schema)] = pool
        return pool


def close_pools():
    with _pools_lock:
        while _pools:
            _pools.popitem()[1].close()


atexit.register(close_pools)


def get_db():
    """Return the connection for the current request (borrowed once per request)."""
    if "db" not in g:
        g.db_pool = get_pool(current_app.config["DATABASE_URL"], current_app.config["DB_SCHEMA"])
        g.db = g.db_pool.getconn()
    return g.db


def close_db(_exception=None):
    db = g.pop("db", None)
    if db is None:
        return
    pool = g.pop("db_pool")
    try:
        if not db.closed:
            db.rollback()  # Anything not committed by the request is discarded.
    except psycopg.Error:
        db.close()
    finally:
        pool.putconn(db)  # The pool throws away broken connections.


def create_schema(conn):
    """Drop and recreate every table from schema.sql. The caller commits."""
    conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))


def rows_to_dicts(rows):
    return [dict(row) for row in rows]
