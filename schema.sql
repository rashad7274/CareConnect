-- CareConnect database schema (SQLite)
-- All timestamps are stored as ISO-8601 UTC text, e.g. 2026-11-22T09:40:00Z

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS notifications;
DROP TABLE IF EXISTS handovers;
DROP TABLE IF EXISTS note_reviews;
DROP TABLE IF EXISTS soap_notes;
DROP TABLE IF EXISTS alert_acks;
DROP TABLE IF EXISTS vitals;
DROP TABLE IF EXISTS transfers;
DROP TABLE IF EXISTS patients;
DROP TABLE IF EXISTS beds;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS departments;

-- Hospital departments. The clinical ones have wards with beds (bed ids start with
-- bed_prefix, e.g. C01 for Cardiology). Administration has no beds or patients.
-- Add a department here (and its beds in seed.py) to make it available everywhere.
CREATE TABLE departments (
    name        TEXT    PRIMARY KEY,
    bed_prefix  TEXT    UNIQUE,
    is_clinical INTEGER NOT NULL DEFAULT 1 CHECK (is_clinical IN (0, 1)),
    sort_order  INTEGER NOT NULL DEFAULT 0,
    CHECK ((is_clinical = 1 AND bed_prefix IS NOT NULL) OR (is_clinical = 0 AND bed_prefix IS NULL))
);

INSERT INTO departments (name, bed_prefix, is_clinical, sort_order) VALUES
    ('Medicine',       'B',  1, 1),
    ('Surgery',        'S',  1, 2),
    ('Cardiology',     'C',  1, 3),
    ('Paediatrics',    'P',  1, 4),
    ('Orthopaedics',   'O',  1, 5),
    ('Gynaecology',    'G',  1, 6),
    ('Emergency',      'E',  1, 7),
    ('Administration', NULL, 0, 99);

-- UC-01 / UC-02: staff accounts
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    full_name     TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('Doctor', 'Nurse', 'Admin')),
    department    TEXT    NOT NULL REFERENCES departments(name),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- UC-04: beds in each ward
CREATE TABLE beds (
    id         TEXT PRIMARY KEY,               -- e.g. B01 (Medicine), S01 (Surgery), C01 (Cardiology)
    department TEXT NOT NULL REFERENCES departments(name),
    -- 0 = removed by an Admin. Kept (not deleted) because past patients and transfers refer to it.
    is_active  INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

-- UC-03: admitted / discharged patients
CREATE TABLE patients (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name           TEXT    NOT NULL,
    age                 INTEGER NOT NULL CHECK (age BETWEEN 0 AND 130),
    gender              TEXT    NOT NULL CHECK (gender IN ('Male', 'Female', 'Other')),
    diagnosis           TEXT    NOT NULL,
    department          TEXT    NOT NULL REFERENCES departments(name),
    bed_id              TEXT    REFERENCES beds(id),
    attending_doctor_id INTEGER NOT NULL REFERENCES users(id),
    status              TEXT    NOT NULL DEFAULT 'Admitted' CHECK (status IN ('Admitted', 'Discharged')),
    admitted_at         TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    discharged_at       TEXT,
    admitted_by         INTEGER REFERENCES users(id),
    discharged_by       INTEGER REFERENCES users(id)
);

-- A bed can hold only one currently admitted patient.
CREATE UNIQUE INDEX idx_one_patient_per_bed
    ON patients(bed_id) WHERE status = 'Admitted';

-- UC-04: bed / department movement history
CREATE TABLE transfers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id      INTEGER NOT NULL REFERENCES patients(id),
    from_bed_id     TEXT    NOT NULL REFERENCES beds(id),
    to_bed_id       TEXT    NOT NULL REFERENCES beds(id),
    transferred_by  INTEGER NOT NULL REFERENCES users(id),
    transferred_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- UC-05: vital-sign observations (never deleted)
CREATE TABLE vitals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id   INTEGER NOT NULL REFERENCES patients(id),
    temperature  REAL    NOT NULL CHECK (temperature BETWEEN 25 AND 45),
    pulse        INTEGER NOT NULL CHECK (pulse BETWEEN 20 AND 250),
    systolic     INTEGER NOT NULL CHECK (systolic BETWEEN 40 AND 300),
    diastolic    INTEGER NOT NULL CHECK (diastolic BETWEEN 20 AND 200),
    spo2         INTEGER NOT NULL CHECK (spo2 BETWEEN 0 AND 100),
    resp_rate    INTEGER NOT NULL CHECK (resp_rate BETWEEN 1 AND 70),
    ews          INTEGER NOT NULL,
    recorded_by  INTEGER NOT NULL REFERENCES users(id),
    recorded_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (diastolic < systolic)
);

CREATE INDEX idx_vitals_patient_time ON vitals(patient_id, recorded_at DESC);

-- UC-06: a doctor acknowledging a critical (high-EWS) vital reading
CREATE TABLE alert_acks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    vital_id         INTEGER NOT NULL UNIQUE REFERENCES vitals(id),
    doctor_id        INTEGER NOT NULL REFERENCES users(id),
    acknowledged_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- UC-07: SOAP clinical notes
CREATE TABLE soap_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id  INTEGER NOT NULL REFERENCES patients(id),
    author_id   INTEGER NOT NULL REFERENCES users(id),
    subjective  TEXT    NOT NULL DEFAULT '' CHECK (length(subjective) <= 2000),
    objective   TEXT    NOT NULL DEFAULT '' CHECK (length(objective)  <= 2000),
    assessment  TEXT    NOT NULL DEFAULT '' CHECK (length(assessment) <= 2000),
    plan        TEXT    NOT NULL DEFAULT '' CHECK (length(plan)       <= 2000),
    status      TEXT    NOT NULL DEFAULT 'Draft'
                CHECK (status IN ('Draft', 'Submitted', 'Approved', 'Returned')),
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    submitted_at TEXT
);

CREATE INDEX idx_notes_patient ON soap_notes(patient_id);
CREATE INDEX idx_notes_status  ON soap_notes(status);

-- UC-08: senior doctor review decisions (full history kept)
CREATE TABLE note_reviews (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id      INTEGER NOT NULL REFERENCES soap_notes(id),
    reviewer_id  INTEGER NOT NULL REFERENCES users(id),
    decision     TEXT    NOT NULL CHECK (decision IN ('Approved', 'Returned')),
    comment      TEXT    NOT NULL DEFAULT '',
    reviewed_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (decision = 'Approved' OR length(trim(comment)) > 0)
);

-- UC-09: saved shift handover summaries (snapshot stored as JSON)
CREATE TABLE handovers (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    department     TEXT    NOT NULL REFERENCES departments(name),
    shift          TEXT    NOT NULL CHECK (shift IN ('Morning', 'Evening', 'Night')),
    created_by     INTEGER NOT NULL REFERENCES users(id),
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    snapshot_json  TEXT    NOT NULL
);

-- Notifications: one row per person who should see it; read_at is set when they read it.
CREATE TABLE notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    kind        TEXT    NOT NULL,
    title       TEXT    NOT NULL,
    body        TEXT    NOT NULL DEFAULT '',
    link        TEXT,
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    read_at     TEXT
);
CREATE INDEX idx_notifications_user ON notifications(user_id, id);
