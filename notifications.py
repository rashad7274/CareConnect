"""Notifications for every role (bell icon in the page header).

  GET  /api/notifications?limit=        newest first, plus the unread count (any logged-in user)
  POST /api/notifications/<id>/read     mark one of your notifications as read
  POST /api/notifications/read-all      mark all of your notifications as read

Each notification is one row per person who should see it. The other modules call
notify() inside their own transaction, so a notification is saved together with the
change it describes (or not at all). The person who made the change is not notified.

Who is notified of what:
  high-EWS vital recorded              doctors of the patient's department
  critical alert acknowledged          the nurse who recorded the reading
  SOAP note submitted for review       other doctors of the author's department (who may review it)
  note approved / returned             the note's author
  patient admitted / transferred /     nurses of the patient's department and the attending doctor
    discharged
  new account sign-up                  all administrators
"""

from flask import Blueprint, g, jsonify, request

from auth import login_required
from db import get_db

bp = Blueprint("notifications", __name__)

DEFAULT_LIMIT = 20
MAX_LIMIT = 50


# --- used by the other modules ---------------------------------------------------

def notify(db, user_ids, kind, title, body="", link=None):
    """Add a notification for each user. Call before the caller's db.commit()."""
    actor = g.user["id"] if g.get("user") is not None else None
    for user_id in dict.fromkeys(user_ids):  # unique, order kept
        if user_id is None or user_id == actor:
            continue
        db.execute(
            "INSERT INTO notifications (user_id, kind, title, body, link) VALUES (?, ?, ?, ?, ?)",
            (user_id, kind, title, body, link),
        )


def staff_ids(db, role, department=None):
    """Active users with this role (in this department, when given)."""
    rows = db.execute(
        """SELECT id FROM users
           WHERE role = :role AND is_active = 1 AND (:department IS NULL OR department = :department)""",
        {"role": role, "department": department},
    ).fetchall()
    return [row["id"] for row in rows]


def reviewer_ids(db, department, author_id):
    """Active doctors who may review a note: same department, not the author."""
    rows = db.execute(
        """SELECT id FROM users
           WHERE role = 'Doctor' AND is_active = 1 AND department = ? AND id != ?""",
        (department, author_id),
    ).fetchall()
    return [row["id"] for row in rows]


def notify_ward(db, patient, kind, title, body=""):
    """A change to a patient: tell the ward's nurses and the attending doctor."""
    notify(db, staff_ids(db, "Nurse", patient["department"]), kind, title, body,
           f"vitals.html?patient={patient['id']}")
    notify(db, [patient["attending_doctor_id"]], kind, title, body, "doctor.html")


# --- API ---------------------------------------------------------------------------

def to_json(row):
    data = dict(row)
    data["read"] = data.pop("read_at") is not None
    return data


@bp.get("/api/notifications")
@login_required
def list_notifications():
    try:
        limit = int(request.args.get("limit", DEFAULT_LIMIT))
    except ValueError:
        return jsonify(error="limit must be a whole number."), 400
    limit = max(1, min(limit, MAX_LIMIT))

    db = get_db()
    rows = db.execute(
        """SELECT id, kind, title, body, link, created_at, read_at FROM notifications
           WHERE user_id = ? ORDER BY id DESC LIMIT ?""",
        (g.user["id"], limit),
    ).fetchall()
    unread = db.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL", (g.user["id"],)
    ).fetchone()[0]
    return jsonify(notifications=[to_json(row) for row in rows], unread=unread)


@bp.post("/api/notifications/<int:notification_id>/read")
@login_required
def mark_read(notification_id):
    db = get_db()
    row = db.execute("SELECT user_id FROM notifications WHERE id = ?", (notification_id,)).fetchone()
    if row is None or row["user_id"] != g.user["id"]:
        return jsonify(error="Notification not found."), 404
    db.execute(
        """UPDATE notifications SET read_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
           WHERE id = ? AND read_at IS NULL""",
        (notification_id,),
    )
    db.commit()
    return jsonify(ok=True)


@bp.post("/api/notifications/read-all")
@login_required
def mark_all_read():
    db = get_db()
    cursor = db.execute(
        """UPDATE notifications SET read_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
           WHERE user_id = ? AND read_at IS NULL""",
        (g.user["id"],),
    )
    db.commit()
    return jsonify(ok=True, marked=cursor.rowcount)
