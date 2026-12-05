"""Hospital departments (the `departments` table is the single source of truth).

  GET /api/departments   every department with its bed and patient counts (any logged-in user)

Access rule (owner's decision): staff may VIEW any clinical department, but only ACT
(record vitals, acknowledge alerts, write notes, create handovers) in their own.
Senior review stays inside the note's department. The admission desk (Admin only)
may admit to any department.
"""

from flask import Blueprint, g, jsonify

from auth import login_required
from db import get_db

bp = Blueprint("departments", __name__)


def clinical_departments(db=None):
    db = db or get_db()
    rows = db.execute("SELECT name FROM departments WHERE is_clinical = 1 ORDER BY sort_order, name").fetchall()
    return [row["name"] for row in rows]


def is_clinical(name, db=None):
    if not isinstance(name, str):
        return False
    db = db or get_db()
    row = db.execute("SELECT is_clinical FROM departments WHERE name = %s", (name,)).fetchone()
    return bool(row and row["is_clinical"])


def is_department(name, db=None):
    if not isinstance(name, str):
        return False
    db = db or get_db()
    return db.execute("SELECT 1 FROM departments WHERE name = %s", (name,)).fetchone() is not None


@bp.get("/api/departments")
@login_required
def list_departments():
    rows = get_db().execute(
        """SELECT d.name, d.bed_prefix, d.is_clinical,
                  (SELECT COUNT(*) FROM beds b WHERE b.department = d.name AND b.is_active = 1) AS beds,
                  (SELECT COUNT(*) FROM patients p WHERE p.department = d.name AND p.status = 'Admitted') AS admitted
           FROM departments d ORDER BY d.sort_order, d.name"""
    ).fetchall()
    mine = g.user["department"]
    return jsonify(
        departments=[dict(row, is_clinical=bool(row["is_clinical"]), is_mine=row["name"] == mine) for row in rows],
        mine=mine,
    )
