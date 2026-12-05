"""UC-05 vital signs and Early Warning Score (EWS).

  Read    GET  /api/patients/<id>/vitals   readings for one patient, newest first
  Create  POST /api/patients/<id>/vitals   record a new reading

The server validates every value and calculates the EWS itself; any score sent
by the browser is ignored. Vitals are clinical records and are never edited or
deleted. Any logged-in user may read; only Nurses may record, and only for
admitted patients in their own department. Doctors see vitals on the dashboard.
"""

import math

import psycopg
from flask import Blueprint, g, jsonify, request

from auth import login_required, role_required
from db import get_db
from ews import HIGH_RISK, calculate_ews, risk_level
from notifications import notify, staff_ids
from patients import fetch_patient

bp = Blueprint("vitals", __name__)

RECORDER_ROLES = ("Nurse",)
DEFAULT_LIMIT = 20
MAX_LIMIT = 200

# name: (label, low, high, whole number?)  -- same limits as the CHECKs in schema.sql
FIELDS = {
    "temperature": ("Temperature", 25, 45, False),
    "pulse": ("Pulse", 20, 250, True),
    "systolic": ("Systolic BP", 40, 300, True),
    "diastolic": ("Diastolic BP", 20, 200, True),
    "spo2": ("SpO2", 0, 100, True),
    "resp_rate": ("Respiratory rate", 1, 70, True),
}

VITAL_SELECT = """
    SELECT v.id, v.patient_id, v.temperature, v.pulse, v.systolic, v.diastolic, v.spo2,
           v.resp_rate, v.ews, v.recorded_at, v.recorded_by, u.full_name AS recorded_by_name
    FROM vitals v
    JOIN users u ON u.id = v.recorded_by
"""


class ValidationError(Exception):
    pass


@bp.errorhandler(ValidationError)
def validation_failed(error):
    return jsonify(error=str(error)), 400


def to_json(row):
    vital = dict(row)
    vital["risk"] = risk_level(vital["ews"])
    return vital


def clean_number(data, name):
    label, low, high, whole = FIELDS[name]
    value = data.get(name)
    # bool is a subclass of int in Python, so reject it explicitly.
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValidationError(f"{label} is required.")
    try:
        number = float(value)
    except ValueError:
        raise ValidationError(f"{label} must be a number.") from None
    if not math.isfinite(number):
        raise ValidationError(f"{label} must be a number.")
    if whole:
        if not number.is_integer():
            raise ValidationError(f"{label} must be a whole number.")
        number = int(number)
    else:
        number = round(number, 1)
    if not low <= number <= high:
        raise ValidationError(f"{label} must be between {low} and {high}.")
    return number


def clean_vitals(data):
    values = {name: clean_number(data, name) for name in FIELDS}
    if values["diastolic"] >= values["systolic"]:
        raise ValidationError("Diastolic BP must be lower than systolic BP.")
    return values


# --- READ --------------------------------------------------------------------

@bp.get("/api/patients/<int:patient_id>/vitals")
@login_required
def list_vitals(patient_id):
    if fetch_patient(patient_id) is None:
        return jsonify(error="Patient not found."), 404
    try:
        limit = int(request.args.get("limit", DEFAULT_LIMIT))
    except ValueError:
        raise ValidationError("Limit must be a whole number.") from None
    limit = max(1, min(limit, MAX_LIMIT))

    rows = get_db().execute(
        VITAL_SELECT + " WHERE v.patient_id = %s ORDER BY v.recorded_at DESC, v.id DESC LIMIT %s",
        (patient_id, limit),
    ).fetchall()
    return jsonify(vitals=[to_json(row) for row in rows])


# --- CREATE ------------------------------------------------------------------

@bp.post("/api/patients/<int:patient_id>/vitals")
@role_required(*RECORDER_ROLES)
def record_vitals(patient_id):
    patient = fetch_patient(patient_id)
    if patient is None:
        return jsonify(error="Patient not found."), 404
    if patient["status"] != "Admitted":
        return jsonify(error="This patient has been discharged."), 409
    if patient["department"] != g.user["department"]:
        return jsonify(error=f"You can only record vitals for {g.user['department']} patients."), 403

    v = clean_vitals(request.get_json(silent=True) or {})
    score = calculate_ews(v["temperature"], v["pulse"], v["systolic"], v["spo2"], v["resp_rate"])

    db = get_db()
    try:
        cursor = db.execute(
            """INSERT INTO vitals (patient_id, temperature, pulse, systolic, diastolic, spo2,
                                   resp_rate, ews, recorded_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (patient_id, v["temperature"], v["pulse"], v["systolic"], v["diastolic"],
             v["spo2"], v["resp_rate"], score, g.user["id"]),
        )
        vital_id = cursor.fetchone()["id"]
        if score >= HIGH_RISK:
            notify(db, staff_ids(db, "Doctor", patient["department"]), "alert",
                   f"Critical alert: {patient['full_name']} ({patient['bed_id']})",
                   f"EWS {score} recorded by {g.user['full_name']}. Please review and acknowledge.",
                   "doctor.html")
        db.commit()
    except psycopg.IntegrityError:
        db.rollback()
        return jsonify(error="These vital signs could not be saved. Please check the values."), 400

    row = db.execute(VITAL_SELECT + " WHERE v.id = %s", (vital_id,)).fetchone()
    return jsonify(vital=to_json(row)), 201
