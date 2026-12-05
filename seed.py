"""Create the CareConnect tables in Supabase (PostgreSQL) and fill them with fictional demo data.

Needs the DATABASE_URL environment variable (see README.md).

Usage:
    python seed.py                 # create the tables with the full demo data set
    python seed.py --reset         # delete all data and start again
    python seed.py --reset --base  # only the small base data set (the one the tests use)

The base data is below. demo_data.py adds more staff, Surgery patients, history,
notes in every status and saved handovers on top of it.

All people and patients below are fictional.
"""

import sys
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

from db import connect, create_schema
from ews import calculate_ews

DEMO_PASSWORD = "123456"

USERS = [
    # username,        full name,            role,     department
    ("dr.anwar",       "Dr. Anwar Rahman",   "Doctor", "Medicine"),
    ("dr.farhana",     "Dr. Farhana Islam",  "Doctor", "Medicine"),
    ("dr.imran",       "Dr. Imran Hossain",  "Doctor", "Surgery"),
    ("nurse.sadia",    "Sadia Akter",        "Nurse",  "Medicine"),
    ("nurse.mizanur",  "Mizanur Rahman",     "Nurse",  "Surgery"),
    ("admin.tahmina",  "Tahmina Khan",       "Admin",  "Administration"),
]
INACTIVE_USERS = {"nurse.mizanur"}

# Beds per ward. Bed ids use the department's bed_prefix from schema.sql (B01, S01, C01...).
BED_COUNTS = {"Medicine": 20, "Surgery": 20, "Cardiology": 12, "Paediatrics": 12,
              "Orthopaedics": 12, "Gynaecology": 12, "Emergency": 10}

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


def seed(conn, demo=False):
    create_schema(conn)

    user_ids = {}
    for username, full_name, role, department in USERS:
        cursor = conn.execute(
            """INSERT INTO users (username, password_hash, full_name, role, department, is_active)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (username, generate_password_hash(DEMO_PASSWORD), full_name, role,
             department, 0 if username in INACTIVE_USERS else 1),
        )
        user_ids[username] = cursor.fetchone()["id"]

    for department, prefix in conn.execute(
            "SELECT name, bed_prefix FROM departments WHERE is_clinical = 1").fetchall():
        for number in range(1, BED_COUNTS.get(department, 10) + 1):
            conn.execute("INSERT INTO beds (id, department) VALUES (%s, %s)", (f"{prefix}{number:02d}", department))

    patient_ids = {}
    for name, age, gender, diagnosis, bed in PATIENTS:
        cursor = conn.execute(
            """INSERT INTO patients (full_name, age, gender, diagnosis, department, bed_id,
                                     attending_doctor_id, admitted_at, admitted_by)
               VALUES (%s, %s, %s, %s, 'Medicine', %s, %s, %s, %s) RETURNING id""",
            (name, age, gender, diagnosis, bed, user_ids["dr.anwar"],
             iso_hours_ago(48), user_ids["admin.tahmina"]),
        )
        patient_ids[bed] = cursor.fetchone()["id"]

    for bed, hours, temp, pulse, sys_bp, dia_bp, spo2, resp, nurse in VITALS:
        conn.execute(
            """INSERT INTO vitals (patient_id, temperature, pulse, systolic, diastolic, spo2,
                                   resp_rate, ews, recorded_by, recorded_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (patient_ids[bed], temp, pulse, sys_bp, dia_bp, spo2, resp,
             calculate_ews(temp, pulse, sys_bp, spo2, resp), user_ids[nurse], iso_hours_ago(hours)),
        )

    if demo:
        from demo_data import add_demo_data
        add_demo_data(conn, user_ids, patient_ids, DEMO_PASSWORD)

    conn.commit()


def tables_exist(conn):
    return conn.execute("SELECT to_regclass(current_schema() || '.users') IS NOT NULL").fetchone()[0]


def main():
    reset = "--reset" in sys.argv
    demo = "--base" not in sys.argv
    conn = connect()
    try:
        if tables_exist(conn) and not reset:
            print("The CareConnect tables already exist in this database.")
            print("Run 'python seed.py --reset' to delete all data and recreate it.")
            sys.exit(1)
        seed(conn, demo=demo)
        users = conn.execute(
            "SELECT username, full_name, role, department, is_active FROM users ORDER BY role, department, username"
        ).fetchall()
    finally:
        conn.close()

    print(f"Database created ({'full demo' if demo else 'base'} data)")
    print(f"Demo logins (password '{DEMO_PASSWORD}' for all):")
    for row in users:
        note = " (inactive)" if not row["is_active"] else ""
        print(f"  {row['username']:<15} {row['full_name']} - {row['role']}, {row['department']}{note}")


if __name__ == "__main__":
    main()
