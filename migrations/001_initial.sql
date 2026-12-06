CREATE TABLE admin_user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE schedule_day (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL UNIQUE CHECK (date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    capacity INTEGER NOT NULL DEFAULT 8 CHECK (capacity > 0),
    status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'OPEN', 'CLOSED', 'FINISHED', 'CANCELLED')),
    registration_open_at TEXT,
    registration_close_at TEXT,
    notice TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (registration_open_at IS NULL OR registration_close_at IS NULL OR registration_open_at < registration_close_at)
);

CREATE TABLE time_slot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_day_id INTEGER NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    sequence INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'AVAILABLE' CHECK (status IN ('AVAILABLE', 'BOOKED', 'DISABLED', 'CANCELLED')),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (start_time < end_time),
    FOREIGN KEY (schedule_day_id) REFERENCES schedule_day(id) ON DELETE RESTRICT
);

CREATE TABLE booking (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id INTEGER NOT NULL UNIQUE,
    patient_name TEXT NOT NULL,
    patient_identifier TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    remarks TEXT NOT NULL DEFAULT '',
    confirmation_number TEXT NOT NULL UNIQUE,
    request_token TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'CONFIRMED' CHECK (status IN ('CONFIRMED', 'VOIDED')),
    submitted_operator TEXT NOT NULL DEFAULT 'PUBLIC',
    submitted_ip TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    voided_by TEXT,
    voided_at TEXT,
    void_reason TEXT,
    CHECK (
        (status = 'CONFIRMED' AND voided_by IS NULL AND voided_at IS NULL AND void_reason IS NULL)
        OR
        (status = 'VOIDED' AND voided_by IS NOT NULL AND voided_at IS NOT NULL AND length(void_reason) BETWEEN 2 AND 500)
    ),
    FOREIGN KEY (slot_id) REFERENCES time_slot(id) ON DELETE RESTRICT
);

CREATE TABLE operation_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operator TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    details TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE slot_template (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE slot_template_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id INTEGER NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    sequence INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    CHECK (start_time < end_time),
    UNIQUE (template_id, start_time, end_time),
    FOREIGN KEY (template_id) REFERENCES slot_template(id) ON DELETE RESTRICT
);

CREATE INDEX idx_schedule_day_status_date ON schedule_day(status, date);
CREATE INDEX idx_time_slot_day_status ON time_slot(schedule_day_id, status);
CREATE INDEX idx_time_slot_order ON time_slot(schedule_day_id, sequence, start_time);
CREATE UNIQUE INDEX uq_time_slot_active_exact ON time_slot(schedule_day_id, start_time, end_time)
WHERE status IN ('AVAILABLE', 'BOOKED');
CREATE INDEX idx_booking_patient_name ON booking(patient_name);
CREATE INDEX idx_booking_patient_identifier ON booking(patient_identifier);
CREATE INDEX idx_booking_status ON booking(status);
CREATE INDEX idx_booking_confirmed_at ON booking(confirmed_at);
CREATE INDEX idx_booking_slot_id ON booking(slot_id);
CREATE INDEX idx_operation_log_created_at ON operation_log(created_at);
CREATE INDEX idx_operation_log_filters ON operation_log(operator, action, target_type);
CREATE INDEX idx_template_item_order ON slot_template_item(template_id, sequence, start_time);
