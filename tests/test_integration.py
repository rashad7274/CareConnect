"""Whole-application integration checks (step 9).

- A second end-to-end flow: admit, update details, vitals, transfer, alert, note returned and
  resubmitted, approval, handover (the happy path is in test_full_flow.py).
- Duplicate submissions (double clicks, two users at once) are refused cleanly.
- Every API error is JSON, including unexpected database errors.
- Every API URL the pages call exists on the server (catches broken page wiring).

Run from the project folder:  python -m unittest discover tests -v
"""

import re
import unittest
from pathlib import Path

from base import CareConnectTestCase

STATIC = Path(__file__).resolve().parent.parent / "static"
HIGH = {"temperature": 38.6, "pulse": 112, "systolic": 98, "diastolic": 62, "spo2": 93, "resp_rate": 24}
FULL = {"subjective": "Breathless", "objective": "SpO2 93", "assessment": "Pneumonia", "plan": "Antibiotics"}


class IntegrationTestCase(CareConnectTestCase):
    def switch(self, username):
        self.client.post("/api/logout")
        self.assertEqual(self.login(username).status_code, 200, username)

    def doctor_id(self, name):
        doctors = self.client.get("/api/doctors?department=Medicine").get_json()["doctors"]
        return next(d["id"] for d in doctors if d["full_name"] == name)

    def admit(self, bed="B12"):
        return self.client.post("/api/patients", json={
            "full_name": "Rahim Uddin", "age": 54, "gender": "Male", "diagnosis": "Suspected pneumonia",
            "department": "Medicine", "bed_id": bed, "attending_doctor_id": self.doctor_id("Dr. Anwar Rahman"),
        })

    # --- second end-to-end flow ----------------------------------------------

    def test_flow_with_update_transfer_and_returned_note(self):
        c = self.client
        self.switch("admin.tahmina")   # only the admin admits, edits, transfers and discharges
        patient = self.admit().get_json()["patient"]
        pid = patient["id"]

        # Patient information is updated (UC-03).
        updated = c.put(f"/api/patients/{pid}", json={
            "full_name": "Rahim Uddin", "age": 55, "gender": "Male", "diagnosis": "Pneumonia, confirmed",
            "attending_doctor_id": self.doctor_id("Dr. Farhana Islam")}).get_json()["patient"]
        self.assertEqual((updated["age"], updated["attending_doctor"]), (55, "Dr. Farhana Islam"))

        # Vitals, then a transfer: the alert and history follow the patient (UC-04/05).
        self.switch("nurse.sadia")
        vital = c.post(f"/api/patients/{pid}/vitals", json=HIGH).get_json()["vital"]
        self.assertEqual(self.as_admin("post", f"/api/patients/{pid}/transfer", json={"to_bed_id": "B20"}).status_code, 200)
        self.assertEqual(len(c.get(f"/api/patients/{pid}/vitals").get_json()["vitals"]), 1)

        self.switch("dr.farhana")
        alert = next(a for a in c.get("/api/alerts").get_json()["alerts"] if a["vital_id"] == vital["id"])
        self.assertEqual(alert["bed_id"], "B20")
        c.post(f"/api/alerts/{vital['id']}/ack")

        # Note is returned with a comment, corrected, resubmitted, approved (UC-07/08).
        note = c.post("/api/notes", json={"patient_id": pid, **FULL}).get_json()["note"]
        c.post(f"/api/notes/{note['id']}/submit")
        self.switch("dr.anwar")
        opened = c.get(f"/api/notes/{note['id']}").get_json()["note"]
        c.post(f"/api/notes/{note['id']}/review",
               json={"decision": "Returned", "comment": "Add oxygen target", "updated_at": opened["updated_at"]})

        self.switch("dr.farhana")
        returned = c.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.assertEqual(returned["latest_review"]["comment"], "Add oxygen target")
        c.post(f"/api/notes/{note['id']}/submit", json={**FULL, "plan": "Antibiotics, O2 target 94-98%"})

        self.switch("dr.anwar")
        opened = c.get(f"/api/notes/{note['id']}").get_json()["note"]
        self.assertEqual(c.post(f"/api/notes/{note['id']}/review", json={
            "decision": "Approved", "comment": "", "updated_at": opened["updated_at"]}).status_code, 200)

        # Handover shows the patient in the new bed with the corrected plan (UC-09).
        self.switch("nurse.sadia")
        snap = c.post("/api/handovers", json={"department": "Medicine", "shift": "Evening"}
                      ).get_json()["handover"]["snapshot"]
        row = next(p for p in snap["patients"] if p["patient_id"] == pid)
        self.assertEqual((row["bed_id"], row["diagnosis"]), ("B20", "Pneumonia, confirmed"))
        self.assertEqual(row["approved_note"]["plan"], "Antibiotics, O2 target 94-98%")
        self.assertEqual(row["unacknowledged_alerts"], 0)

        # Discharge ends the flow; the record stays readable.
        self.assertEqual(self.as_admin("post", f"/api/patients/{pid}/discharge").status_code, 200)
        self.assertEqual(c.get(f"/api/patients/{pid}").get_json()["patient"]["status"], "Discharged")

    # --- duplicate submissions -----------------------------------------------

    def test_duplicate_submissions_refused(self):
        c = self.client
        self.switch("admin.tahmina")
        self.assertEqual(self.admit().status_code, 201)
        self.assertEqual(self.admit().status_code, 409)              # same bed twice
        pid = self.admit(bed="B14").get_json()["patient"]["id"]
        self.assertEqual(c.post(f"/api/patients/{pid}/discharge").status_code, 200)
        self.assertEqual(c.post(f"/api/patients/{pid}/discharge").status_code, 409)  # discharge twice

        self.switch("dr.anwar")
        vital_id = c.get("/api/alerts").get_json()["alerts"][0]["vital_id"]
        self.assertEqual(c.post(f"/api/alerts/{vital_id}/ack").status_code, 201)
        self.assertEqual(c.post(f"/api/alerts/{vital_id}/ack").status_code, 409)     # ack twice

        self.switch("dr.farhana")
        beds = {b["id"]: b["patient_id"] for b in c.get("/api/beds?department=Medicine").get_json()["beds"]}
        note = c.post("/api/notes", json={"patient_id": beds["B03"], **FULL}).get_json()["note"]
        self.assertEqual(c.post(f"/api/notes/{note['id']}/submit").status_code, 200)
        self.assertEqual(c.post(f"/api/notes/{note['id']}/submit").status_code, 409)  # submit twice

        self.switch("dr.anwar")
        opened = c.get(f"/api/notes/{note['id']}").get_json()["note"]
        body = {"decision": "Approved", "comment": "", "updated_at": opened["updated_at"]}
        self.assertEqual(c.post(f"/api/notes/{note['id']}/review", json=body).status_code, 200)
        self.assertEqual(c.post(f"/api/notes/{note['id']}/review", json=body).status_code, 409)  # review twice

        conn = self.db()
        reviews = conn.execute("SELECT COUNT(*) FROM note_reviews").fetchone()[0]
        acks = conn.execute("SELECT COUNT(*) FROM alert_acks").fetchone()[0]
        conn.close()
        self.assertEqual((reviews, acks), (1, 1))

    # --- error responses -----------------------------------------------------

    def test_api_errors_are_json(self):
        self.switch("nurse.sadia")
        cases = {
            "unknown route": (self.client.get("/api/does-not-exist"), 404),
            "wrong method": (self.client.delete("/api/beds"), 405),
            "not json body": (self.client.post("/api/handovers", data="x"), 400),
        }
        for name, (response, status) in cases.items():
            with self.subTest(name):
                self.assertEqual(response.status_code, status)
                self.assertTrue(response.is_json)
                self.assertIn("error", response.get_json())

    def test_database_error_returns_json_500(self):
        self.switch("nurse.sadia")
        conn = self.db()
        conn.execute("DROP TABLE alert_acks")  # break a query the handover needs
        conn.commit()
        conn.close()
        with self.assertLogs(self.app.logger, "ERROR"):
            response = self.client.post("/api/handovers", json={"department": "Medicine", "shift": "Night"})
        self.assertEqual(response.status_code, 500)
        self.assertIn("error", response.get_json())
        self.assertNotIn("alert_acks", response.get_json()["error"])  # no internals leaked
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM handovers").fetchone()[0], 0)
        conn.close()

    def test_unknown_page_still_html(self):
        response = self.get("/no-such-page.html")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.is_json)

    # --- page wiring ---------------------------------------------------------

    def test_every_api_url_in_pages_exists(self):
        adapter = self.app.url_map.bind("localhost")
        # First argument of each call, up to the top-level comma or closing bracket.
        call = re.compile(r"""(?:CareConnect\.api|fetch)\(\s*((?:`[^`]*`|"[^"]*"|'[^']*'|\([^()]*\)|[^,()])+)""")
        literal = re.compile(r"""^(`[^`]*`|"[^"]*"|'[^']*')$""")
        checked = 0
        for page in sorted(STATIC.rglob("*.html")) + sorted(STATIC.rglob("*.js")):
            text = page.read_text(encoding="utf-8")
            for arg in call.findall(text):
                # "/api/x/" + id + "/y"  ->  /api/x/1/y. An expression right after "/" or "=" is a value
                # (an id); one after a path word (e.g. "/api/dashboard" + query) is a query string.
                url = ""
                for piece in (p.strip() for p in arg.split("+")):
                    if literal.match(piece):
                        url += piece[1:-1]
                    else:
                        url += "1" if url.endswith(("/", "=")) else ""
                if not url.startswith("/api/"):
                    continue
                url = re.sub(r"(?<=[/=])\$\{[^}]*\}", "1", url)
                path = re.sub(r"\$\{[^}]*\}", "", url).split("?")[0]
                with self.subTest(page=page.name, url=url):
                    matched = False
                    for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                        try:
                            endpoint, _ = adapter.match(path, method=method)
                        except Exception:
                            continue
                        # The static-file catch-all matches any GET path, so it does not count.
                        if endpoint != "static":
                            matched = True
                            break
                    self.assertTrue(matched, f"{page.name} calls {url}, which has no route")
                checked += 1
        self.assertGreater(checked, 25)


if __name__ == "__main__":
    unittest.main()
