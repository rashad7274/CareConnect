"""UC-02: user management (Admin only).

CRUD:
  Create  POST  /api/users
  Read    GET   /api/users
  Update  PUT   /api/users/<id>
  Delete  PATCH /api/users/<id>/status   (soft delete: deactivate / reactivate)

Users are never hard-deleted, because patients, vitals, notes and reviews
refer to them. Deactivated users cannot log in.
"""

import re
import sqlite3

from flask import Blueprint, g, jsonify, request
from werkzeug.security import generate_password_hash

from auth import role_required
from db import get_db
from departments import clinical_departments, is_clinical

bp = Blueprint("users", __name__)

ROLES = ("Doctor", "Nurse", "Admin")
MIN_RANK, MAX_RANK = 1, 11
MIN_PASSWORD_LENGTH = 6
USERNAME_PATTERN = re.compile(r"^[a-z0-9._-]{3,30}$")

USER_COLUMNS = "id, username, full_name, role, rank, department, is_active, created_at"


class ValidationError(Exception):
    pass


def user_json(row):
    data = dict(row)
    data["is_active"] = bool(data["is_active"])
    return data


def fetch_user(user_id):
    return get_db().execute(
        f"SELECT {USER_COLUMNS} FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def clean_user_fields(data, creating):
    """Validate the form data and return clean values. Raises ValidationError."""
    full_name = str(data.get("full_name", "")).strip()
    username = str(data.get("username", "")).strip().lower()
    role = data.get("role")
    department = data.get("department")
    password = str(data.get("password") or "")
    rank = data.get("rank")

    if not full_name:
        raise ValidationError("Full name is required.")
    if len(full_name) > 100:
        raise ValidationError("Full name must be 100 characters or less.")

    if not USERNAME_PATTERN.match(username):
        raise ValidationError(
            "Username must be 3-30 characters: lowercase letters, numbers, dot, dash or underscore."
        )

    if role not in ROLES:
        raise ValidationError("Role must be Doctor, Nurse or Admin.")

    if role == "Admin":
        if department != "Administration":
            raise ValidationError("Admin users belong to the Administration department.")
    elif not is_clinical(department):
        raise ValidationError("Doctors and nurses must belong to a clinical department.")

    if role == "Doctor":
        if rank in (None, ""):
            raise ValidationError(f"Doctors need a rank from {MIN_RANK} to {MAX_RANK}.")
        try:
            rank = int(rank)
        except (TypeError, ValueError):
            raise ValidationError("Rank must be a whole number.") from None
        if not MIN_RANK <= rank <= MAX_RANK:
            raise ValidationError(f"Rank must be between {MIN_RANK} and {MAX_RANK}.")
    else:
        rank = None  # Only doctors have a rank.

    if creating and not password:
        raise ValidationError("An initial password is required.")
    if password and len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")

    return {
        "full_name": full_name,
        "username": username,
        "role": role,
        "department": department,
        "rank": rank,
        "password": password,
    }


def attending_count(doctor_id):
    """Admitted patients this doctor is attending."""
    return get_db().execute(
        "SELECT COUNT(*) FROM patients WHERE attending_doctor_id = ? AND status = 'Admitted'",
        (doctor_id,),
    ).fetchone()[0]


def username_taken(username, except_id=None):
    row = get_db().execute(
        "SELECT id FROM users WHERE username = ? AND id IS NOT ?", (username, except_id)
    ).fetchone()
    return row is not None


@bp.get("/api/users")
@role_required("Admin")
def list_users():
    rows = get_db().execute(
        f"SELECT {USER_COLUMNS} FROM users ORDER BY id"
    ).fetchall()
    return jsonify(users=[user_json(row) for row in rows])


@bp.post("/api/users")
@role_required("Admin")
def create_user():
    try:
        fields = clean_user_fields(request.get_json(silent=True) or {}, creating=True)
    except ValidationError as error:
        return jsonify(error=str(error)), 400

    if username_taken(fields["username"]):
        return jsonify(error="That username is already taken."), 409

    db = get_db()
    try:
        cursor = db.execute(
            """INSERT INTO users (username, password_hash, full_name, role, rank, department)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (fields["username"], generate_password_hash(fields["password"]),
             fields["full_name"], fields["role"], fields["rank"], fields["department"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return jsonify(error="That username is already taken."), 409

    return jsonify(user=user_json(fetch_user(cursor.lastrowid))), 201


@bp.put("/api/users/<int:user_id>")
@role_required("Admin")
def update_user(user_id):
    existing = fetch_user(user_id)
    if existing is None:
        return jsonify(error="User not found."), 404

    try:
        fields = clean_user_fields(request.get_json(silent=True) or {}, creating=False)
    except ValidationError as error:
        return jsonify(error=str(error)), 400

    if user_id == g.user["id"] and fields["role"] != "Admin":
        return jsonify(error="You cannot remove your own Admin role."), 400

    # A doctor's patients must keep an attending doctor of their own ward.
    if existing["role"] == "Doctor" and (fields["role"] != "Doctor"
                                         or fields["department"] != existing["department"]):
        patients = attending_count(user_id)
        if patients:
            return jsonify(
                error=f"This doctor is attending {patients} admitted patient(s). "
                      "Reassign them before changing the role or department."
            ), 409

    if username_taken(fields["username"], except_id=user_id):
        return jsonify(error="That username is already taken."), 409

    db = get_db()
    try:
        db.execute(
            """UPDATE users SET username = ?, full_name = ?, role = ?, rank = ?, department = ?
               WHERE id = ?""",
            (fields["username"], fields["full_name"], fields["role"], fields["rank"],
             fields["department"], user_id),
        )
        if fields["password"]:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(fields["password"]), user_id),
            )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return jsonify(error="That username is already taken."), 409

    return jsonify(user=user_json(fetch_user(user_id)))


@bp.patch("/api/users/<int:user_id>/status")
@role_required("Admin")
def set_user_status(user_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("is_active"), bool):
        return jsonify(error="is_active must be true or false."), 400

    if fetch_user(user_id) is None:
        return jsonify(error="User not found."), 404
    if user_id == g.user["id"] and not data["is_active"]:
        return jsonify(error="You cannot deactivate your own account."), 400

    user = fetch_user(user_id)
    if not data["is_active"] and user["role"] == "Doctor":
        patients = attending_count(user_id)
        if patients:
            return jsonify(
                error=f"This doctor is attending {patients} admitted patient(s). "
                      "Reassign them before deactivating the account."
            ), 409

    db = get_db()
    db.execute("UPDATE users SET is_active = ? WHERE id = ?", (int(data["is_active"]), user_id))
    db.commit()
    return jsonify(user=user_json(fetch_user(user_id)))


# ---------- Self sign-up (public) ------------------------------------------------
# Anyone can request a Doctor or Nurse account from the login page. The account is
# created INACTIVE: it cannot log in until an Admin checks the details (role, rank,
# department) and activates it in User Management. Admin accounts cannot be requested.

SIGNUP_ROLES = ("Doctor", "Nurse")


@bp.get("/api/signup/departments")
def signup_departments():
    """Clinical departments a new account can belong to (no login needed)."""
    return jsonify(departments=clinical_departments())


@bp.post("/api/signup")
def signup():
    data = request.get_json(silent=True) or {}
    if data.get("role") not in SIGNUP_ROLES:
        return jsonify(error="You can only request a Doctor or Nurse account."), 400
    try:
        fields = clean_user_fields(data, creating=True)
    except ValidationError as error:
        return jsonify(error=str(error)), 400

    if username_taken(fields["username"]):
        return jsonify(error="That username is already taken."), 409

    db = get_db()
    try:
        db.execute(
            """INSERT INTO users (username, password_hash, full_name, role, rank, department, is_active)
               VALUES (?, ?, ?, ?, ?, ?, 0)""",
            (fields["username"], generate_password_hash(fields["password"]),
             fields["full_name"], fields["role"], fields["rank"], fields["department"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return jsonify(error="That username is already taken."), 409

    return jsonify(
        message="Account created. An administrator must activate it before you can log in."
    ), 201
