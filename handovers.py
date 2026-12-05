"""UC-09 shift handover summaries.

  POST /api/handovers        {department, shift}  build a summary now and store it
  GET  /api/handovers        saved summaries for the user's department (newest first)
  GET  /api/handovers/<id>   one saved summary

The summary is built on the server from the database and stored as a JSON
snapshot, so a saved handover always shows exactly what was handed over, even
after the live data changes. Every vital and note carries its source timestamp
and a "stale" flag when it is older than 24 hours at the time of the handover.
Nurses and Doctors may create and read handovers, for their own department only.
The shift is a label: data is not filtered by shift hours (open question B8).

A snapshot is built "as of" its time: only patients admitted then and not yet
discharged, and only vitals, acknowledgements, notes and reviews that existed
then. (Beds are the patients' current beds.)
"""

import json
from datetime import datetime, timedelta, timezone

from flask import Blueprint, g, jsonify, request

from auth import role_required
from db import get_db
from departments import is_clinical
from ews import HIGH_RISK, risk_level

bp = Blueprint("handovers", __name__)

HANDOVER_ROLES = ("Nurse", "Doctor")
SHIFTS = ("Morning", "Evening", "Night")
STALE_HOURS = 24
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse_time(value):
    return datetime.strptime(value, TIME_FORMAT).replace(tzinfo=timezone.utc)


def is_stale(value, now):
    return value is not None and now - parse_time(value) > timedelta(hours=STALE_HOURS)


def build_snapshot(department, now, db=None):
    db = db or get_db()
    at = now.strftime(TIME_FORMAT)
    patients = db.execute(
        """SELECT p.id, p.full_name, p.age, p.gender, p.diagnosis, p.bed_id, p.admitted_at,
                  d.full_name AS attending_doctor
           FROM patients p JOIN users d ON d.id = p.attending_doctor_id
           WHERE p.department = %s AND p.admitted_at <= %s
             AND (p.discharged_at IS NULL OR p.discharged_at > %s)
           ORDER BY p.bed_id""",
        (department, at, at),
    ).fetchall()

    rows = []
    for p in patients:
        vital = db.execute(
            """SELECT v.id, v.temperature, v.pulse, v.systolic, v.diastolic, v.spo2, v.resp_rate,
                      v.ews, v.recorded_at, u.full_name AS recorded_by,
                      ack.acknowledged_at, ad.full_name AS acknowledged_by
               FROM vitals v
               JOIN users u ON u.id = v.recorded_by
               LEFT JOIN alert_acks ack ON ack.vital_id = v.id AND ack.acknowledged_at <= %(at)s
               LEFT JOIN users ad ON ad.id = ack.doctor_id
               WHERE v.patient_id = %(patient)s AND v.recorded_at <= %(at)s
               ORDER BY v.recorded_at DESC, v.id DESC LIMIT 1""",
            {"patient": p["id"], "at": at},
        ).fetchone()

        open_alerts = db.execute(
            """SELECT COUNT(*) FROM vitals v
               LEFT JOIN alert_acks a ON a.vital_id = v.id AND a.acknowledged_at <= %(at)s
               WHERE v.patient_id = %(patient)s AND v.ews >= %(high)s AND v.recorded_at <= %(at)s
                 AND a.id IS NULL""",
            {"patient": p["id"], "high": HIGH_RISK, "at": at},
        ).fetchone()[0]

        note = db.execute(
            """SELECT n.id, n.assessment, n.plan, a.full_name AS author,
                      r.reviewed_at AS approved_at, ru.full_name AS approved_by
               FROM soap_notes n
               JOIN users a ON a.id = n.author_id
               JOIN note_reviews r ON r.note_id = n.id AND r.decision = 'Approved'
               JOIN users ru ON ru.id = r.reviewer_id
               WHERE n.patient_id = %(patient)s AND n.status = 'Approved' AND r.reviewed_at <= %(at)s
               ORDER BY r.reviewed_at DESC, r.id DESC LIMIT 1""",
            {"patient": p["id"], "at": at},
        ).fetchone()

        # Submitted by then and not yet decided by then.
        pending = db.execute(
            """SELECT COUNT(*) FROM soap_notes n
               WHERE n.patient_id = %(patient)s AND n.submitted_at <= %(at)s
                 AND n.status IN ('Submitted', 'Approved', 'Returned')
                 AND NOT EXISTS (SELECT 1 FROM note_reviews r WHERE r.note_id = n.id
                                 AND r.reviewed_at >= n.submitted_at AND r.reviewed_at <= %(at)s)""",
            {"patient": p["id"], "at": at},
        ).fetchone()[0]

        latest_vital = None
        if vital is not None:
            latest_vital = {
                key: vital[key] for key in ("id", "temperature", "pulse", "systolic", "diastolic",
                                            "spo2", "resp_rate", "ews", "recorded_at", "recorded_by")
            }
            latest_vital["risk"] = risk_level(vital["ews"])
            latest_vital["stale"] = is_stale(vital["recorded_at"], now)
            latest_vital["acknowledged_by"] = vital["acknowledged_by"]
            latest_vital["acknowledged_at"] = vital["acknowledged_at"]

        approved_note = None
        if note is not None:
            approved_note = dict(note)
            approved_note["stale"] = is_stale(note["approved_at"], now)

        rows.append({
            "patient_id": p["id"],
            "bed_id": p["bed_id"],
            "full_name": p["full_name"],
            "age": p["age"],
            "gender": p["gender"],
            "diagnosis": p["diagnosis"],
            "attending_doctor": p["attending_doctor"],
            "latest_vital": latest_vital,
            "unacknowledged_alerts": open_alerts,
            "approved_note": approved_note,
            "pending_notes": pending,
        })

    # Highest latest EWS first; patients with no vitals last.
    rows.sort(key=lambda r: (r["latest_vital"]["ews"] if r["latest_vital"] else -1), reverse=True)

    return {
        "generated_at": now.strftime(TIME_FORMAT),
        "stale_after_hours": STALE_HOURS,
        "counts": {
            "patients": len(rows),
            "high_ews": sum(1 for r in rows if r["latest_vital"] and r["latest_vital"]["ews"] >= HIGH_RISK),
            "unacknowledged_alerts": sum(r["unacknowledged_alerts"] for r in rows),
            "notes_awaiting": sum(r["pending_notes"] for r in rows),
        },
        "patients": rows,
    }


def to_json(row, with_snapshot=True):
    handover = {
        "id": row["id"],
        "department": row["department"],
        "shift": row["shift"],
        "created_at": row["created_at"],
        "created_by": row["created_by_name"],
    }
    if with_snapshot:
        handover["snapshot"] = json.loads(row["snapshot_json"])
    return handover


HANDOVER_SELECT = """
    SELECT h.id, h.department, h.shift, h.created_at, h.snapshot_json, u.full_name AS created_by_name
    FROM handovers h JOIN users u ON u.id = h.created_by
"""


@bp.post("/api/handovers")
@role_required(*HANDOVER_ROLES)
def create_handover():
    data = request.get_json(silent=True) or {}
    department = data.get("department", g.user["department"])
    shift = data.get("shift")
    if not is_clinical(department):
        return jsonify(error="Please choose a clinical department."), 400
    if shift not in SHIFTS:
        return jsonify(error="Shift must be Morning, Evening or Night."), 400
    if department != g.user["department"]:
        return jsonify(error=f"View only: you can create handovers for {g.user['department']} only."), 403

    db = get_db()
    # The database's clock, because it also stamps vitals, notes and admissions.
    now = db.execute("SELECT date_trunc('second', statement_timestamp())").fetchone()[0]
    now = now.astimezone(timezone.utc)
    snapshot = build_snapshot(department, now)
    cursor = db.execute(
        """INSERT INTO handovers (department, shift, created_by, created_at, snapshot_json)
           VALUES (%s, %s, %s, %s, %s) RETURNING id""",
        (department, shift, g.user["id"], snapshot["generated_at"], json.dumps(snapshot)),
    )
    handover_id = cursor.fetchone()["id"]
    db.commit()
    row = db.execute(HANDOVER_SELECT + " WHERE h.id = %s", (handover_id,)).fetchone()
    return jsonify(handover=to_json(row)), 201


@bp.get("/api/handovers")
@role_required(*HANDOVER_ROLES)
def list_handovers():
    # Any department may be viewed; the default is the user's own.
    department = request.args.get("department") or g.user["department"]
    if not is_clinical(department):
        return jsonify(error="Unknown department."), 400
    rows = get_db().execute(
        HANDOVER_SELECT + " WHERE h.department = %s ORDER BY h.created_at DESC, h.id DESC LIMIT 100",
        (department,),
    ).fetchall()
    return jsonify(handovers=[to_json(row, with_snapshot=False) for row in rows])


@bp.get("/api/handovers/<int:handover_id>")
@role_required(*HANDOVER_ROLES)
def get_handover(handover_id):
    row = get_db().execute(HANDOVER_SELECT + " WHERE h.id = %s", (handover_id,)).fetchone()
    if row is None:
        return jsonify(error="Handover not found."), 404
    return jsonify(handover=to_json(row))
