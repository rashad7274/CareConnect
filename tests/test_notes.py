"""Tests for UC-07 SOAP notes and UC-08 senior doctor review.

Base doctors: dr.anwar and dr.farhana (Medicine), dr.imran (Surgery). Any other doctor
of the same department may review a note.
Run from the project folder:  python -m unittest discover tests -v
"""

import unittest

from base import CareConnectTestCase

FULL = {"subjective": "Cough for 3 days", "objective": "Temp 38.4", "assessment": "Pneumonia",
        "plan": "Antibiotics, review in 24 h"}


class NotesTestCase(CareConnectTestCase):
    def setUp(self):
        super().setUp()
        conn = self.db()
        self.beds = {row["bed_id"]: row["id"] for row in conn.execute(
            "SELECT id, bed_id FROM patients WHERE status = 'Admitted'")}
        conn.close()
        self.patient = self.beds["B03"]
        self.login("dr.farhana")

    def as_user(self, username):
        self.client.post("/api/logout")
        self.login(username)

    def create(self, **sections):
        body = {"patient_id": self.patient, **sections}
        return self.client.post("/api/notes", json=body)

    def submitted_note(self):
        """A full note by dr.farhana, submitted; leaves dr.anwar (her reviewer) logged in."""
        note_id = self.create(**FULL).get_json()["note"]["id"]
        self.assertEqual(self.client.post(f"/api/notes/{note_id}/submit").status_code, 200)
        self.as_user("dr.anwar")
        return self.client.get(f"/api/notes/{note_id}").get_json()["note"]

    def review(self, note, decision, comment="", updated_at=None):
        return self.client.post(f"/api/notes/{note['id']}/review", json={
            "decision": decision, "comment": comment,
            "updated_at": updated_at if updated_at is not None else note["updated_at"]})

    # --- permissions ---------------------------------------------------------

    def test_doctor_only(self):
        for username in ("nurse.sadia", "admin.tahmina"):
            with self.subTest(username):
                self.as_user(username)
                self.assertEqual(self.client.get(f"/api/notes?patient_id={self.patient}").status_code, 403)
                self.assertEqual(self.create(**FULL).status_code, 403)
                self.assertEqual(self.client.get("/api/reviews/queue").status_code, 403)

    def test_other_department_can_read_but_not_write(self):
        note_id = self.create(**FULL).get_json()["note"]["id"]
        self.client.post(f"/api/notes/{note_id}/submit")
        draft_id = self.create(subjective="private draft").get_json()["note"]["id"]
        self.as_user("dr.imran")
        self.assertEqual(self.create(**FULL).status_code, 403)
        notes = self.client.get(f"/api/notes?patient_id={self.patient}").get_json()["notes"]
        self.assertEqual([n["id"] for n in notes], [note_id])          # others' drafts stay private
        self.assertEqual(self.client.get(f"/api/notes/{note_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/notes/{draft_id}").status_code, 404)
        self.assertEqual(self.client.put(f"/api/notes/{note_id}", json=FULL).status_code, 403)

    # --- create / edit / submit ----------------------------------------------

    def test_create_draft(self):
        response = self.create(subjective="  Cough  ")
        self.assertEqual(response.status_code, 201)
        note = response.get_json()["note"]
        self.assertEqual((note["status"], note["subjective"], note["author_name"]),
                         ("Draft", "Cough", "Dr. Farhana Islam"))
        self.assertTrue(note["created_at"].endswith("Z"))
        self.assertIsNone(note["latest_review"])

    def test_create_validation(self):
        self.assertEqual(self.client.post("/api/notes", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/notes", json={"patient_id": 999}).status_code, 404)
        self.assertEqual(self.create(plan="x" * 2001).status_code, 400)
        self.assertEqual(self.create(plan=["not text"]).status_code, 400)
        self.assertEqual(self.create(plan="x" * 2000).status_code, 201)

    def test_cannot_write_for_discharged_patient(self):
        self.as_user("nurse.sadia")
        self.as_admin("post", f"/api/patients/{self.patient}/discharge")
        self.as_user("dr.farhana")
        self.assertEqual(self.create(**FULL).status_code, 409)

    def test_edit_own_draft_only(self):
        note_id = self.create(subjective="a").get_json()["note"]["id"]
        response = self.client.put(f"/api/notes/{note_id}", json={**FULL})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["note"]["plan"], FULL["plan"])
        self.as_user("dr.anwar")
        # Someone else's draft is invisible, so it looks like it does not exist.
        self.assertEqual(self.client.put(f"/api/notes/{note_id}", json=FULL).status_code, 404)
        self.assertEqual(self.client.get(f"/api/notes/{note_id}").status_code, 404)

    def test_submit_needs_all_sections(self):
        note_id = self.create(subjective="a", objective="b").get_json()["note"]["id"]
        response = self.client.post(f"/api/notes/{note_id}/submit")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Assessment", response.get_json()["error"])

    def test_submit_with_body_saves_latest_text(self):
        note_id = self.create(subjective="old").get_json()["note"]["id"]
        response = self.client.post(f"/api/notes/{note_id}/submit", json=FULL)
        self.assertEqual(response.status_code, 200)
        note = response.get_json()["note"]
        self.assertEqual((note["status"], note["subjective"]), ("Submitted", FULL["subjective"]))
        self.assertIsNotNone(note["submitted_at"])

    def test_submitted_note_is_locked(self):
        note_id = self.create(**FULL).get_json()["note"]["id"]
        self.client.post(f"/api/notes/{note_id}/submit")
        self.assertEqual(self.client.put(f"/api/notes/{note_id}", json=FULL).status_code, 409)
        self.assertEqual(self.client.post(f"/api/notes/{note_id}/submit").status_code, 409)
        self.assertEqual(self.client.delete(f"/api/notes/{note_id}").status_code, 409)

    def test_list_hides_other_doctors_drafts(self):
        self.create(subjective="farhana draft")
        self.as_user("dr.anwar")
        self.create(subjective="anwar draft")
        notes = self.client.get(f"/api/notes?patient_id={self.patient}").get_json()["notes"]
        self.assertEqual([n["subjective"] for n in notes], ["anwar draft"])
        mine = self.client.get(f"/api/notes?patient_id={self.patient}&mine=1").get_json()["notes"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(self.client.get("/api/notes").status_code, 400)

    def test_delete_draft(self):
        note_id = self.create(subjective="a").get_json()["note"]["id"]
        self.assertEqual(self.client.delete(f"/api/notes/{note_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/notes/{note_id}").status_code, 404)

    # --- review queue --------------------------------------------------------

    def test_queue_shows_only_reviewable_notes(self):
        note = self.submitted_note()
        queue = self.client.get("/api/reviews/queue").get_json()["notes"]
        self.assertEqual([n["id"] for n in queue], [note["id"]])
        self.assertEqual(queue[0]["author_name"], "Dr. Farhana Islam")
        # Dashboard count follows the same rules.
        self.assertEqual(self.client.get("/api/dashboard").get_json()["counts"]["notes_awaiting"], 1)

        self.as_user("dr.farhana")  # the author sees nothing
        self.assertEqual(self.client.get("/api/reviews/queue").get_json()["notes"], [])
        self.assertEqual(self.client.get("/api/dashboard").get_json()["counts"]["notes_awaiting"], 0)
        self.as_user("dr.imran")  # other department
        self.assertEqual(self.client.get("/api/reviews/queue").get_json()["notes"], [])

    def test_any_other_doctor_of_department_can_review(self):
        self.as_user("dr.anwar")
        note_id = self.create(**FULL).get_json()["note"]["id"]
        self.client.post(f"/api/notes/{note_id}/submit")
        note = self.client.get(f"/api/notes/{note_id}").get_json()["note"]
        self.as_user("dr.farhana")
        self.assertEqual([n["id"] for n in self.client.get("/api/reviews/queue").get_json()["notes"]], [note_id])
        self.assertEqual(self.review(note, "Approved").status_code, 200)

    def test_cannot_review_own_note(self):
        self.as_user("dr.anwar")
        note_id = self.create(**FULL).get_json()["note"]["id"]
        self.client.post(f"/api/notes/{note_id}/submit")
        note = self.client.get(f"/api/notes/{note_id}").get_json()["note"]
        self.assertEqual(self.review(note, "Approved").status_code, 403)

    def test_other_department_cannot_review(self):
        note = self.submitted_note()
        self.as_user("dr.imran")
        self.assertEqual(self.review(note, "Approved").status_code, 403)

    # --- review decisions ----------------------------------------------------

    def test_approve_locks_note(self):
        note = self.submitted_note()
        response = self.review(note, "Approved")
        self.assertEqual(response.status_code, 200)
        approved = response.get_json()["note"]
        self.assertEqual(approved["status"], "Approved")
        self.assertEqual(approved["latest_review"]["reviewer_name"], "Dr. Anwar Rahman")
        self.assertEqual(self.review(approved, "Returned", "late").status_code, 409)
        self.as_user("dr.farhana")
        self.assertEqual(self.client.put(f"/api/notes/{note['id']}", json=FULL).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/notes/{note['id']}").status_code, 409)

    def test_return_requires_comment(self):
        note = self.submitted_note()
        self.assertEqual(self.review(note, "Returned", "   ").status_code, 400)
        self.assertEqual(self.review(note, "Maybe").status_code, 400)
        self.assertEqual(self.review(note, "Approved", "x" * 2001).status_code, 400)

    def test_return_then_resubmit_keeps_history(self):
        note = self.submitted_note()
        self.assertEqual(self.review(note, "Returned", "Add oxygen plan").status_code, 200)

        self.as_user("dr.farhana")
        returned = self.client.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.assertEqual(returned["status"], "Returned")
        self.assertEqual(returned["latest_review"]["comment"], "Add oxygen plan")
        edited = self.client.put(f"/api/notes/{note['id']}", json={**FULL, "plan": "Add O2"})
        self.assertEqual(edited.get_json()["note"]["status"], "Draft")
        self.assertEqual(self.client.post(f"/api/notes/{note['id']}/submit").status_code, 200)
        # A draft that was submitted before is part of the record and cannot be deleted.
        self.as_user("dr.anwar")
        resubmitted = self.client.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.assertEqual(self.review(resubmitted, "Approved").status_code, 200)

        history = self.client.get(f"/api/notes/{note['id']}").get_json()["note"]["reviews"]
        self.assertEqual([r["decision"] for r in history], ["Approved", "Returned"])

    def test_returned_then_edited_note_cannot_be_deleted(self):
        note = self.submitted_note()
        self.review(note, "Returned", "Fix")
        self.as_user("dr.farhana")
        self.client.put(f"/api/notes/{note['id']}", json=FULL)
        self.assertEqual(self.client.delete(f"/api/notes/{note['id']}").status_code, 409)

    def test_stale_review_rejected(self):
        note = self.submitted_note()
        response = self.review(note, "Approved", updated_at="2000-01-01T00:00:00Z")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.get_json()["stale"])
        self.assertEqual(self.review(note, "Approved", updated_at="").status_code, 409)
        conn = self.db()
        count = conn.execute("SELECT COUNT(*) FROM note_reviews").fetchone()[0]
        conn.close()
        self.assertEqual(count, 0)

    def test_dashboard_lists_notes_for_patient(self):
        note = self.submitted_note()
        notes = self.client.get(f"/api/notes?patient_id={self.patient}").get_json()["notes"]
        self.assertEqual([n["id"] for n in notes], [note["id"]])


if __name__ == "__main__":
    unittest.main()
