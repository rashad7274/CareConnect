-- CareConnect database schema (SQLite)
-- All timestamps are stored as ISO-8601 UTC text, e.g. 2026-11-22T09:40:00Z

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS handovers;
DROP TABLE IF EXISTS note_reviews;
DROP TABLE IF EXISTS soap_notes;
DROP TABLE IF EXISTS alert_acks;
DROP TABLE IF EXISTS vitals;
DROP TABLE IF EXISTS transfers;
DROP TABLE IF EXISTS patients;
DROP TABLE IF EXISTS beds;
DROP TABLE IF EXISTS users;

-- UC-01 / UC-02: staff accounts
CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    full_name     TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('Doctor', 'Nurse', 'Admin')),
    rank          INTEGER,
    department    TEXT    NOT NULL CHECK (department IN ('Medicine', 'Surgery', 'Administration')),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    -- Doctors must have a rank in the 11-level hierarchy; other roles have none.
    CHECK ((role = 'Doctor' AND rank IS NOT NULL AND rank BETWEEN 1 AND 11)
           OR (role <> 'Doctor' AND rank IS NULL))
);

-- UC-04: beds in each ward
CREATE TABLE beds (
    id         TEXT PRIMARY KEY,               -- e.g. B01 (Medicine), S01 (Surgery)
    department TEXT NOT NULL CHECK (department IN ('Medicine', 'Surgery'))
);

-- UC-03: admitted / discharged patients
CREATE TABLE patients (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name           TEXT    NOT NULL,
    age                 INTEGER NOT NULL CHECK (age BETWEEN 0 AND 130),
    gender              TEXT    NOT NULL CHECK (gender IN ('Male', 'Female', 'Other')),
    diagnosis           TEXT    NOT NULL,
    department          TEXT    NOT NULL CHECK (department IN ('Medicine', 'Surgery')),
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
    department     TEXT    NOT NULL CHECK (department IN ('Medicine', 'Surgery')),
    shift          TEXT    NOT NULL CHECK (shift IN ('Morning', 'Evening', 'Night')),
    created_by     INTEGER NOT NULL REFERENCES users(id),
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    snapshot_json  TEXT    NOT NULL
);
