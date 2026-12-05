"""UC-07 SOAP clinical notes and UC-08 senior doctor review.

Notes (Doctor only, patients of the doctor's own department):
  GET    /api/notes?patient_id=&mine=1   notes for a patient (others' drafts are hidden)
  GET    /api/notes/<id>                 one note with its review history
  POST   /api/notes                      create a Draft
  PUT    /api/notes/<id>                 edit - author only, Draft or Returned only (becomes Draft)
  POST   /api/notes/<id>/submit          send for review - all four sections required
  POST   /api/notes/<id>/withdraw        author takes back a Submitted note (back to Draft)
  DELETE /api/notes/<id>                 delete - author only, never-submitted drafts only

Review (Doctor only):
  GET  /api/reviews/queue                Submitted notes this doctor may review
  POST /api/notes/<id>/review            {decision: Approved|Returned, comment, updated_at}

Review rules (all checked here, on the server): any other doctor of the same department
as the author and the patient may review, no self-review, a comment is required to return
a note, and updated_at must match the version the reviewer opened.
Approved notes are locked for good; reviews are kept in note_reviews and never deleted.
"""

from flask import Blueprint, g, jsonify, request

from auth import role_required
from db import NOW_SQL, get_db
from notifications import notify, reviewer_ids

bp = Blueprint("notes", __name__)

SECTIONS = ("subjective", "objective", "assessment", "plan")
MAX_SECTION = 2000
MAX_COMMENT = 2000
EDITABLE = ("Draft", "Returned")

NOTE_SELECT = """
    SELECT n.id, n.patient_id, p.full_name AS patient_name, p.bed_id, p.department, p.status AS patient_status,
           n.author_id, a.full_name AS author_name, a.department AS author_department,
           n.subjective, n.objective, n.assessment, n.plan, n.status,
           n.created_at, n.updated_at, n.submitted_at
    FROM soap_notes n
    JOIN patients p ON p.id = n.patient_id
    JOIN users a ON a.id = n.author_id
"""


class ValidationError(Exception):
    pass


@bp.errorhandler(ValidationError)
def validation_failed(error):
    return jsonify(error=str(error)), 400


# --- helpers -----------------------------------------------------------------

def reviews_for(note_id):
    rows = get_db().execute(
        """SELECT r.id, r.decision, r.comment, r.reviewed_at, r.reviewer_id,
                  u.full_name AS reviewer_name
           FROM note_reviews r JOIN users u ON u.id = r.reviewer_id
           WHERE r.note_id = %s ORDER BY r.reviewed_at DESC, r.id DESC""",
        (note_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def to_json(row, with_history=False):
    note = dict(row)
    history = reviews_for(note["id"])
    note["latest_review"] = history[0] if history else None
    if with_history:
        note["reviews"] = history
    return note


def reviewers_available(note):
    """Active doctors who may review this note: same department, not the author."""
    return get_db().execute(
        """SELECT COUNT(*) FROM users
           WHERE role = 'Doctor' AND is_active = 1 AND department = %s AND id != %s""",
        (note["author_department"], note["author_id"]),
    ).fetchone()[0]


def fetch_note(note_id):
    return get_db().execute(NOTE_SELECT + " WHERE n.id = %s", (note_id,)).fetchone()


def note_or_error(note_id):
    """A note the current doctor may see: any department (read only outside their own),
    but never someone else's draft."""
    note = fetch_note(note_id)
    if note is None:
        return None, (jsonify(error="Note not found."), 404)
    if note["status"] == "Draft" and note["author_id"] != g.user["id"]:
        return None, (jsonify(error="Note not found."), 404)
    return note, None


def lock_note(note_id):
    """Locked until the request ends: a second change to this note waits, then sees the result."""
    get_db().execute("SELECT id FROM soap_notes WHERE id = %s FOR UPDATE", (note_id,))


def own_editable_note(note_id):
    lock_note(note_id)
    note, error = note_or_error(note_id)
    if error:
        return None, error
    if note["author_id"] != g.user["id"]:
        return None, (jsonify(error="Only the author can change this note."), 403)
    if note["status"] not in EDITABLE:
        return None, (jsonify(error=f"This note is {note['status']} and can no longer be changed."), 409)
    if note["patient_status"] != "Admitted":
        return None, (jsonify(error="This patient has been discharged."), 409)
    return note, None


def clean_sections(data):
    values = {}
    for name in SECTIONS:
        value = data.get(name, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ValidationError(f"{name.capitalize()} must be text.")
        value = value.strip()
        if len(value) > MAX_SECTION:
            raise ValidationError(f"{name.capitalize()} must be {MAX_SECTION} characters or less.")
        values[name] = value
    return values


# --- notes: read -------------------------------------------------------------

@bp.get("/api/notes")
@role_required("Doctor")
def list_notes():
    try:
        patient_id = int(request.args.get("patient_id", ""))
    except ValueError:
        raise ValidationError("patient_id is required.") from None

    patient = get_db().execute("SELECT department FROM patients WHERE id = %s", (patient_id,)).fetchone()
    if patient is None:
        return jsonify(error="Patient not found."), 404

    mine = request.args.get("mine") == "1"
    rows = get_db().execute(
        NOTE_SELECT
        + """ WHERE n.patient_id = %(patient)s
                AND (n.author_id = %(me)s OR (%(mine)s = 0 AND n.status != 'Draft'))
              ORDER BY n.updated_at DESC, n.id DESC""",
        {"patient": patient_id, "me": g.user["id"], "mine": int(mine)},
    ).fetchall()
    return jsonify(notes=[to_json(row) for row in rows])


@bp.get("/api/notes/<int:note_id>")
@role_required("Doctor")
def get_note(note_id):
    note, error = note_or_error(note_id)
    if error:
        return error
    result = to_json(note, with_history=True)
    result["reviewers_available"] = reviewers_available(note)
    return jsonify(note=result)


# --- notes: create / update / submit / delete --------------------------------

@bp.post("/api/notes")
@role_required("Doctor")
def create_note():
    data = request.get_json(silent=True) or {}
    try:
        patient_id = int(data.get("patient_id"))
    except (TypeError, ValueError):
        raise ValidationError("Please choose a patient.") from None

    patient = get_db().execute(
        "SELECT department, status FROM patients WHERE id = %s", (patient_id,)).fetchone()
    if patient is None:
        return jsonify(error="Patient not found."), 404
    if patient["department"] != g.user["department"]:
        return jsonify(error=f"You can only write notes for {g.user['department']} patients."), 403
    if patient["status"] != "Admitted":
        return jsonify(error="This patient has been discharged."), 409

    s = clean_sections(data)
    db = get_db()
    cursor = db.execute(
        """INSERT INTO soap_notes (patient_id, author_id, subjective, objective, assessment, plan)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (patient_id, g.user["id"], s["subjective"], s["objective"], s["assessment"], s["plan"]),
    )
    note_id = cursor.fetchone()["id"]
    db.commit()
    return jsonify(note=to_json(fetch_note(note_id))), 201


@bp.put("/api/notes/<int:note_id>")
@role_required("Doctor")
def update_note(note_id):
    note, error = own_editable_note(note_id)
    if error:
        return error
    s = clean_sections(request.get_json(silent=True) or {})
    db = get_db()
    db.execute(
        f"""UPDATE soap_notes SET subjective = %s, objective = %s, assessment = %s, plan = %s,
                                  status = 'Draft', updated_at = {NOW_SQL}
            WHERE id = %s""",
        (s["subjective"], s["objective"], s["assessment"], s["plan"], note_id),
    )
    db.commit()
    return jsonify(note=to_json(fetch_note(note_id)))


@bp.post("/api/notes/<int:note_id>/submit")
@role_required("Doctor")
def submit_note(note_id):
    note, error = own_editable_note(note_id)
    if error:
        return error

    data = request.get_json(silent=True)
    s = clean_sections(data) if data else {name: note[name] for name in SECTIONS}
    missing = [name.capitalize() for name in SECTIONS if not s[name]]
    if missing:
        raise ValidationError("Please complete all four SOAP sections before submitting "
                              f"(missing: {', '.join(missing)}).")

    db = get_db()
    db.execute(
        f"""UPDATE soap_notes SET subjective = %s, objective = %s, assessment = %s, plan = %s,
                                  status = 'Submitted', updated_at = {NOW_SQL}, submitted_at = {NOW_SQL}
            WHERE id = %s""",
        (s["subjective"], s["objective"], s["assessment"], s["plan"], note_id),
    )
    notify(db, reviewer_ids(db, note["author_department"], note["author_id"]),
           "note-submitted", f"Note to review: {note['patient_name']} ({note['bed_id']})",
           f"{note['author_name']} submitted a SOAP note for senior review.", "review.html")
    db.commit()
    submitted = fetch_note(note_id)
    result = to_json(submitted)
    # Warn (not refuse) when nobody can review yet; the author can withdraw the note.
    result["reviewers_available"] = reviewers_available(submitted)
    return jsonify(note=result)


@bp.post("/api/notes/<int:note_id>/withdraw")
@role_required("Doctor")
def withdraw_note(note_id):
    note, error = note_or_error(note_id)
    if error:
        return error
    if note["author_id"] != g.user["id"]:
        return jsonify(error="Only the author can withdraw this note."), 403
    db = get_db()
    # Conditional update: if a reviewer decided first, the withdrawal is refused.
    cursor = db.execute(
        f"UPDATE soap_notes SET status = 'Draft', updated_at = {NOW_SQL} WHERE id = %s AND status = 'Submitted'",
        (note_id,),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return jsonify(error=f"This note is {note['status']} and can no longer be withdrawn."), 409
    db.commit()
    return jsonify(note=to_json(fetch_note(note_id)))


@bp.delete("/api/notes/<int:note_id>")
@role_required("Doctor")
def delete_note(note_id):
    lock_note(note_id)
    note, error = note_or_error(note_id)
    if error:
        return error
    if note["author_id"] != g.user["id"]:
        return jsonify(error="Only the author can delete this note."), 403
    if note["status"] != "Draft" or note["submitted_at"] is not None:
        # Anything that was ever submitted is part of the clinical record.
        return jsonify(error="Only drafts that were never submitted can be deleted."), 409
    db = get_db()
    db.execute("DELETE FROM soap_notes WHERE id = %s", (note_id,))
    db.commit()
    return jsonify(deleted=note_id)


# --- review ------------------------------------------------------------------

def review_problem(note):
    """Why the current doctor may not review this note, or None if they may."""
    me = g.user
    if note["status"] != "Submitted":
        return 409, f"This note is {note['status']}, not awaiting review."
    if note["author_id"] == me["id"]:
        return 403, "You cannot review your own note."
    if note["author_department"] != me["department"] or note["department"] != me["department"]:
        return 403, "You can only review notes from your own department."
    return None


@bp.get("/api/reviews/queue")
@role_required("Doctor")
def review_queue():
    me = g.user
    rows = get_db().execute(
        NOTE_SELECT
        + """ WHERE n.status = 'Submitted' AND n.author_id != %(me)s
                AND a.department = %(department)s AND p.department = %(department)s
              ORDER BY n.submitted_at, n.id""",
        {"me": me["id"], "department": me["department"]},
    ).fetchall()
    return jsonify(notes=[to_json(row) for row in rows])


@bp.post("/api/notes/<int:note_id>/review")
@role_required("Doctor")
def review_note(note_id):
    note = fetch_note(note_id)
    if note is None:
        return jsonify(error="Note not found."), 404
    problem = review_problem(note)
    if problem:
        status, message = problem
        return jsonify(error=message), status

    data = request.get_json(silent=True) or {}
    decision = data.get("decision")
    if decision not in ("Approved", "Returned"):
        raise ValidationError("Decision must be Approved or Returned.")
    comment = data.get("comment") or ""
    if not isinstance(comment, str):
        raise ValidationError("Comment must be text.")
    comment = comment.strip()
    if len(comment) > MAX_COMMENT:
        raise ValidationError(f"Comment must be {MAX_COMMENT} characters or less.")
    if decision == "Returned" and not comment:
        raise ValidationError("A reviewer comment is required when returning a note.")
    if data.get("updated_at") != note["updated_at"]:
        return jsonify(error="This note was updated after you opened it. Review the latest version.",
                       stale=True), 409

    db = get_db()
    # Only change the note if it is still the version the reviewer saw (guards two reviewers at once).
    cursor = db.execute(
        f"""UPDATE soap_notes SET status = %s, updated_at = {NOW_SQL}
            WHERE id = %s AND status = 'Submitted' AND updated_at = %s""",
        (decision, note_id, note["updated_at"]),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return jsonify(error="This note was updated after you opened it. Review the latest version.",
                       stale=True), 409
    db.execute(
        "INSERT INTO note_reviews (note_id, reviewer_id, decision, comment) VALUES (%s, %s, %s, %s)",
        (note_id, g.user["id"], decision, comment),
    )
    body = f"{decision} by {g.user['full_name']}."
    if decision == "Returned":
        body += f" Comment: {comment}"
    notify(db, [note["author_id"]], "note-" + decision.lower(),
           f"Note {decision.lower()}: {note['patient_name']} ({note['bed_id']})", body,
           f"soap.html?note={note_id}")
    db.commit()
    return jsonify(note=to_json(fetch_note(note_id), with_history=True))
