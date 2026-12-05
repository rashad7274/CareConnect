"""UC-03 patient admission and UC-04 bed management.

CRUD:
  Create  POST /api/patients                     admit a patient to a free bed
  Read    GET  /api/beds?department=             bed board with the current patient in each bed
          GET  /api/patients?department=&status= patient list (used by later pages too)
          GET  /api/patients/<id>
  Update  PUT  /api/patients/<id>                correct name, age, gender, diagnosis, doctor
          POST /api/patients/<id>/transfer       move to another free bed in the same ward
          PUT  /api/departments/<name>/beds      Admin: set how many beds a ward has
  Delete  POST /api/patients/<id>/discharge      soft delete: status becomes Discharged

Patients are never hard-deleted: their vitals, notes and reviews must stay linked.
Any logged-in user may read; only Admin may change admissions (admit, edit, transfer, discharge).
"""

import psycopg
from flask import Blueprint, g, jsonify, request

from auth import login_required, role_required
from db import NOW_SQL, get_db
from departments import is_clinical
from ews import HIGH_RISK
from notifications import notify_ward

bp = Blueprint("patients", __name__)

GENDERS = ("Male", "Female", "Other")
STATUSES = ("Admitted", "Discharged")
EDITOR_ROLES = ("Admin",)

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
    return get_db().execute(PATIENT_SELECT + " WHERE p.id = %s", (patient_id,)).fetchone()


def department_arg():
    department = request.args.get("department")
    if department is not None and not is_clinical(department):
        raise ValidationError("Unknown department.")
    return department


def check_doctor(doctor_id, department):
    """The attending doctor must be an active doctor of the patient's department."""
    try:
        doctor_id = int(doctor_id)
    except (TypeError, ValueError):
        raise ValidationError("Please choose an attending doctor.") from None

    doctor = get_db().execute(
        "SELECT id FROM users WHERE id = %s AND role = 'Doctor' AND is_active = 1 AND department = %s",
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
    # The bed row stays locked until the caller commits, so two admissions or transfers to
    # the same bed (or a bed removal) cannot run at the same moment.
    bed = db.execute("SELECT department, is_active FROM beds WHERE id = %s FOR NO KEY UPDATE",
                     (bed_id,)).fetchone()
    if bed is None or not bed["is_active"]:
        return "That bed does not exist."
    if bed["department"] != department:
        return f"Bed {bed_id} is not in the {department} ward."
    occupied = db.execute(
        "SELECT 1 FROM patients WHERE bed_id = %s AND status = 'Admitted'", (bed_id,)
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
           WHERE b.is_active = 1 AND (%(department)s::text IS NULL OR b.department = %(department)s)
           ORDER BY b.id""",
        {"department": department},
    ).fetchall()
    return jsonify(beds=[dict(row) for row in rows])


@bp.get("/api/doctors")
@login_required
def list_doctors():
    department = department_arg()
    rows = get_db().execute(
        """SELECT id, full_name, department FROM users
           WHERE role = 'Doctor' AND is_active = 1
             AND (%(department)s::text IS NULL OR department = %(department)s)
           ORDER BY full_name""",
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
        + """ WHERE p.status = %(status)s
                AND (%(department)s::text IS NULL OR p.department = %(department)s)
              ORDER BY CASE WHEN %(status)s::text = 'Discharged' THEN p.discharged_at END DESC NULLS LAST, p.bed_id
              LIMIT 200""",
        {"status": status, "department": department},
    ).fetchall()
    return jsonify(patients=[dict(row) for row in rows])


@bp.get("/api/patients/<int:patient_id>")
@login_required
def get_patient(patient_id):
    patient = fetch_patient(patient_id)
    if patient is None:
        return jsonify(error="Patient not found."), 404
    result = dict(patient)
    # Shown before a discharge, so nothing is closed without the user knowing.
    db = get_db()
    result["open_alerts"] = db.execute(
        """SELECT COUNT(*) FROM vitals v LEFT JOIN alert_acks a ON a.vital_id = v.id
           WHERE v.patient_id = %s AND v.ews >= %s AND a.id IS NULL""",
        (patient_id, HIGH_RISK),
    ).fetchone()[0]
    result["pending_notes"] = db.execute(
        "SELECT COUNT(*) FROM soap_notes WHERE patient_id = %s AND status = 'Submitted'", (patient_id,)
    ).fetchone()[0]
    return jsonify(patient=result)


# --- CREATE ------------------------------------------------------------------

@bp.post("/api/patients")
@role_required(*EDITOR_ROLES)
def admit_patient():
    data = request.get_json(silent=True) or {}
    department = data.get("department")
    if not is_clinical(department):
        raise ValidationError("Please choose a clinical department.")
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
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (details["full_name"], details["age"], details["gender"], details["diagnosis"],
             department, bed_id, details["attending_doctor_id"], g.user["id"]),
        )
        patient_id = cursor.fetchone()["id"]
        notify_ward(db, {"id": patient_id, "department": department,
                         "attending_doctor_id": details["attending_doctor_id"]},
                    "admission", f"New admission: {details['full_name']} ({bed_id})",
                    f"{details['full_name']}, {details['age']}, {details['diagnosis']}. "
                    f"Admitted to {department} by {g.user['full_name']}.")
        db.commit()
    except psycopg.IntegrityError:
        # Another user filled the bed at the same moment (unique index on admitted beds).
        db.rollback()
        return jsonify(error=f"Bed {bed_id} is already occupied."), 409

    return jsonify(patient=dict(fetch_patient(patient_id))), 201


# --- UPDATE ------------------------------------------------------------------

def admitted_patient_or_error(patient_id):
    # Locked until the request ends: a second change to this patient waits, then sees the result.
    get_db().execute("SELECT id FROM patients WHERE id = %s FOR NO KEY UPDATE", (patient_id,))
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
        """UPDATE patients SET full_name = %s, age = %s, gender = %s, diagnosis = %s,
                               attending_doctor_id = %s
           WHERE id = %s""",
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
        db.execute("UPDATE patients SET bed_id = %s WHERE id = %s", (to_bed, patient_id))
        db.execute(
            """INSERT INTO transfers (patient_id, from_bed_id, to_bed_id, transferred_by)
               VALUES (%s, %s, %s, %s)""",
            (patient_id, patient["bed_id"], to_bed, g.user["id"]),
        )
        notify_ward(db, patient, "transfer",
                    f"Bed transfer: {patient['full_name']} ({patient['bed_id']} to {to_bed})",
                    f"Moved by {g.user['full_name']}.")
        db.commit()
    except psycopg.IntegrityError:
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
        f"""UPDATE patients
           SET status = 'Discharged',
               discharged_at = {NOW_SQL},
               discharged_by = %s
           WHERE id = %s""",
        (g.user["id"], patient_id),
    )
    notify_ward(db, patient, "discharge", f"Discharged: {patient['full_name']} ({patient['bed_id']})",
                f"Discharged by {g.user['full_name']}. Bed {patient['bed_id']} is now free.")
    db.commit()
    return jsonify(patient=dict(fetch_patient(patient_id)))


# --- BED CAPACITY (Admin) ----------------------------------------------------
# A ward's size is changed by setting its bed count. Adding beds first brings back
# beds removed earlier (same ids), then creates new ones after the highest number.
# Removing beds takes the highest-numbered FREE beds; occupied beds are never removed.
# Removed beds are only marked inactive, because past patients and transfers refer to them.

MAX_BEDS_PER_WARD = 99  # Bed ids are the prefix plus two digits (B01-B99).


def ward_capacity(db, department):
    return db.execute(
        """SELECT d.name AS department, d.bed_prefix,
                  COUNT(b.id) AS beds,
                  COUNT(p.id) AS occupied
           FROM departments d
           LEFT JOIN beds b ON b.department = d.name AND b.is_active = 1
           LEFT JOIN patients p ON p.bed_id = b.id AND p.status = 'Admitted'
           WHERE d.name = %s
           GROUP BY d.name""",
        (department,),
    ).fetchone()


def capacity_json(row):
    data = dict(row)
    data["free"] = data["beds"] - data["occupied"]
    return data


@bp.get("/api/bed-capacity")
@role_required("Admin")
def list_bed_capacity():
    db = get_db()
    names = [row["name"] for row in db.execute(
        "SELECT name FROM departments WHERE is_clinical = 1 ORDER BY sort_order, name")]
    return jsonify(wards=[capacity_json(ward_capacity(db, name)) for name in names],
                   max_beds=MAX_BEDS_PER_WARD)


@bp.put("/api/departments/<department>/beds")
@role_required("Admin")
def set_bed_count(department):
    if not is_clinical(department):
        return jsonify(error="Only clinical departments have beds."), 404

    count = (request.get_json(silent=True) or {}).get("count")
    if isinstance(count, bool) or not isinstance(count, int):
        return jsonify(error="Bed count must be a whole number."), 400
    if not 0 <= count <= MAX_BEDS_PER_WARD:
        return jsonify(error=f"Bed count must be between 0 and {MAX_BEDS_PER_WARD}."), 400

    db = get_db()
    try:
        # No admission or transfer can slip in while beds are being removed (reading is still allowed).
        db.execute("LOCK TABLE beds IN EXCLUSIVE MODE")
        ward = ward_capacity(db, department)
        change = count - ward["beds"]

        if change < 0:
            if count < ward["occupied"]:
                db.rollback()
                return jsonify(
                    error=f"{department} has {ward['occupied']} occupied bed(s). "
                          f"Discharge or transfer patients before going below {ward['occupied']}."
                ), 409
            free = db.execute(
                """SELECT b.id FROM beds b
                   WHERE b.department = %s AND b.is_active = 1
                     AND NOT EXISTS (SELECT 1 FROM patients p
                                     WHERE p.bed_id = b.id AND p.status = 'Admitted')
                   ORDER BY b.id DESC LIMIT %s""",
                (department, -change),
            ).fetchall()
            db.execute("UPDATE beds SET is_active = 0 WHERE id = ANY(%s::text[])",
                       ([row["id"] for row in free],))

        elif change > 0:
            removed = db.execute(
                "SELECT id FROM beds WHERE department = %s AND is_active = 0 ORDER BY id LIMIT %s",
                (department, change),
            ).fetchall()
            db.execute("UPDATE beds SET is_active = 1 WHERE id = ANY(%s::text[])",
                       ([row["id"] for row in removed],))
            prefix = ward["bed_prefix"]
            numbers = [int(row["id"][len(prefix):]) for row in db.execute(
                "SELECT id FROM beds WHERE department = %s", (department,))
                if row["id"][len(prefix):].isdigit()]
            next_number = max(numbers, default=0) + 1
            for _ in range(change - len(removed)):
                if next_number > MAX_BEDS_PER_WARD:
                    db.rollback()
                    return jsonify(error=f"No more bed numbers are available in {department}."), 409
                db.execute("INSERT INTO beds (id, department) VALUES (%s, %s)",
                           (f"{prefix}{next_number:02d}", department))
                next_number += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    return jsonify(ward=capacity_json(ward_capacity(db, department)))
