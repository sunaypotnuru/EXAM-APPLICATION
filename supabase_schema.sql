-- =============================================================================
-- EXAMPROCTOR — SUPABASE / POSTGRESQL SCHEMA
-- =============================================================================
-- Apply once on a fresh Supabase project (SQL editor or `supabase db push`).
-- The backend talks to these tables ONLY with the service-role key, so every
-- table has Row Level Security enabled with NO public policies: the
-- publishable/anon key cannot read or write anything.
--
-- Key design rules
--   * A student (roll_number) can be enrolled in MANY exam slots:
--     candidates are unique per (slot_id, roll_number).
--   * Drafts, telemetry and submissions are keyed by (slot_id, roll_number)
--     and cascade when a slot is deleted.
--   * Telemetry is append-only evidence. Unlocking a student never deletes it;
--     candidates.strike_reset_at only resets the auto-lock counter.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- -----------------------------------------------------------------------------
-- Faculty accounts
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.faculty_users (
    email            TEXT PRIMARY KEY,
    password_hash    TEXT NOT NULL,
    full_name        TEXT NOT NULL,
    designation      TEXT NOT NULL DEFAULT 'Assistant Professor',
    department       TEXT NOT NULL DEFAULT 'Computer Science & AI',
    role             TEXT NOT NULL DEFAULT 'FACULTY' CHECK (role IN ('SUPER_ADMIN', 'EXAM_DEPT', 'FACULTY', 'INVIGILATOR')),
    can_publish_transcripts BOOLEAN NOT NULL DEFAULT FALSE,
    profile_pic_b64  TEXT NOT NULL DEFAULT '',
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    token_version    INTEGER NOT NULL DEFAULT 1,
    created_by       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at    TIMESTAMPTZ,
    password_changed_at TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- Academic registry
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.academic_subjects (
    id            TEXT PRIMARY KEY,
    subject_code  TEXT UNIQUE NOT NULL,
    subject_name  TEXT NOT NULL,
    department    TEXT NOT NULL DEFAULT 'Computer Science & AI',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.academic_students (
    id             TEXT PRIMARY KEY,
    roll_number    TEXT UNIQUE NOT NULL,
    full_name      TEXT NOT NULL,
    year           TEXT NOT NULL,
    department     TEXT NOT NULL DEFAULT 'Computer Science & AI',
    section        TEXT NOT NULL DEFAULT '',
    email          TEXT NOT NULL DEFAULT '',
    password_hash  TEXT NOT NULL,
    password_plain TEXT NOT NULL DEFAULT '',
    profile_pic_b64 TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at  TIMESTAMPTZ,
    password_changed_at TIMESTAMPTZ,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_academic_students_year ON public.academic_students(year);
CREATE INDEX IF NOT EXISTS idx_academic_students_email ON public.academic_students(email);
CREATE INDEX IF NOT EXISTS idx_academic_students_roll ON public.academic_students(roll_number);

-- -----------------------------------------------------------------------------
-- Exam slots
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.exam_slots (
    id                 TEXT PRIMARY KEY,
    exam_lab_id        TEXT UNIQUE NOT NULL,
    exam_title         TEXT NOT NULL,
    subject_id         TEXT NOT NULL DEFAULT '',
    subject_code       TEXT NOT NULL DEFAULT '',
    subject_name       TEXT NOT NULL DEFAULT '',
    faculty_in_charge  TEXT NOT NULL DEFAULT '',
    faculty_email      TEXT NOT NULL DEFAULT '',
    created_by         TEXT NOT NULL DEFAULT '',
    target_year        TEXT NOT NULL DEFAULT '',
    department         TEXT NOT NULL DEFAULT 'Computer Science & AI',
    room               TEXT NOT NULL DEFAULT '',
    instructions       TEXT NOT NULL DEFAULT '',
    entry_password     TEXT NOT NULL,
    viva_password      TEXT NOT NULL,
    viva_end_password  TEXT NOT NULL DEFAULT '',
    finish_password    TEXT NOT NULL,
    duration_mins      INTEGER NOT NULL DEFAULT 180 CHECK (duration_mins BETWEEN 5 AND 1440),
    num_sets           INTEGER NOT NULL DEFAULT 4 CHECK (num_sets BETWEEN 1 AND 8),
    allowed_languages  JSONB NOT NULL DEFAULT '[]'::jsonb,
    sql_dialect        TEXT NOT NULL DEFAULT 'mysql' CHECK (sql_dialect IN ('mysql', 'postgresql', 'sqlite')),
    require_agent      BOOLEAN NOT NULL DEFAULT TRUE,
    block_vm           BOOLEAN NOT NULL DEFAULT TRUE,
    auto_lock          BOOLEAN NOT NULL DEFAULT TRUE,
    max_violations     INTEGER NOT NULL DEFAULT 10 CHECK (max_violations BETWEEN 1 AND 1000),
    enable_camera_proctoring BOOLEAN NOT NULL DEFAULT TRUE,
    audio_proctoring   BOOLEAN NOT NULL DEFAULT FALSE,
    allow_file_create  BOOLEAN NOT NULL DEFAULT TRUE,
    allow_code_completion BOOLEAN NOT NULL DEFAULT TRUE,
    assigned_invigilators JSONB NOT NULL DEFAULT '[]'::jsonb,
    late_entry_mins    INTEGER NOT NULL DEFAULT 0 CHECK (late_entry_mins >= 0),
    scheduled_start    TIMESTAMPTZ,
    exam_type          TEXT NOT NULL DEFAULT 'LAB' CHECK (exam_type IN ('LAB', 'MCQ')),
    allow_viva_pause   BOOLEAN NOT NULL DEFAULT TRUE,
    shuffle_questions  BOOLEAN NOT NULL DEFAULT TRUE,
    shuffle_options    BOOLEAN NOT NULL DEFAULT TRUE,
    negative_marking   BOOLEAN NOT NULL DEFAULT FALSE,
    negative_factor    NUMERIC NOT NULL DEFAULT 0.25,
    status             TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'LAUNCHED', 'COMPLETED')),
    marks_published    BOOLEAN NOT NULL DEFAULT FALSE,
    marks_published_at TIMESTAMPTZ,
    marks_published_by TEXT NOT NULL DEFAULT '',
    results_published  BOOLEAN NOT NULL DEFAULT FALSE,
    results_published_at TIMESTAMPTZ,
    results_published_by TEXT NOT NULL DEFAULT '',
    results_publish_mode TEXT NOT NULL DEFAULT 'NONE',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    launched_at        TIMESTAMPTZ,
    completed_at       TIMESTAMPTZ,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_exam_slots_status ON public.exam_slots(status);
CREATE INDEX IF NOT EXISTS idx_exam_slots_lab_id ON public.exam_slots(exam_lab_id);
CREATE INDEX IF NOT EXISTS idx_exam_slots_faculty ON public.exam_slots(faculty_email);
CREATE INDEX IF NOT EXISTS idx_exam_slots_faculty_status ON public.exam_slots(faculty_email, status);

-- -----------------------------------------------------------------------------
-- Question paper sets (one row per slot x set)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.question_sets (
    id           TEXT PRIMARY KEY,                     -- '<slot_id>:<SET_X>'
    slot_id      TEXT NOT NULL REFERENCES public.exam_slots(id) ON DELETE CASCADE,
    set_code     TEXT NOT NULL,                        -- 'SET_A' ...
    title        TEXT NOT NULL DEFAULT '',
    description  TEXT NOT NULL DEFAULT '',
    files        JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [{file_path, file_content, read_only}]
    test_cases   JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [{id, name, entry_file, stdin, expected_output, hidden, marks}]
    questions    JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [{id, question, code_snippet, choices, answer, marks, negative_points}]
    total_marks  NUMERIC NOT NULL DEFAULT 0,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_question_set UNIQUE (slot_id, set_code)
);
CREATE INDEX IF NOT EXISTS idx_question_sets_slot ON public.question_sets(slot_id);

-- -----------------------------------------------------------------------------
-- Candidates (a student's enrolment in one slot)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.candidates (
    id                  TEXT PRIMARY KEY,
    slot_id             TEXT NOT NULL REFERENCES public.exam_slots(id) ON DELETE CASCADE,
    roll_number         TEXT NOT NULL,
    full_name           TEXT NOT NULL,
    password_hash       TEXT NOT NULL,
    assigned_set        TEXT NOT NULL DEFAULT 'SET_A',
    status              TEXT NOT NULL DEFAULT 'REGISTERED' CHECK (status IN ('REGISTERED', 'ACTIVE', 'SUBMITTED')),
    is_locked           BOOLEAN NOT NULL DEFAULT FALSE,
    lock_reason         TEXT NOT NULL DEFAULT '',
    is_paused           BOOLEAN NOT NULL DEFAULT FALSE,
    pause_started_at    TIMESTAMPTZ,
    paused_total_secs   INTEGER NOT NULL DEFAULT 0,
    extra_mins          INTEGER NOT NULL DEFAULT 0,
    start_time          TIMESTAMPTZ,
    end_time            TIMESTAMPTZ,
    active_session_id   TEXT NOT NULL DEFAULT '',
    login_count         INTEGER NOT NULL DEFAULT 0,
    last_ip             TEXT NOT NULL DEFAULT '',
    mac_address         TEXT NOT NULL DEFAULT '',
    last_user_agent     TEXT NOT NULL DEFAULT '',
    client_fingerprint  TEXT NOT NULL DEFAULT '',
    last_seen_at        TIMESTAMPTZ,
    agent_last_seen_at  TIMESTAMPTZ,
    agent_info          JSONB NOT NULL DEFAULT '{}'::jsonb,
    violation_points    INTEGER NOT NULL DEFAULT 0,
    strike_reset_at     TIMESTAMPTZ,
    mcq_responses       JSONB NOT NULL DEFAULT '{}'::jsonb,
    keystrokes          INTEGER NOT NULL DEFAULT 0,
    first_snapshot_b64  TEXT NOT NULL DEFAULT '',
    latest_snapshot_b64 TEXT NOT NULL DEFAULT '',
    first_snapshot_at   TIMESTAMPTZ,
    latest_snapshot_at  TIMESTAMPTZ,
    transcript_published BOOLEAN NOT NULL DEFAULT FALSE,
    transcript_published_at TIMESTAMPTZ,
    transcript_published_by TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_candidate_slot_roll UNIQUE (slot_id, roll_number)
);
CREATE INDEX IF NOT EXISTS idx_candidates_slot ON public.candidates(slot_id);
CREATE INDEX IF NOT EXISTS idx_candidates_roll ON public.candidates(roll_number);
CREATE INDEX IF NOT EXISTS idx_candidates_status ON public.candidates(status);
CREATE INDEX IF NOT EXISTS idx_candidates_slot_roll ON public.candidates(slot_id, roll_number);
CREATE INDEX IF NOT EXISTS idx_candidates_slot_status ON public.candidates(slot_id, status);

-- -----------------------------------------------------------------------------
-- Live workspace drafts (autosaved)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.code_drafts (
    id            TEXT PRIMARY KEY,
    slot_id       TEXT NOT NULL,
    roll_number   TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    file_content  TEXT NOT NULL DEFAULT '',
    is_directory  BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_draft UNIQUE (slot_id, roll_number, file_path),
    CONSTRAINT fk_draft_candidate FOREIGN KEY (slot_id, roll_number)
        REFERENCES public.candidates(slot_id, roll_number) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_code_drafts_owner ON public.code_drafts(slot_id, roll_number);
CREATE INDEX IF NOT EXISTS idx_code_drafts_slot_roll_file ON public.code_drafts(slot_id, roll_number, file_path);

-- Periodic snapshots of every file (code timeline / replay for faculty)
-- Retention Policy Note: Snapshots older than 30 days can be pruned after semester evaluation:
-- DELETE FROM public.code_snapshots WHERE created_at < NOW() - INTERVAL '30 days';
CREATE TABLE IF NOT EXISTS public.code_snapshots (
    id            TEXT PRIMARY KEY,
    slot_id       TEXT NOT NULL,
    roll_number   TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    file_content  TEXT NOT NULL DEFAULT '',
    size_chars    INTEGER NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_snapshot_candidate FOREIGN KEY (slot_id, roll_number)
        REFERENCES public.candidates(slot_id, roll_number) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_code_snapshots_owner ON public.code_snapshots(slot_id, roll_number, created_at);

-- -----------------------------------------------------------------------------
-- Security telemetry (append-only evidence)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.security_telemetry (
    id           TEXT PRIMARY KEY,
    slot_id      TEXT NOT NULL,
    roll_number  TEXT NOT NULL,
    event_type   TEXT NOT NULL,
    severity     TEXT NOT NULL DEFAULT 'MEDIUM' CHECK (severity IN ('INFO', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    points       INTEGER NOT NULL DEFAULT 0,
    source       TEXT NOT NULL DEFAULT 'BROWSER',
    details      JSONB NOT NULL DEFAULT '{}'::jsonb,
    client_ip    TEXT NOT NULL DEFAULT '',
    timestamp    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_telemetry_candidate FOREIGN KEY (slot_id, roll_number)
        REFERENCES public.candidates(slot_id, roll_number) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_telemetry_slot_time ON public.security_telemetry(slot_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_owner ON public.security_telemetry(slot_id, roll_number);
CREATE INDEX IF NOT EXISTS idx_telemetry_time ON public.security_telemetry(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_owner_time ON public.security_telemetry(slot_id, roll_number, timestamp DESC);

-- -----------------------------------------------------------------------------
-- Sealed final submissions (dual-layer HMAC evidence containers)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.final_submissions (
    id              TEXT PRIMARY KEY,
    slot_id         TEXT NOT NULL,
    roll_number     TEXT NOT NULL,
    exam_lab_id     TEXT NOT NULL DEFAULT '',
    student_name    TEXT NOT NULL,
    assigned_set    TEXT NOT NULL DEFAULT 'SET_A',
    total_files     INTEGER NOT NULL DEFAULT 0,
    layer1_preview  TEXT NOT NULL DEFAULT '',
    layer2_zip_b64  TEXT NOT NULL DEFAULT '',
    metadata_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
    hmac_signature  TEXT NOT NULL,
    raw_container   TEXT NOT NULL,
    submit_mode     TEXT NOT NULL DEFAULT 'MANUAL' CHECK (submit_mode IN ('MANUAL', 'TIMEOUT', 'FORCED', 'SLOT_COMPLETED')),
    submitted_by    TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'VERIFIED',
    evaluation      JSONB NOT NULL DEFAULT '{}'::jsonb,
    score           NUMERIC,
    max_score       NUMERIC,
    faculty_marks   NUMERIC,
    faculty_remarks TEXT NOT NULL DEFAULT '',
    graded_at       TIMESTAMPTZ,
    graded_by       TEXT NOT NULL DEFAULT '',
    submitted_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_submission UNIQUE (slot_id, roll_number),
    CONSTRAINT fk_submission_candidate FOREIGN KEY (slot_id, roll_number)
        REFERENCES public.candidates(slot_id, roll_number) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_submissions_slot ON public.final_submissions(slot_id);
CREATE INDEX IF NOT EXISTS idx_submissions_slot_roll ON public.final_submissions(slot_id, roll_number);
CREATE INDEX IF NOT EXISTS idx_submissions_submitted_at ON public.final_submissions(submitted_at);

-- -----------------------------------------------------------------------------
-- Faculty → student broadcast messages
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.broadcast_messages (
    id           TEXT PRIMARY KEY,
    slot_id      TEXT NOT NULL REFERENCES public.exam_slots(id) ON DELETE CASCADE,
    roll_number  TEXT NOT NULL DEFAULT '',   -- '' = everyone in the slot
    message      TEXT NOT NULL,
    sender       TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_broadcast_slot ON public.broadcast_messages(slot_id, created_at);

-- -----------------------------------------------------------------------------
-- Audit log (faculty actions, logins, failed logins)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.audit_log (
    id          TEXT PRIMARY KEY,
    actor       TEXT NOT NULL DEFAULT '',
    actor_role  TEXT NOT NULL DEFAULT '',
    action      TEXT NOT NULL,
    slot_id     TEXT NOT NULL DEFAULT '',
    target      TEXT NOT NULL DEFAULT '',
    details     JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip          TEXT NOT NULL DEFAULT '',
    mac_address TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_time ON public.audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_slot ON public.audit_log(slot_id);

-- -----------------------------------------------------------------------------
-- System settings & Institution Branding
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.system_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- Idempotent column migrations & upgrades for existing databases
-- (Must execute before views so all columns exist when views are compiled)
-- -----------------------------------------------------------------------------
-- 1. Faculty Accounts
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS designation TEXT NOT NULL DEFAULT 'Assistant Professor';
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS department TEXT NOT NULL DEFAULT 'Computer Science & AI';
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS profile_pic_b64 TEXT NOT NULL DEFAULT '';
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS created_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS can_publish_transcripts BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.faculty_users ADD COLUMN IF NOT EXISTS profile_pic_b64 TEXT NOT NULL DEFAULT '';
UPDATE public.faculty_users SET role = 'EXAM_DEPT', can_publish_transcripts = TRUE WHERE UPPER(role) = 'DEAN';
ALTER TABLE public.faculty_users DROP CONSTRAINT IF EXISTS faculty_users_role_check;
ALTER TABLE public.faculty_users ADD CONSTRAINT faculty_users_role_check CHECK (role IN ('SUPER_ADMIN', 'EXAM_DEPT', 'FACULTY', 'INVIGILATOR'));

-- 2. Academic Registry
ALTER TABLE public.academic_subjects ADD COLUMN IF NOT EXISTS department TEXT NOT NULL DEFAULT 'Computer Science & AI';
ALTER TABLE public.academic_subjects ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE public.academic_students ADD COLUMN IF NOT EXISTS section TEXT NOT NULL DEFAULT '';
ALTER TABLE public.academic_students ADD COLUMN IF NOT EXISTS email TEXT NOT NULL DEFAULT '';
ALTER TABLE public.academic_students ADD COLUMN IF NOT EXISTS password_plain TEXT NOT NULL DEFAULT '';
ALTER TABLE public.academic_students ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ;
ALTER TABLE public.academic_students ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;
ALTER TABLE public.academic_students ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE public.academic_students DROP CONSTRAINT IF EXISTS academic_students_year_check;

-- 3. Exam Slots
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS department TEXT NOT NULL DEFAULT '';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS created_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS faculty_email TEXT NOT NULL DEFAULT '';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS sql_dialect TEXT NOT NULL DEFAULT 'mysql';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS scheduled_start TIMESTAMPTZ;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS require_agent BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS block_vm BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS exam_type TEXT NOT NULL DEFAULT 'LAB';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS allow_viva_pause BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS viva_end_password TEXT NOT NULL DEFAULT '';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS allow_file_create BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS allow_code_completion BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS assigned_invigilators JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS late_entry_mins INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS shuffle_questions BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS shuffle_options BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS negative_marking BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS negative_factor NUMERIC NOT NULL DEFAULT 0.25;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS auto_lock BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS max_violations INTEGER NOT NULL DEFAULT 10 CHECK (max_violations BETWEEN 1 AND 1000);
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS enable_camera_proctoring BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS audio_proctoring BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS marks_published BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS marks_published_at TIMESTAMPTZ;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS marks_published_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS results_published BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS results_published_at TIMESTAMPTZ;
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS results_published_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS results_publish_mode TEXT NOT NULL DEFAULT 'NONE';
ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE public.exam_slots DROP CONSTRAINT IF EXISTS exam_slots_exam_type_check;
ALTER TABLE public.exam_slots ADD CONSTRAINT exam_slots_exam_type_check CHECK (exam_type IN ('LAB', 'MCQ'));
ALTER TABLE public.exam_slots DROP CONSTRAINT IF EXISTS exam_slots_late_entry_mins_check;
ALTER TABLE public.exam_slots ADD CONSTRAINT exam_slots_late_entry_mins_check CHECK (late_entry_mins >= 0);

-- 4. Question Sets
ALTER TABLE public.question_sets ADD COLUMN IF NOT EXISTS questions JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.question_sets ADD COLUMN IF NOT EXISTS total_marks NUMERIC NOT NULL DEFAULT 0;
ALTER TABLE public.question_sets ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- 5. Candidates
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS mcq_responses JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS is_paused BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS pause_started_at TIMESTAMPTZ;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS paused_total_secs INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS extra_mins INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS active_session_id TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS login_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS last_ip TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS last_user_agent TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS client_fingerprint TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS agent_last_seen_at TIMESTAMPTZ;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS agent_info JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS keystrokes INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS strike_reset_at TIMESTAMPTZ;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS first_snapshot_b64 TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS latest_snapshot_b64 TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS first_snapshot_at TIMESTAMPTZ;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS latest_snapshot_at TIMESTAMPTZ;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS transcript_published BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS transcript_published_at TIMESTAMPTZ;
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS transcript_published_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS mac_address TEXT NOT NULL DEFAULT '';
ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- 5b. Code Drafts
ALTER TABLE public.code_drafts ADD COLUMN IF NOT EXISTS is_directory BOOLEAN NOT NULL DEFAULT FALSE;

-- 6. Final Submissions
ALTER TABLE public.final_submissions ADD COLUMN IF NOT EXISTS faculty_marks NUMERIC;
ALTER TABLE public.final_submissions ADD COLUMN IF NOT EXISTS faculty_remarks TEXT NOT NULL DEFAULT '';
ALTER TABLE public.final_submissions ADD COLUMN IF NOT EXISTS graded_at TIMESTAMPTZ;
ALTER TABLE public.final_submissions ADD COLUMN IF NOT EXISTS graded_by TEXT NOT NULL DEFAULT '';
ALTER TABLE public.final_submissions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE public.final_submissions DROP CONSTRAINT IF EXISTS final_submissions_submit_mode_check;
ALTER TABLE public.final_submissions ADD CONSTRAINT final_submissions_submit_mode_check CHECK (submit_mode IN ('MANUAL', 'TIMEOUT', 'FORCED', 'SLOT_COMPLETED'));

-- 7. Audit Log
ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS actor_role TEXT NOT NULL DEFAULT '';
ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS slot_id TEXT NOT NULL DEFAULT '';
ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS target TEXT NOT NULL DEFAULT '';
ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS details JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS ip TEXT NOT NULL DEFAULT '';
ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS mac_address TEXT NOT NULL DEFAULT '';

-- -----------------------------------------------------------------------------
-- Aggregation views (security_invoker so RLS of the caller applies)
-- -----------------------------------------------------------------------------
DROP VIEW IF EXISTS public.v_candidate_summary;
DROP VIEW IF EXISTS public.v_slot_overview;

CREATE OR REPLACE VIEW public.v_slot_overview WITH (security_invoker = true) AS
SELECT s.*,
       COALESCE(c.total, 0)      AS total_candidates,
       COALESCE(c.active, 0)     AS active_candidates,
       COALESCE(c.submitted, 0)  AS submitted_candidates,
       COALESCE(c.locked, 0)     AS locked_candidates,
       COALESCE(t.violations, 0) AS total_violations
FROM public.exam_slots s
LEFT JOIN (
    SELECT slot_id,
           COUNT(*) AS total,
           COUNT(*) FILTER (WHERE status = 'ACTIVE') AS active,
           COUNT(*) FILTER (WHERE status = 'SUBMITTED') AS submitted,
           COUNT(*) FILTER (WHERE is_locked) AS locked
    FROM public.candidates GROUP BY slot_id
) c ON c.slot_id = s.id
LEFT JOIN (
    SELECT slot_id, COUNT(*) AS violations
    FROM public.security_telemetry WHERE severity != 'INFO' OR points > 0 GROUP BY slot_id
) t ON t.slot_id = s.id;

DROP VIEW IF EXISTS public.v_candidate_summary;
ALTER TABLE public.candidates DROP COLUMN IF EXISTS password_plain;

CREATE OR REPLACE VIEW public.v_candidate_summary WITH (security_invoker = true) AS
SELECT c.id, c.slot_id, c.roll_number, c.full_name, c.assigned_set, c.status,
       c.is_locked, c.lock_reason, c.is_paused, c.pause_started_at, c.paused_total_secs,
       c.extra_mins, c.start_time, c.end_time, c.login_count, c.last_ip, c.mac_address, c.last_user_agent,
       c.last_seen_at, c.agent_last_seen_at, c.agent_info, c.violation_points,
       c.strike_reset_at, c.mcq_responses, c.keystrokes,
       (c.first_snapshot_b64 <> '')  AS has_first_snapshot,
       (c.latest_snapshot_b64 <> '') AS has_latest_snapshot,
       c.first_snapshot_at, c.latest_snapshot_at,
       c.transcript_published, c.transcript_published_at, c.transcript_published_by,
       c.created_at, c.updated_at,
       COALESCE(d.files, 0)        AS total_draft_files,
       COALESCE(d.chars, 0)        AS total_draft_chars,
       COALESCE(t.violations, 0)   AS total_violations,
       COALESCE(t.critical, 0)     AS critical_violations,
       t.last_event_at,
       (fs.id IS NOT NULL)         AS has_submitted,
       fs.submitted_at             AS submission_time,
       fs.status                   AS submission_status,
       fs.submit_mode              AS submit_mode,
       fs.score                    AS score,
       fs.max_score                AS max_score,
       fs.faculty_marks            AS faculty_marks,
       fs.faculty_remarks          AS faculty_remarks,
       fs.graded_at                AS graded_at,
       fs.graded_by                AS graded_by
FROM public.candidates c
LEFT JOIN (
    SELECT slot_id, roll_number, COUNT(*) AS files, SUM(LENGTH(file_content)) AS chars
    FROM public.code_drafts WHERE NOT is_directory GROUP BY slot_id, roll_number
) d ON d.slot_id = c.slot_id AND d.roll_number = c.roll_number
LEFT JOIN (
    SELECT slot_id, roll_number,
           COUNT(*) FILTER (WHERE severity != 'INFO' OR points > 0) AS violations,
           COUNT(*) FILTER (WHERE severity = 'CRITICAL') AS critical,
           MAX(timestamp) AS last_event_at
    FROM public.security_telemetry GROUP BY slot_id, roll_number
) t ON t.slot_id = c.slot_id AND t.roll_number = c.roll_number
LEFT JOIN public.final_submissions fs ON fs.slot_id = c.slot_id AND fs.roll_number = c.roll_number;

-- -----------------------------------------------------------------------------
-- Row Level Security: lock everything down (service role bypasses RLS)
-- -----------------------------------------------------------------------------
ALTER TABLE public.faculty_users       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.academic_subjects   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.academic_students   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_slots          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_sets       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.candidates          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.code_drafts         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.code_snapshots      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.security_telemetry  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.final_submissions   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.broadcast_messages  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_log           ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.system_settings     ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO service_role;

ALTER TABLE IF EXISTS public.academic_students
    ADD COLUMN IF NOT EXISTS profile_pic_b64 TEXT NOT NULL DEFAULT '';

-- Signal PostgREST to reload its schema cache
NOTIFY pgrst, 'reload schema';
