# CareConnect

A clinical workflow system for hospital wards. Doctors, nurses and administrators share one system for patient admission, beds, vital signs with Early Warning Scores (EWS), clinical notes, senior review and shift handover.

All people and patients in the demo data are fictional.

**Stack:** Python 3 + Flask (backend API), PostgreSQL on [Supabase](https://supabase.com) (database), plain HTML / CSS / JavaScript (pages in `static/`).

## Set up the database (once)

1. Create a project on Supabase.
2. Open **SQL Editor**, paste the whole of [`supabase/setup.sql`](supabase/setup.sql) and click **Run**. This creates the tables and the demo data.

> Running `setup.sql` again **deletes all data** and restores the demo. The demo times are counted from the moment you run it.

## Set the connection string

The app needs two settings: `DATABASE_URL` and `CARECONNECT_SECRET_KEY` (a long random text that signs logins; make one with `python -c "import secrets; print(secrets.token_hex(32))"`). In Supabase click **Connect** and copy the **Session pooler** string (port 5432). Put your database password in it (URL-encode characters such as `@ # / :`) and add `?sslmode=require`:

```text
postgresql://postgres.PROJECT_REF:PASSWORD@REGION_HOST.pooler.supabase.com:5432/postgres?sslmode=require
```

Copy `.env.example` to `.env` in the project folder and fill in `DATABASE_URL=` and `CARECONNECT_SECRET_KEY=`. Git ignores `.env`. A real environment variable with the same name takes priority over the file.

The Supabase project URL and API keys are not needed. Never commit the connection string.

## Run the project

```bash
# 1. Create a virtual environment and install the packages
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt

# 2. Start the server
python -m flask --app app run --debug --port 8000
```

Open **http://127.0.0.1:8000** and log in with one of the accounts below.

- Instead of `setup.sql`, `python seed.py` also creates the tables and demo data. `python seed.py --reset` deletes all data and recreates it.
- On some Windows computers port 5000 is blocked, which is why the command above uses port 8000.

## Deploy on Render

| Setting | Value |
| --- | --- |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `gunicorn app:app --workers 1 --threads 4 --bind 0.0.0.0:$PORT` |
| Environment | `DATABASE_URL` (the connection string), `CARECONNECT_SECRET_KEY` (a long random string), `PYTHON_VERSION` = `3.12.8` |
| Health Check Path | `/api/health` |

Choose a Render region close to your Supabase region, because every page makes several database queries.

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

The tests need `DATABASE_URL`. They work only inside temporary schemas named `careconnect_test_*`, which are deleted at the end, so the app's data in the `public` schema is not changed. Over the internet the run takes a while. If a run is interrupted, a leftover `careconnect_test_*` schema can be deleted in the Supabase SQL Editor.
