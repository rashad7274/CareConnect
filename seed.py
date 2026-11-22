"""Create the CareConnect SQLite database and fill it with fictional demo data.

Usage:
    python seed.py          # create the database (refuses if it already exists)
    python seed.py --reset  # delete all data and start again

All people and patients below are fictional.
"""

import sys
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from db import DATABASE_PATH, connect, create_schema
from ews import calculate_ews

DEMO_PASSWORD = "123456"

USERS = [
    # username,        full name,            role,     rank, department
    ("dr.anwar",       "Dr. Anwar Rahman",   "Doctor", 7,    "Medicine"),
    ("dr.farhana",     "Dr. Farhana Islam",  "Doctor", 2,    "Medicine"),
    ("dr.imran",       "Dr. Imran Hossain",  "Doctor", 1,    "Surgery"),
    ("nurse.sadia",    "Sadia Akter",        "Nurse",  None, "Medicine"),
    ("nurse.mizanur",  "Mizanur Rahman",     "Nurse",  None, "Surgery"),
    ("admin.tahmina",  "Tahmina Khan",       "Admin",  None, "Administration"),
]
INACTIVE_USERS = {"nurse.mizanur"}

# Same occupied beds as the original admission.html demo board (B12 is left free).
PATIENTS = [
    # name,       age, gender,   diagnosis,                  bed
    ("A. Mia",    67, "Male",   "Type 2 diabetes, poorly controlled", "B01"),
    ("K. Das",    45, "Male",   "Community-acquired pneumonia",       "B03"),
    ("N. Begum",  58, "Female", "Hypertensive urgency",               "B06"),
    ("S. Ali",    39, "Male",   "Acute gastroenteritis",              "B08"),
    ("R. Khan",   72, "Male",   "COPD exacerbation",                  "B11"),
    ("T. Roy",    50, "Female", "Urinary tract infection",            "B13"),
    ("M. Haque",  61, "Male",   "Heart failure",                      "B15"),
    ("J. Sen",    33, "Female", "Dengue fever",                       "B18"),
]

# (bed, hours ago, temperature, pulse, systolic, diastolic, spo2, resp rate, nurse)
VITALS = [
    ("B03", 3.5, 37.4, 96, 118, 76, 95, 20, "nurse.sadia"),
    ("B06", 4.0, 37.0, 86, 125, 80, 97, 18, "nurse.sadia"),
    ("B11", 1.0, 38.4, 114, 96, 60, 91, 25, "nurse.sadia"),   # high EWS -> alert
    ("B11", 7.0, 37.8, 98, 112, 72, 94, 21, "nurse.sadia"),
]


def iso_hours_ago(hours):
    moment = datetime.now(timezone.utc) - timedelta(hours=hours)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def seed(conn):
    create_schema(conn)

    user_ids = {}
    for username, full_name, role, rank, department in USERS:
        cursor = conn.execute(
            """INSERT INTO users (username, password_hash, full_name, role, rank, department, is_active)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (username, generate_password_hash(DEMO_PASSWORD), full_name, role, rank,
             department, 0 if username in INACTIVE_USERS else 1),
        )
        user_ids[username] = cursor.lastrowid

    for number in range(1, 21):
        conn.execute("INSERT INTO beds (id, department) VALUES (?, 'Medicine')", (f"B{number:02d}",))
        conn.execute("INSERT INTO beds (id, department) VALUES (?, 'Surgery')", (f"S{number:02d}",))

    patient_ids = {}
    for name, age, gender, diagnosis, bed in PATIENTS:
        cursor = conn.execute(
            """INSERT INTO patients (full_name, age, gender, diagnosis, department, bed_id,
                                     attending_doctor_id, admitted_at, admitted_by)
               VALUES (?, ?, ?, ?, 'Medicine', ?, ?, ?, ?)""",
            (name, age, gender, diagnosis, bed, user_ids["dr.anwar"],
             iso_hours_ago(48), user_ids["admin.tahmina"]),
        )
        patient_ids[bed] = cursor.lastrowid

    for bed, hours, temp, pulse, sys_bp, dia_bp, spo2, resp, nurse in VITALS:
        conn.execute(
            """INSERT INTO vitals (patient_id, temperature, pulse, systolic, diastolic, spo2,
                                   resp_rate, ews, recorded_by, recorded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (patient_ids[bed], temp, pulse, sys_bp, dia_bp, spo2, resp,
             calculate_ews(temp, pulse, sys_bp, spo2, resp), user_ids[nurse], iso_hours_ago(hours)),
        )

    conn.commit()


def main():
    reset = "--reset" in sys.argv
    if DATABASE_PATH.exists() and not reset:
        print(f"Database already exists at {DATABASE_PATH}")
        print("Run 'python seed.py --reset' to delete all data and recreate it.")
        sys.exit(1)

    DATABASE_PATH.parent.mkdir(exist_ok=True)
    conn = connect()
    try:
        seed(conn)
    finally:
        conn.close()

    print(f"Database created at {DATABASE_PATH}")
    print(f"Demo logins (password '{DEMO_PASSWORD}' for all):")
    for username, full_name, role, _rank, _dept in USERS:
        note = " (inactive)" if username in INACTIVE_USERS else ""
        print(f"  {username:<15} {full_name} - {role}{note}")


if __name__ == "__main__":
    main()
