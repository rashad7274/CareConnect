# CareConnect

A clinical workflow system for hospital wards. Doctors, nurses and administrators share one system for patient admission, beds, vital signs with Early Warning Scores (EWS), clinical notes, senior review and shift handover.

All people and patients in the demo data are fictional.

**Stack:** Python 3 + Flask (backend API), SQLite (database), plain HTML / CSS / JavaScript (pages in `static/`).

## Run the project

```bash
# 1. Create a virtual environment and install Flask
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt

# 2. Create the database with demo data (first time only)
python seed.py

# 3. Start the server
python -m flask --app app run --debug --port 8000
```

Open **http://127.0.0.1:8000** and log in with one of the accounts below.

- `python seed.py --reset` deletes all data and recreates the demo data.
- On some Windows computers port 5000 is blocked, which is why the command above uses port 8000.

## Login accounts

The password for **every** account below is **`123456`**.

### Admin

Lands on **Admission & Beds**. Can also open User Management and Bed Management.

| Username | Name | Department |
| --- | --- | --- |
| `admin.tahmina` | Tahmina Khan | Administration |
| `admin.faruk` | Faruk Ahmed | Administration |

### Doctors

Land on the **Dashboard**. Can also open SOAP Notes, Note Review and Handover. Doctors see vitals on the Dashboard but do not record them. Any other doctor of the same department can review a doctor's SOAP notes (never their own).

| Username | Name | Department | Status |
| --- | --- | --- | --- |
| `dr.nasrin` | Dr. Nasrin Chowdhury | Medicine | Active |
| `dr.anwar` | Dr. Anwar Rahman | Medicine | Active |
| `dr.kamal` | Dr. Kamal Uddin | Medicine | Active |
| `dr.farhana` | Dr. Farhana Islam | Medicine | Active |
| `dr.shirin` | Dr. Shirin Ahmed | Surgery | Active |
| `dr.habib` | Dr. Habib Mollah | Surgery | **Inactive** (cannot log in) |
| `dr.tanvir` | Dr. Tanvir Hasan | Surgery | Active |
| `dr.imran` | Dr. Imran Hossain | Surgery | Active |
| `dr.rafiq` | Dr. Rafiqul Alam | Cardiology | Active |
| `dr.mehnaz` | Dr. Mehnaz Kabir | Cardiology | Active |
| `dr.sumaiya` | Dr. Sumaiya Haque | Paediatrics | Active |
| `dr.arif` | Dr. Arif Mahmud | Paediatrics | Active |
| `dr.kabir` | Dr. Kabir Chowdhury | Orthopaedics | Active |
| `dr.nadia` | Dr. Nadia Sultana | Orthopaedics | Active |
| `dr.farzana` | Dr. Farzana Yasmin | Gynaecology | Active |
| `dr.lubna` | Dr. Lubna Akter | Gynaecology | Active |
| `dr.tarek` | Dr. Tarek Aziz | Emergency | Active |
| `dr.sabbir` | Dr. Sabbir Hossain | Emergency | Active |

### Nurses

Land on **Vital Signs**. Can also open Handover.

| Username | Name | Department | Status |
| --- | --- | --- | --- |
| `nurse.sadia` | Sadia Akter | Medicine | Active |
| `nurse.rina` | Rina Das | Medicine | Active |
| `nurse.parvin` | Parvin Sultana | Surgery | Active |
| `nurse.jamal` | Jamal Hossain | Surgery | Active |
| `nurse.mizanur` | Mizanur Rahman | Surgery | **Inactive** (cannot log in) |
| `nurse.shapla` | Shapla Roy | Cardiology | Active |
| `nurse.mitu` | Mitu Akter | Paediatrics | Active |
| `nurse.babul` | Babul Mia | Orthopaedics | Active |
| `nurse.rokeya` | Rokeya Begum | Gynaecology | Active |
| `nurse.joynal` | Joynal Abedin | Emergency | Active |

Staff can view any department but can only act (record vitals, write notes, create handovers) in their own.

New doctor and nurse accounts can also be made with **Create account** on the login page. They start inactive until an admin activates them in User Management.

## Use cases and pages

| Use case | Page | Who |
| --- | --- | --- |
| UC-01 Login, sessions, sign-up | `login.html`, `signup.html` | Everyone |
| UC-02 User management | `admin.html` | Admin |
| UC-03 Patient admission | `admission.html` | Admin |
| UC-04 Bed board, transfer, discharge | `admission.html` | Admin |
| UC-04 Bed management (add / remove beds) | `beds.html` | Admin |
| UC-05 Vital signs + Early Warning Score | `vitals.html` | Nurse |
| UC-06 Doctor dashboard + critical alerts | `doctor.html` | Doctor |
| UC-07 SOAP clinical notes | `soap.html` | Doctor |
| UC-08 Senior doctor review | `review.html` | Doctor |
| UC-09 Shift handover | `handover.html` | Nurse, Doctor |

Sessions end after 15 minutes without activity.

## Notifications

Every page has a bell in the header with the number of unread notifications. Click it to see the list. Clicking a notification marks it as read and opens the related page. New notifications also pop up in the bottom-right corner. The page checks for new ones every 30 seconds.

| Event | Who is notified |
| --- | --- |
| High-EWS vital signs recorded | Doctors of the patient's department |
| Critical alert acknowledged | The nurse who recorded the reading |
| SOAP note submitted for review | Other doctors of the same department (who may review it) |
| Note approved or returned | The doctor who wrote it |
| Patient admitted, transferred or discharged | Nurses of the patient's department and the attending doctor |
| New account sign-up | All admins |

The person who made the change is not notified about their own action.

## Run the tests

```bash
cd tests
python -m unittest discover .
```

Each test uses its own temporary database, so your real data in `instance/careconnect.db` is never touched.
