-- Ambulance Dispatch & Emergency Response System — database schema
-- Flask + SQLite. Run once: python3 seed.py  (or sqlite3 ambulance.db < schema.sql)
-- Foreign keys are enforced by the app (PRAGMA foreign_keys = ON on every connection).

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'dispatcher'
                  CHECK (role IN ('super_admin','admin','dispatcher','paramedic','driver','hospital_coordinator')),
    phone         TEXT DEFAULT '',
    hospital_id   INTEGER REFERENCES hospitals (id) ON DELETE SET NULL,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS hospitals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    address         TEXT NOT NULL DEFAULT '',
    phone           TEXT NOT NULL DEFAULT '',
    er_phone        TEXT DEFAULT '',
    total_beds      INTEGER NOT NULL DEFAULT 0 CHECK (total_beds >= 0),
    available_beds  INTEGER NOT NULL DEFAULT 0 CHECK (available_beds >= 0),
    icu_beds        INTEGER NOT NULL DEFAULT 0 CHECK (icu_beds >= 0),
    er_status       TEXT NOT NULL DEFAULT 'open'
                    CHECK (er_status IN ('open','busy','divert','closed')),
    specialties     TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ambulances (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_number     TEXT NOT NULL UNIQUE,
    vehicle_type    TEXT NOT NULL DEFAULT 'BLS'
                    CHECK (vehicle_type IN ('BLS','ALS','ICU','Neonatal','Bike')),
    make_model      TEXT DEFAULT '',
    plate_number    TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'available'
                    CHECK (status IN ('available','on_call','maintenance','out_of_service')),
    base_station    TEXT DEFAULT '',
    odometer_km     INTEGER NOT NULL DEFAULT 0 CHECK (odometer_km >= 0),
    last_service    TEXT DEFAULT '',
    notes           TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS staff (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('paramedic','driver','emt','doctor')),
    user_id         INTEGER REFERENCES users (id) ON DELETE SET NULL,
    phone           TEXT DEFAULT '',
    license_no      TEXT DEFAULT '',
    certification   TEXT DEFAULT '',
    ambulance_id    INTEGER REFERENCES ambulances (id) ON DELETE SET NULL,
    status          TEXT NOT NULL DEFAULT 'on_duty'
                    CHECK (status IN ('on_duty','off_duty','on_leave')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS incidents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ref             TEXT NOT NULL UNIQUE,
    caller_name     TEXT NOT NULL,
    caller_phone    TEXT NOT NULL,
    location        TEXT NOT NULL,
    area            TEXT DEFAULT '',
    incident_type   TEXT NOT NULL
                    CHECK (incident_type IN ('Road Accident','Cardiac','Respiratory','Trauma','Fire / Burns','Obstetric','Paediatric','Stroke','Overdose','Other')),
    priority        TEXT NOT NULL DEFAULT 'medium'
                    CHECK (priority IN ('critical','high','medium','low')),
    status          TEXT NOT NULL DEFAULT 'reported'
                    CHECK (status IN ('reported','dispatched','on_scene','en_route','completed','cancelled')),
    description     TEXT DEFAULT '',
    patients        INTEGER NOT NULL DEFAULT 1 CHECK (patients >= 1),
    ambulance_id    INTEGER REFERENCES ambulances (id) ON DELETE SET NULL,
    hospital_id     INTEGER REFERENCES hospitals (id) ON DELETE SET NULL,
    reported_by     INTEGER REFERENCES users (id) ON DELETE SET NULL,
    reported_at     TEXT NOT NULL DEFAULT (datetime('now')),
    dispatched_at   TEXT,
    on_scene_at     TEXT,
    en_route_at     TEXT,
    completed_at    TEXT,
    cancelled_reason TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS incident_timeline (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id  INTEGER NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    status       TEXT NOT NULL,
    note         TEXT DEFAULT '',
    actor_id     INTEGER REFERENCES users (id) ON DELETE SET NULL,
    actor_name   TEXT DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS incident_attachments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id  INTEGER NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    filename     TEXT NOT NULL,
    stored_name  TEXT NOT NULL,
    uploaded_by  INTEGER REFERENCES users (id) ON DELETE SET NULL,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    role       TEXT DEFAULT '',
    title      TEXT NOT NULL,
    message    TEXT DEFAULT '',
    link       TEXT DEFAULT '',
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER REFERENCES users (id) ON DELETE SET NULL,
    user_email TEXT DEFAULT 'anonymous',
    action     TEXT NOT NULL,
    entity     TEXT DEFAULT '',
    entity_id  INTEGER,
    detail     TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_incidents_status   ON incidents (status);
CREATE INDEX IF NOT EXISTS idx_incidents_priority ON incidents (priority);
CREATE INDEX IF NOT EXISTS idx_incidents_amb      ON incidents (ambulance_id);
CREATE INDEX IF NOT EXISTS idx_incidents_hosp     ON incidents (hospital_id);
CREATE INDEX IF NOT EXISTS idx_timeline_incident  ON incident_timeline (incident_id);
CREATE INDEX IF NOT EXISTS idx_notif_user         ON notifications (user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_audit_created      ON audit_log (created_at);
CREATE INDEX IF NOT EXISTS idx_staff_amb          ON staff (ambulance_id);
