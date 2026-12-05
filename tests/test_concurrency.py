"""Two people changing the same beds at the same moment.

Run from the project folder:  python -m unittest discover tests -v
"""

import threading
import unittest

from base import CareConnectTestCase


class ConcurrencyTestCase(CareConnectTestCase):
    def admin_client(self):
        client = self.app.test_client()
        response = client.post("/api/login", json={"username": "admin.tahmina", "password": "123456"})
        self.assertEqual(response.status_code, 200)
        return client

    def admission(self, client, bed):
        doctors = client.get("/api/doctors?department=Medicine").get_json()["doctors"]
        return {"full_name": "Race Patient", "age": 40, "gender": "Male", "diagnosis": "Test",
                "department": "Medicine", "bed_id": bed, "attending_doctor_id": doctors[0]["id"]}

    def admitted_in(self, bed):
        conn = self.db()
        try:
            return conn.execute(
                "SELECT COUNT(*) FROM patients WHERE bed_id = %s AND status = 'Admitted'", (bed,)
            ).fetchone()[0]
        finally:
            conn.close()

    def test_two_admissions_to_one_bed(self):
        clients = [self.admin_client(), self.admin_client()]
        bodies = [self.admission(client, "B12") for client in clients]
        start = threading.Barrier(2)
        results = []

        def admit(client, body):
            start.wait()
            results.append(client.post("/api/patients", json=body).status_code)

        threads = [threading.Thread(target=admit, args=pair) for pair in zip(clients, bodies)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(sorted(results), [201, 409])
        self.assertEqual(self.admitted_in("B12"), 1)

    def test_admission_waits_for_a_bed_removal(self):
        client = self.admin_client()
        body = self.admission(client, "B12")
        results = []
        thread = threading.Thread(target=lambda: results.append(client.post("/api/patients", json=body)))

        removal = self.db()
        try:
            with removal.transaction():  # a bed removal that has not been saved yet
                removal.execute("LOCK TABLE beds IN EXCLUSIVE MODE")
                removal.execute("UPDATE beds SET is_active = 0 WHERE id = 'B12'")
                thread.start()
                thread.join(3)
                self.assertTrue(thread.is_alive(), "the admission did not wait for the removal")
        finally:
            removal.close()
            thread.join(60)
        self.assertEqual(results[0].status_code, 409)
        self.assertEqual(self.admitted_in("B12"), 0)

    def test_transfer_waits_for_a_discharge(self):
        client = self.admin_client()
        reader = self.db()
        patient = reader.execute("SELECT id FROM patients WHERE bed_id = 'B01'").fetchone()["id"]
        results = []
        thread = threading.Thread(target=lambda: results.append(
            client.post(f"/api/patients/{patient}/transfer", json={"to_bed_id": "B12"})))
        try:
            with reader.transaction():  # a discharge that has not been saved yet
                reader.execute("UPDATE patients SET status = 'Discharged' WHERE id = %s", (patient,))
                thread.start()
                thread.join(3)
                self.assertTrue(thread.is_alive(), "the transfer did not wait for the discharge")
        finally:
            reader.close()
            thread.join(60)
        self.assertEqual(results[0].status_code, 409)
        self.assertEqual(self.admitted_in("B12"), 0)


if __name__ == "__main__":
    unittest.main()
