"""UC-06 doctor dashboard and critical alerts.

  GET  /api/dashboard               the doctor's ward: patients + latest vital, alerts, counts
  GET  /api/alerts                  unacknowledged high-EWS vitals in the doctor's ward
  POST /api/alerts/<vital_id>/ack   acknowledge one alert
  GET  /api/nav-counts              small numbers for the navigation bar badges (any logged-in user)

An alert is a vital whose EWS is High (see ews.HIGH_RISK) for an admitted patient
and that has no row in alert_acks. Alerts are identified by vital.id, so they
can never collide (old bug B7). Doctor only; a doctor sees and acknowledges
alerts for their own department only.
"""

import psycopg
from flask import Blueprint, g, jsonify, request

from auth import login_required, role_required
from db import get_db
from departments import is_clinical
from ews import HIGH_RISK, risk_level
from notifications import notify

bp = Blueprint("dashboard", __name__)

ALERT_SELECT = """
    SELECT v.id AS vital_id, v.patient_id, p.full_name, p.bed_id, p.department,
           v.temperature, v.pulse, v.systolic, v.diastolic, v.spo2, v.resp_rate, v.ews,
           v.recorded_at, u.full_name AS recorded_by_name
    FROM vitals v
    JOIN patients p ON p.id = v.patient_id
    JOIN users u ON u.id = v.recorded_by
    LEFT JOIN alert_acks a ON a.vital_id = v.id
    WHERE v.ews >= %(high)s AND a.id IS NULL
      AND p.status = 'Admitted' AND p.department = %(department)s
    ORDER BY v.recorded_at DESC, v.id DESC
"""


def open_alerts(department):
    rows = get_db().execute(ALERT_SELECT, {"high": HIGH_RISK, "department": department}).fetchall()
    return [dict(row, risk=risk_level(row["ews"])) for row in rows]


def ward_patients(department):
    """Admitted patients of a ward, each with their most recent vital (or None)."""
    rows = get_db().execute(
        """SELECT p.id, p.full_name, p.age, p.gender, p.diagnosis, p.department, p.bed_id,
                  p.admitted_at, p.attending_doctor_id, d.full_name AS attending_doctor,
                  v.id AS vital_id, v.temperature, v.pulse, v.systolic, v.diastolic, v.spo2,
                  v.resp_rate, v.ews, v.recorded_at
           FROM patients p
           JOIN users d ON d.id = p.attending_doctor_id
           LEFT JOIN vitals v ON v.id = (
               SELECT id FROM vitals WHERE patient_id = p.id
               ORDER BY recorded_at DESC, id DESC LIMIT 1)
           WHERE p.status = 'Admitted' AND p.department = %s
           ORDER BY p.bed_id""",
        (department,),
    ).fetchall()

    vital_fields = ("temperature", "pulse", "systolic", "diastolic", "spo2", "resp_rate",
                    "ews", "recorded_at")
    patients = []
    for row in rows:
        row = dict(row)
        vital_id = row.pop("vital_id")
        vital = {field: row.pop(field) for field in vital_fields}
        if vital_id is None:
            row["latest_vital"] = None
        else:
            row["latest_vital"] = dict(vital, id=vital_id, risk=risk_level(vital["ews"]))
        patients.append(row)
    return patients


def viewed_department():
    """?department= lets a doctor view another ward (read only); default is their own."""
    department = request.args.get("department") or g.user["department"]
    return department if is_clinical(department) else None


@bp.get("/api/dashboard")
@role_required("Doctor")
def dashboard():
    department = viewed_department()
    if department is None:
        return jsonify(error="Unknown department."), 400
    own = department == g.user["department"]
    patients = ward_patients(department)
    alerts = open_alerts(department)
    return jsonify(
        department=department,
        own_department=own,
        patients=patients,
        alerts=alerts,
        # The review queue is always the doctor's own (senior review stays in the department).
        counts={"patients": len(patients), "alerts": len(alerts),
                "notes_awaiting": reviewable_count() if own else None},
    )


def reviewable_count():
    """Same rules as the review queue (notes.review_queue): notes this doctor may review."""
    department = g.user["department"]
    return get_db().execute(
        """SELECT COUNT(*) FROM soap_notes n
           JOIN patients p ON p.id = n.patient_id
           JOIN users a ON a.id = n.author_id
           WHERE n.status = 'Submitted' AND n.author_id != %(me)s
             AND a.department = %(department)s AND p.department = %(department)s""",
        {"me": g.user["id"], "department": department},
    ).fetchone()[0]


@bp.get("/api/nav-counts")
@login_required
def nav_counts():
    if g.user["role"] != "Doctor":
        return jsonify(counts={})
    return jsonify(counts={
        "doctor.html": len(open_alerts(g.user["department"])),
        "review.html": reviewable_count(),
    })


@bp.get("/api/alerts")
@role_required("Doctor")
def list_alerts():
    department = viewed_department()
    if department is None:
        return jsonify(error="Unknown department."), 400
    return jsonify(alerts=open_alerts(department))


@bp.post("/api/alerts/<int:vital_id>/ack")
@role_required("Doctor")
def acknowledge(vital_id):
    db = get_db()
    vital = db.execute(
        """SELECT v.id, v.ews, v.recorded_by, p.id AS patient_id, p.full_name, p.bed_id, p.department
           FROM vitals v JOIN patients p ON p.id = v.patient_id WHERE v.id = %s""",
        (vital_id,),
    ).fetchone()
    if vital is None:
        return jsonify(error="Alert not found."), 404
    if vital["department"] != g.user["department"]:
        return jsonify(error=f"You can only acknowledge {g.user['department']} alerts."), 403
    if vital["ews"] < HIGH_RISK:
        return jsonify(error="This reading is not a critical alert."), 400

    try:
        db.execute("INSERT INTO alert_acks (vital_id, doctor_id) VALUES (%s, %s)", (vital_id, g.user["id"]))
        notify(db, [vital["recorded_by"]], "alert-ack",
               f"Alert acknowledged: {vital['full_name']} ({vital['bed_id']})",
               f"{g.user['full_name']} acknowledged the EWS {vital['ews']} reading you recorded.",
               f"vitals.html?patient={vital['patient_id']}")
        db.commit()
    except psycopg.IntegrityError:
        # Already acknowledged, possibly by another doctor a moment ago (vital_id is UNIQUE).
        db.rollback()
        previous = db.execute(
            """SELECT u.full_name, a.acknowledged_at FROM alert_acks a
               JOIN users u ON u.id = a.doctor_id WHERE a.vital_id = %s""",
            (vital_id,),
        ).fetchone()
        return jsonify(error=f"Already acknowledged by {previous['full_name']}.",
                       acknowledged_by=previous["full_name"],
                       acknowledged_at=previous["acknowledged_at"]), 409

    ack = db.execute(
        """SELECT a.vital_id, a.acknowledged_at, u.full_name AS acknowledged_by
           FROM alert_acks a JOIN users u ON u.id = a.doctor_id WHERE a.vital_id = %s""",
        (vital_id,),
    ).fetchone()
    return jsonify(ack=dict(ack)), 201
