"""UC-03 patient admission and UC-04 bed management.

CRUD:
  Create  POST /api/patients                     admit a patient to a free bed
  Read    GET  /api/beds?department=             bed board with the current patient in each bed
          GET  /api/patients?department=&status= patient list (used by later pages too)
          GET  /api/patients/<id>
  Update  PUT  /api/patients/<id>                correct name, age, gender, diagnosis, doctor
          POST /api/patients/<id>/transfer       move to another free bed in the same ward
  Delete  POST /api/patients/<id>/discharge      soft delete: status becomes Discharged

Patients are never hard-deleted: their vitals, notes and reviews must stay linked.
Any logged-in user may read; only Admin and Nurse may change admissions.
"""

import sqlite3

from flask import Blueprint, g, jsonify, request

from auth import login_required, role_required
from db import get_db

bp = Blueprint("patients", __name__)

DEPARTMENTS = ("Medicine", "Surgery")
GENDERS = ("Male", "Female", "Other")
STATUSES = ("Admitted", "Discharged")
EDITOR_ROLES = ("Admin", "Nurse")

PATIENT_SELECT = """
    SELECT p.id, p.full_name, p.age, p.gender, p.diagnosis, p.department, p.bed_id,
           p.status, p.admitted_at, p.discharged_at,
           p.attending_doctor_id, d.full_name AS attending_doctor
    FROM patients p
    JOIN users d ON d.id = p.attending_doctor_id
"""


class ValidationError(Exception):
    pass


def fetch_patient(patient_id):
    return get_db().execute(PATIENT_SELECT + " WHERE p.id = ?", (patient_id,)).fetchone()


def department_arg():
    department = request.args.get("department")
    if department is not None and department not in DEPARTMENTS:
        raise ValidationError("Department must be Medicine or Surgery.")
    return department


def check_doctor(doctor_id, department):
    """The attending doctor must be an active doctor of the patient's department."""
    try:
        doctor_id = int(doctor_id)
    except (TypeError, ValueError):
        raise ValidationError("Please choose an attending doctor.") from None

    doctor = get_db().execute(
        "SELECT id FROM users WHERE id = ? AND role = 'Doctor' AND is_active = 1 AND department = ?",
        (doctor_id, department),
    ).fetchone()
    if doctor is None:
        raise ValidationError(f"The attending doctor must be an active {department} doctor.")
    return doctor_id


def clean_details(data, department):
    """Validate the fields shared by admit and edit. Raises ValidationError."""
    full_name = str(data.get("full_name", "")).strip()
    diagnosis = str(data.get("diagnosis", "")).strip()
    gender = data.get("gender")

    if not full_name:
        raise ValidationError("Patient name is required.")
    if len(full_name) > 100:
        raise ValidationError("Patient name must be 100 characters or less.")

    try:
        age = int(data.get("age"))
    except (TypeError, ValueError):
        raise ValidationError("Age must be a whole number.") from None
    if not 0 <= age <= 130:
        raise ValidationError("Age must be between 0 and 130.")

    if gender not in GENDERS:
        raise ValidationError("Gender must be Male, Female or Other.")

    if not diagnosis:
        raise ValidationError("Diagnosis is required.")
    if len(diagnosis) > 200:
        raise ValidationError("Diagnosis must be 200 characters or less.")

    return {
        "full_name": full_name,
        "age": age,
        "gender": gender,
        "diagnosis": diagnosis,
        "attending_doctor_id": check_doctor(data.get("attending_doctor_id"), department),
    }


def free_bed(bed_id, department):
    """Return an error message if the bed cannot take a new patient, else None."""
    db = get_db()
    bed = db.execute("SELECT department FROM beds WHERE id = ?", (bed_id,)).fetchone()
    if bed is None:
        return "That bed does not exist."
    if bed["department"] != department:
        return f"Bed {bed_id} is not in the {department} ward."
    occupied = db.execute(
        "SELECT 1 FROM patients WHERE bed_id = ? AND status = 'Admitted'", (bed_id,)
    ).fetchone()
    if occupied:
        return f"Bed {bed_id} is already occupied."
    return None


@bp.errorhandler(ValidationError)
def validation_failed(error):
    return jsonify(error=str(error)), 400


# --- READ --------------------------------------------------------------------

@bp.get("/api/beds")
@login_required
def list_beds():
    department = department_arg()
    rows = get_db().execute(
        """SELECT b.id, b.department, p.id AS patient_id, p.full_name AS patient_name
           FROM beds b
           LEFT JOIN patients p ON p.bed_id = b.id AND p.status = 'Admitted'
           WHERE (:department IS NULL OR b.department = :department)
           ORDER BY b.id""",
        {"department": department},
    ).fetchall()
    return jsonify(beds=[dict(row) for row in rows])


@bp.get("/api/doctors")
@login_required
def list_doctors():
    department = department_arg()
    rows = get_db().execute(
        """SELECT id, full_name, rank, department FROM users
           WHERE role = 'Doctor' AND is_active = 1
             AND (:department IS NULL OR department = :department)
           ORDER BY rank DESC, full_name""",
        {"department": department},
    ).fetchall()
    return jsonify(doctors=[dict(row) for row in rows])


@bp.get("/api/patients")
@login_required
def list_patients():
    department = department_arg()
    status = request.args.get("status", "Admitted")
    if status not in STATUSES:
        raise ValidationError("Status must be Admitted or Discharged.")
    rows = get_db().execute(
        PATIENT_SELECT
        + """ WHERE p.status = :status
                AND (:department IS NULL OR p.department = :department)
              ORDER BY p.bed_id""",
        {"status": status, "department": department},
    ).fetchall()
    return jsonify(patients=[dict(row) for row in rows])


@bp.get("/api/patients/<int:patient_id>")
@login_required
def get_patient(patient_id):
    patient = fetch_patient(patient_id)
    if patient is None:
        return jsonify(error="Patient not found."), 404
    return jsonify(patient=dict(patient))


# --- CREATE ------------------------------------------------------------------

@bp.post("/api/patients")
@role_required(*EDITOR_ROLES)
def admit_patient():
    data = request.get_json(silent=True) or {}
    department = data.get("department")
    if department not in DEPARTMENTS:
        raise ValidationError("Department must be Medicine or Surgery.")
    details = clean_details(data, department)

    bed_id = str(data.get("bed_id", "")).strip().upper()
    problem = free_bed(bed_id, department)
    if problem:
        return jsonify(error=problem), 409

    db = get_db()
    try:
        cursor = db.execute(
            """INSERT INTO patients (full_name, age, gender, diagnosis, department, bed_id,
                                     attending_doctor_id, admitted_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (details["full_name"], details["age"], details["gender"], details["diagnosis"],
             department, bed_id, details["attending_doctor_id"], g.user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        # Another user filled the bed at the same moment (unique index on admitted beds).
        db.rollback()
        return jsonify(error=f"Bed {bed_id} is already occupied."), 409

    return jsonify(patient=dict(fetch_patient(cursor.lastrowid))), 201


# --- UPDATE ------------------------------------------------------------------

def admitted_patient_or_error(patient_id):
    patient = fetch_patient(patient_id)
    if patient is None:
        return None, (jsonify(error="Patient not found."), 404)
    if patient["status"] != "Admitted":
        return None, (jsonify(error="This patient has already been discharged."), 409)
    return patient, None


@bp.put("/api/patients/<int:patient_id>")
@role_required(*EDITOR_ROLES)
def update_patient(patient_id):
    patient, error = admitted_patient_or_error(patient_id)
    if error:
        return error

    # Department and bed are changed only through a transfer.
    details = clean_details(request.get_json(silent=True) or {}, patient["department"])
    db = get_db()
    db.execute(
        """UPDATE patients SET full_name = ?, age = ?, gender = ?, diagnosis = ?,
                               attending_doctor_id = ?
           WHERE id = ?""",
        (details["full_name"], details["age"], details["gender"], details["diagnosis"],
         details["attending_doctor_id"], patient_id),
    )
    db.commit()
    return jsonify(patient=dict(fetch_patient(patient_id)))


@bp.post("/api/patients/<int:patient_id>/transfer")
@role_required(*EDITOR_ROLES)
def transfer_patient(patient_id):
    patient, error = admitted_patient_or_error(patient_id)
    if error:
        return error

    to_bed = str((request.get_json(silent=True) or {}).get("to_bed_id", "")).strip().upper()
    if to_bed == patient["bed_id"]:
        return jsonify(error="The patient is already in that bed."), 400
    problem = free_bed(to_bed, patient["department"])
    if problem:
        return jsonify(error=problem), 409

    db = get_db()
    try:
        # Both changes are saved together, or neither is.
        db.execute("UPDATE patients SET bed_id = ? WHERE id = ?", (to_bed, patient_id))
        db.execute(
            """INSERT INTO transfers (patient_id, from_bed_id, to_bed_id, transferred_by)
               VALUES (?, ?, ?, ?)""",
            (patient_id, patient["bed_id"], to_bed, g.user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return jsonify(error=f"Bed {to_bed} is already occupied."), 409

    return jsonify(patient=dict(fetch_patient(patient_id)))


# --- DELETE (soft) -----------------------------------------------------------

@bp.post("/api/patients/<int:patient_id>/discharge")
@role_required(*EDITOR_ROLES)
def discharge_patient(patient_id):
    patient, error = admitted_patient_or_error(patient_id)
    if error:
        return error

    db = get_db()
    db.execute(
        """UPDATE patients
           SET status = 'Discharged',
               discharged_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
               discharged_by = ?
           WHERE id = ?""",
        (g.user["id"], patient_id),
    )
    db.commit()
    return jsonify(patient=dict(fetch_patient(patient_id)))
