-- 法律论证标注与教学支持系统 —— 完整 PostgreSQL 16 数据库架构（53 张业务表）
-- 严格对齐《设计文档》v1.1 第 7 章表结构与约束。

CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ============================================================
-- 1. 人员、会话与组织（6 张）
-- ============================================================
CREATE TABLE app_user (
    user_id          BIGSERIAL PRIMARY KEY,
    user_no          VARCHAR(32) NOT NULL UNIQUE,
    name             VARCHAR(60) NOT NULL,
    email            VARCHAR(120) NOT NULL UNIQUE,
    pwd_hash         TEXT NOT NULL,
    status           VARCHAR(16) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'DISABLED')),
    must_change_pwd  BOOLEAN NOT NULL DEFAULT false,
    failed_login_cnt INT NOT NULL DEFAULT 0,
    locked_until     TIMESTAMPTZ NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_role (
    user_id   BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    role_code VARCHAR(16) NOT NULL CHECK (role_code IN ('ADMIN', 'TEACHER', 'ANNOTATOR', 'STUDENT', 'JUDGE')),
    PRIMARY KEY (user_id, role_code)
);

CREATE TABLE user_session (
    session_id     CHAR(64) PRIMARY KEY,
    user_id        BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    active_role    VARCHAR(16) NOT NULL CHECK (active_role IN ('ADMIN', 'TEACHER', 'ANNOTATOR', 'STUDENT', 'JUDGE')),
    csrf_token     VARCHAR(64) NOT NULL,
    last_active_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at     TIMESTAMPTZ NOT NULL
);

CREATE TABLE password_reset_token (
    token_hash CHAR(64) PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ NULL
);

CREATE TABLE class_room (
    class_id    BIGSERIAL PRIMARY KEY,
    name        VARCHAR(80) NOT NULL,
    term        VARCHAR(32) NOT NULL,
    teacher_id  BIGINT NOT NULL REFERENCES app_user(user_id),
    invite_code VARCHAR(16) NOT NULL UNIQUE,
    status      VARCHAR(16) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'ENDED')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE class_member (
    class_id  BIGINT NOT NULL REFERENCES class_room(class_id) ON DELETE CASCADE,
    user_id   BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (class_id, user_id)
);

-- 文件元数据（前置创建以供 guide_version / case_doc / export_record 外键引用）
CREATE TABLE file_store (
    file_id    BIGSERIAL PRIMARY KEY,
    owner_type VARCHAR(24) NOT NULL,
    owner_id   BIGINT NULL,
    orig_name  VARCHAR(255) NOT NULL,
    rel_path   TEXT NOT NULL,
    mime_type  VARCHAR(120) NOT NULL DEFAULT 'application/octet-stream',
    size_bytes BIGINT NOT NULL,
    sha256     CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ============================================================
-- 2. 指南、文书与任务（7 张）
-- ============================================================
CREATE TABLE guide_version (
    version_id  BIGSERIAL PRIMARY KEY,
    version_no  VARCHAR(24) NOT NULL UNIQUE,
    status      VARCHAR(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'PUBLISHED', 'CURRENT', 'DISABLED')),
    issued_at   TIMESTAMPTZ NULL,
    change_note TEXT NOT NULL DEFAULT '',
    file_id     BIGINT NULL REFERENCES file_store(file_id) ON DELETE SET NULL,
    created_by  BIGINT NULL REFERENCES app_user(user_id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_guide_version_current ON guide_version ((1)) WHERE status = 'CURRENT';

CREATE TABLE label (
    label_id       BIGSERIAL PRIMARY KEY,
    version_id     BIGINT NOT NULL REFERENCES guide_version(version_id) ON DELETE CASCADE,
    category       VARCHAR(16) NOT NULL CHECK (category IN ('PROP', 'NON_ARG')),
    code           VARCHAR(24) NOT NULL,
    name           VARCHAR(80) NOT NULL,
    level          SMALLINT NOT NULL DEFAULT 1 CHECK (level >= 1),
    parent_id      BIGINT NULL REFERENCES label(label_id) ON DELETE CASCADE,
    definition     TEXT NOT NULL DEFAULT '',
    markers        TEXT NOT NULL DEFAULT '',
    pos_examples   TEXT NOT NULL DEFAULT '',
    neg_examples   TEXT NOT NULL DEFAULT '',
    confused_codes VARCHAR(120) NOT NULL DEFAULT '',
    hint           TEXT NOT NULL DEFAULT '',
    order_no       INT NOT NULL DEFAULT 0,
    UNIQUE (version_id, code)
);
CREATE INDEX idx_label_version ON label (version_id, category, order_no);
CREATE INDEX idx_label_trgm_name ON label USING gin (name gin_trgm_ops);
CREATE INDEX idx_label_trgm_def ON label USING gin (definition gin_trgm_ops);

CREATE TABLE guide_relation_type (
    rt_id               BIGSERIAL PRIMARY KEY,
    version_id          BIGINT NOT NULL REFERENCES guide_version(version_id) ON DELETE CASCADE,
    code                VARCHAR(16) NOT NULL,
    name                VARCHAR(60) NOT NULL,
    min_premises        SMALLINT NOT NULL DEFAULT 1 CHECK (min_premises >= 1),
    max_premises        SMALLINT NULL,
    require_mixed_level BOOLEAN NOT NULL DEFAULT false,
    can_target_rel      BOOLEAN NOT NULL DEFAULT false,
    is_directed         BOOLEAN NOT NULL DEFAULT true,
    glyph_type          VARCHAR(16) NOT NULL DEFAULT 'SOLID' CHECK (glyph_type IN ('SOLID', 'HOLLOW', 'PLUS', 'RECT')),
    definition          TEXT NOT NULL DEFAULT '',
    markers             TEXT NOT NULL DEFAULT '',
    pos_examples        TEXT NOT NULL DEFAULT '',
    neg_examples        TEXT NOT NULL DEFAULT '',
    order_no            INT NOT NULL DEFAULT 0,
    UNIQUE (version_id, code)
);

CREATE TABLE case_doc (
    case_id         BIGSERIAL PRIMARY KEY,
    case_no         VARCHAR(80) NOT NULL UNIQUE,
    title           VARCHAR(160) NOT NULL,
    case_type       VARCHAR(60) NOT NULL DEFAULT '未分类',
    court           VARCHAR(120) NOT NULL DEFAULT '',
    judged_at       DATE NULL,
    full_text       TEXT NOT NULL,
    reasoning_text  TEXT NOT NULL,
    reasoning_start INT NOT NULL DEFAULT 0 CHECK (reasoning_start >= 0),
    reasoning_end   INT NOT NULL DEFAULT 0 CHECK (reasoning_end >= reasoning_start),
    char_count      INT NOT NULL DEFAULT 0,
    file_id         BIGINT NULL REFERENCES file_store(file_id) ON DELETE SET NULL,
    batch_no        VARCHAR(40) NOT NULL DEFAULT '',
    status          VARCHAR(16) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'UNASSIGNED', 'ASSIGNED')),
    created_by      BIGINT NULL REFERENCES app_user(user_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_case_doc_status_type ON case_doc (status, case_type);

CREATE TABLE task (
    task_id          BIGSERIAL PRIMARY KEY,
    name             VARCHAR(100) NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    guide_version_id BIGINT NOT NULL REFERENCES guide_version(version_id),
    due_at           TIMESTAMPTZ NULL,
    status           VARCHAR(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'ACTIVE', 'COMPLETED')),
    created_by       BIGINT NULL REFERENCES app_user(user_id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE task_case (
    tc_id    BIGSERIAL PRIMARY KEY,
    task_id  BIGINT NOT NULL REFERENCES task(task_id) ON DELETE CASCADE,
    case_id  BIGINT NOT NULL REFERENCES case_doc(case_id),
    judge_id BIGINT NULL REFERENCES app_user(user_id),
    stage    VARCHAR(24) NOT NULL DEFAULT 'PROP_ANNOTATING'
             CHECK (stage IN ('PROP_ANNOTATING', 'WAIT_PROP_JUDGE', 'REL_ANNOTATING', 'WAIT_REL_JUDGE', 'COMPLETED')),
    deadline TIMESTAMPTZ NULL,
    version  INT NOT NULL DEFAULT 1,
    UNIQUE (task_id, case_id)
);
CREATE UNIQUE INDEX uq_task_case_active ON task_case (case_id) WHERE stage <> 'COMPLETED';
CREATE INDEX idx_task_case_task_stage ON task_case (task_id, stage);
CREATE INDEX idx_task_case_judge_stage ON task_case (judge_id, stage);

CREATE TABLE task_assignee (
    tc_id       BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    user_id     BIGINT NOT NULL REFERENCES app_user(user_id),
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tc_id, user_id)
);
CREATE INDEX idx_task_assignee_user ON task_assignee (user_id);

-- ============================================================
-- 3. 正式标注与裁定（13 张）
-- ============================================================
CREATE TABLE annotation_prop (
    ap_id        BIGSERIAL PRIMARY KEY,
    tc_id        BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    annotator_id BIGINT NOT NULL REFERENCES app_user(user_id),
    status       VARCHAR(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'SUBMITTED')),
    version      INT NOT NULL DEFAULT 1,
    submitted_at TIMESTAMPTZ NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tc_id, annotator_id)
);
CREATE INDEX idx_ann_prop_tc_status ON annotation_prop (tc_id, status);

CREATE TABLE annotation_prop_item (
    item_id    BIGSERIAL PRIMARY KEY,
    ap_id      BIGINT NOT NULL REFERENCES annotation_prop(ap_id) ON DELETE CASCADE,
    item_kind  VARCHAR(8) NOT NULL CHECK (item_kind IN ('PROP', 'NON_ARG')),
    seq_no     INT NULL,
    char_start INT NOT NULL CHECK (char_start >= 0),
    char_end   INT NOT NULL,
    quote      TEXT NOT NULL,
    label_id   BIGINT NULL REFERENCES label(label_id),
    state      VARCHAR(8) NOT NULL DEFAULT 'LABELED' CHECK (state IN ('LABELED', 'PENDING')),
    CONSTRAINT ck_api_range CHECK (char_start < char_end),
    CONSTRAINT ck_api_nonarg CHECK (item_kind <> 'NON_ARG' OR (seq_no IS NULL AND state = 'LABELED')),
    CONSTRAINT ck_api_label CHECK (state <> 'LABELED' OR label_id IS NOT NULL),
    CONSTRAINT ex_api_no_overlap EXCLUDE USING gist (ap_id WITH =, int4range(char_start, char_end, '[)') WITH &&)
);
CREATE UNIQUE INDEX uq_api_seq ON annotation_prop_item (ap_id, seq_no) WHERE item_kind = 'PROP' AND seq_no IS NOT NULL;
CREATE INDEX idx_api_ap ON annotation_prop_item (ap_id, char_start);

CREATE TABLE final_prop (
    item_id         BIGSERIAL PRIMARY KEY,
    tc_id           BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    item_kind       VARCHAR(8) NOT NULL CHECK (item_kind IN ('PROP', 'NON_ARG')),
    seq_no          INT NULL,
    char_start      INT NOT NULL CHECK (char_start >= 0),
    char_end        INT NOT NULL,
    quote           TEXT NOT NULL,
    label_id        BIGINT NOT NULL REFERENCES label(label_id),
    source_type     VARCHAR(24) NOT NULL DEFAULT 'ADOPTED' CHECK (source_type IN ('UNANIMOUS', 'ADOPTED', 'JUDGE_REDO', 'EXPERT')),
    source_user_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    reason          TEXT NOT NULL DEFAULT '',
    decided_by      BIGINT NULL REFERENCES app_user(user_id),
    decided_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_fp_range CHECK (char_start < char_end),
    CONSTRAINT ck_fp_nonarg CHECK (item_kind <> 'NON_ARG' OR seq_no IS NULL),
    CONSTRAINT ex_fp_no_overlap EXCLUDE USING gist (tc_id WITH =, int4range(char_start, char_end, '[)') WITH &&)
);
CREATE UNIQUE INDEX uq_fp_seq ON final_prop (tc_id, seq_no) WHERE item_kind = 'PROP' AND seq_no IS NOT NULL;
CREATE INDEX idx_fp_tc ON final_prop (tc_id, char_start);

CREATE TABLE annotation_rel (
    ar_id        BIGSERIAL PRIMARY KEY,
    tc_id        BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    annotator_id BIGINT NOT NULL REFERENCES app_user(user_id),
    status       VARCHAR(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'SUBMITTED')),
    version      INT NOT NULL DEFAULT 1,
    submitted_at TIMESTAMPTZ NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tc_id, annotator_id)
);
CREATE INDEX idx_ann_rel_tc_status ON annotation_rel (tc_id, status);

CREATE TABLE annotation_rel_item (
    rel_id         BIGSERIAL PRIMARY KEY,
    ar_id          BIGINT NOT NULL REFERENCES annotation_rel(ar_id) ON DELETE CASCADE,
    rel_code       VARCHAR(16) NOT NULL,
    target_type    VARCHAR(8) NOT NULL CHECK (target_type IN ('PROP', 'REL', 'NONE')),
    target_prop_id BIGINT NULL REFERENCES final_prop(item_id),
    target_rel_id  BIGINT NULL REFERENCES annotation_rel_item(rel_id) ON DELETE CASCADE,
    CONSTRAINT ck_ari_target CHECK (
        (target_type = 'PROP' AND target_prop_id IS NOT NULL AND target_rel_id IS NULL) OR
        (target_type = 'REL'  AND target_prop_id IS NULL AND target_rel_id IS NOT NULL AND target_rel_id <> rel_id) OR
        (target_type = 'NONE' AND target_prop_id IS NULL AND target_rel_id IS NULL)
    )
);
CREATE INDEX idx_ari_ar ON annotation_rel_item (ar_id);

CREATE TABLE annotation_rel_arg (
    rel_id        BIGINT NOT NULL REFERENCES annotation_rel_item(rel_id) ON DELETE CASCADE,
    final_prop_id BIGINT NOT NULL REFERENCES final_prop(item_id),
    PRIMARY KEY (rel_id, final_prop_id)
);

CREATE TABLE client_op_log (
    scope_type   VARCHAR(24) NOT NULL,
    owner_id     BIGINT NOT NULL,
    client_op_id VARCHAR(64) NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (scope_type, owner_id, client_op_id)
);

CREATE TABLE adjudication (
    adj_id      BIGSERIAL PRIMARY KEY,
    tc_id       BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    stage       VARCHAR(8) NOT NULL CHECK (stage IN ('PROP', 'REL')),
    judge_id    BIGINT NULL REFERENCES app_user(user_id),
    status      VARCHAR(16) NOT NULL DEFAULT 'IN_PROGRESS' CHECK (status IN ('IN_PROGRESS', 'DONE')),
    version     INT NOT NULL DEFAULT 1,
    finished_at TIMESTAMPTZ NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tc_id, stage)
);

CREATE TABLE adjudication_decision (
    dec_id           BIGSERIAL PRIMARY KEY,
    adj_id           BIGINT NOT NULL REFERENCES adjudication(adj_id) ON DELETE CASCADE,
    group_key        VARCHAR(160) NOT NULL,
    decision         VARCHAR(16) NOT NULL CHECK (decision IN ('ADOPT', 'REDO', 'REJECT', 'EXPERT')),
    adopted_user_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    payload          JSONB NOT NULL DEFAULT '{}'::jsonb,
    reason           TEXT NOT NULL DEFAULT '',
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (adj_id, group_key)
);

CREATE TABLE final_rel (
    rel_id          BIGSERIAL PRIMARY KEY,
    tc_id           BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    rel_code        VARCHAR(16) NOT NULL,
    target_type     VARCHAR(8) NOT NULL CHECK (target_type IN ('PROP', 'REL', 'NONE')),
    target_prop_id  BIGINT NULL REFERENCES final_prop(item_id),
    target_rel_id   BIGINT NULL REFERENCES final_rel(rel_id) ON DELETE CASCADE,
    source_type     VARCHAR(24) NOT NULL DEFAULT 'ADOPTED' CHECK (source_type IN ('UNANIMOUS', 'ADOPTED', 'JUDGE_REDO', 'EXPERT')),
    source_user_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    reason          TEXT NOT NULL DEFAULT '',
    decided_by      BIGINT NULL REFERENCES app_user(user_id),
    decided_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_fr_target CHECK (
        (target_type = 'PROP' AND target_prop_id IS NOT NULL AND target_rel_id IS NULL) OR
        (target_type = 'REL'  AND target_prop_id IS NULL AND target_rel_id IS NOT NULL AND target_rel_id <> rel_id) OR
        (target_type = 'NONE' AND target_prop_id IS NULL AND target_rel_id IS NULL)
    )
);
CREATE INDEX idx_fr_tc ON final_rel (tc_id);

CREATE TABLE final_rel_arg (
    rel_id        BIGINT NOT NULL REFERENCES final_rel(rel_id) ON DELETE CASCADE,
    final_prop_id BIGINT NOT NULL REFERENCES final_prop(item_id),
    PRIMARY KEY (rel_id, final_prop_id)
);

CREATE TABLE expert_case (
    ec_id       BIGSERIAL PRIMARY KEY,
    tc_id       BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    stage       VARCHAR(8) NOT NULL CHECK (stage IN ('PROP', 'REL')),
    group_key   VARCHAR(160) NOT NULL,
    snapshot    JSONB NOT NULL DEFAULT '{}'::jsonb,
    description TEXT NOT NULL,
    status      VARCHAR(16) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'RESOLVED', 'WITHDRAWN')),
    conclusion  JSONB NULL,
    reason      TEXT NOT NULL DEFAULT '',
    experts     VARCHAR(200) NOT NULL DEFAULT '',
    created_by  BIGINT NULL REFERENCES app_user(user_id),
    resolved_at TIMESTAMPTZ NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_expert_tc_stage ON expert_case (tc_id, stage, status);

CREATE TABLE graph_layout (
    layout_id  BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    scope_type VARCHAR(16) NOT NULL CHECK (scope_type IN ('REL', 'ADJ', 'FINAL', 'STD', 'ATTEMPT')),
    ref_id     BIGINT NOT NULL,
    positions  JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, scope_type, ref_id)
);

-- ============================================================
-- 4. 教学支持与学情（18 张）
-- ============================================================
CREATE TABLE label_read_progress (
    user_id    BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    version_id BIGINT NOT NULL REFERENCES guide_version(version_id) ON DELETE CASCADE,
    label_id   BIGINT NOT NULL REFERENCES label(label_id) ON DELETE CASCADE,
    read_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, version_id, label_id)
);

CREATE TABLE knowledge_point (
    kp_id              BIGSERIAL PRIMARY KEY,
    kp_code            VARCHAR(32) NOT NULL UNIQUE,
    name               VARCHAR(100) NOT NULL,
    description        TEXT NOT NULL DEFAULT '',
    module             VARCHAR(16) NOT NULL CHECK (module IN ('PROP', 'REL', 'CUSTOM')),
    parent_id          BIGINT NULL REFERENCES knowledge_point(kp_id) ON DELETE SET NULL,
    default_label_code VARCHAR(24) NULL UNIQUE,
    default_rel_code   VARCHAR(16) NULL UNIQUE,
    status             VARCHAR(16) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'DISABLED')),
    order_no           INT NOT NULL DEFAULT 0
);

CREATE TABLE kp_error_rule (
    error_key   VARCHAR(120) PRIMARY KEY,
    kp_id       BIGINT NOT NULL REFERENCES knowledge_point(kp_id) ON DELETE CASCADE,
    description VARCHAR(200) NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE std_annotation (
    std_id       BIGSERIAL PRIMARY KEY,
    case_id      BIGINT NOT NULL REFERENCES case_doc(case_id),
    version_id   BIGINT NOT NULL REFERENCES guide_version(version_id),
    author_id    BIGINT NULL REFERENCES app_user(user_id),
    status       VARCHAR(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'PUBLISHED', 'OFF')),
    difficulty   VARCHAR(16) NOT NULL DEFAULT 'MEDIUM' CHECK (difficulty IN ('EASY', 'MEDIUM', 'HARD')),
    note         TEXT NOT NULL DEFAULT '',
    published_at TIMESTAMPTZ NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, version_id)
);

CREATE TABLE std_annotation_kp (
    std_id    BIGINT NOT NULL REFERENCES std_annotation(std_id) ON DELETE CASCADE,
    kp_id     BIGINT NOT NULL REFERENCES knowledge_point(kp_id) ON DELETE CASCADE,
    hit_count INT NOT NULL DEFAULT 1,
    PRIMARY KEY (std_id, kp_id)
);

CREATE TABLE std_prop (
    item_id    BIGSERIAL PRIMARY KEY,
    std_id     BIGINT NOT NULL REFERENCES std_annotation(std_id) ON DELETE CASCADE,
    item_kind  VARCHAR(8) NOT NULL CHECK (item_kind IN ('PROP', 'NON_ARG')),
    seq_no     INT NULL,
    char_start INT NOT NULL CHECK (char_start >= 0),
    char_end   INT NOT NULL,
    quote      TEXT NOT NULL,
    label_id   BIGINT NOT NULL REFERENCES label(label_id),
    explain    TEXT NOT NULL DEFAULT '',
    CONSTRAINT ck_sp_range CHECK (char_start < char_end),
    CONSTRAINT ck_sp_nonarg CHECK (item_kind <> 'NON_ARG' OR seq_no IS NULL),
    CONSTRAINT ex_sp_no_overlap EXCLUDE USING gist (std_id WITH =, int4range(char_start, char_end, '[)') WITH &&)
);
CREATE UNIQUE INDEX uq_sp_seq ON std_prop (std_id, seq_no) WHERE item_kind = 'PROP' AND seq_no IS NOT NULL;

CREATE TABLE std_rel (
    rel_id         BIGSERIAL PRIMARY KEY,
    std_id         BIGINT NOT NULL REFERENCES std_annotation(std_id) ON DELETE CASCADE,
    rel_code       VARCHAR(16) NOT NULL,
    target_type    VARCHAR(8) NOT NULL CHECK (target_type IN ('PROP', 'REL', 'NONE')),
    target_prop_id BIGINT NULL REFERENCES std_prop(item_id) ON DELETE CASCADE,
    target_rel_id  BIGINT NULL REFERENCES std_rel(rel_id) ON DELETE CASCADE,
    explain        TEXT NOT NULL DEFAULT '',
    CONSTRAINT ck_sr_target CHECK (
        (target_type = 'PROP' AND target_prop_id IS NOT NULL AND target_rel_id IS NULL) OR
        (target_type = 'REL'  AND target_prop_id IS NULL AND target_rel_id IS NOT NULL AND target_rel_id <> rel_id) OR
        (target_type = 'NONE' AND target_prop_id IS NULL AND target_rel_id IS NULL)
    )
);

CREATE TABLE std_rel_arg (
    rel_id      BIGINT NOT NULL REFERENCES std_rel(rel_id) ON DELETE CASCADE,
    std_prop_id BIGINT NOT NULL REFERENCES std_prop(item_id) ON DELETE CASCADE,
    PRIMARY KEY (rel_id, std_prop_id)
);

CREATE TABLE exercise (
    exercise_id BIGSERIAL PRIMARY KEY,
    title       VARCHAR(140) NOT NULL,
    kp_id       BIGINT NOT NULL REFERENCES knowledge_point(kp_id),
    std_id      BIGINT NOT NULL REFERENCES std_annotation(std_id),
    class_id    BIGINT NOT NULL REFERENCES class_room(class_id),
    scope       VARCHAR(8) NOT NULL DEFAULT 'BOTH' CHECK (scope IN ('PROP', 'REL', 'BOTH')),
    due_at      TIMESTAMPTZ NULL,
    instruction TEXT NOT NULL DEFAULT '',
    status      VARCHAR(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'PUBLISHED', 'CLOSED')),
    created_by  BIGINT NULL REFERENCES app_user(user_id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE exercise_target (
    exercise_id BIGINT NOT NULL REFERENCES exercise(exercise_id) ON DELETE CASCADE,
    student_id  BIGINT NOT NULL REFERENCES app_user(user_id),
    PRIMARY KEY (exercise_id, student_id)
);

CREATE TABLE attempt (
    attempt_id   BIGSERIAL PRIMARY KEY,
    exercise_id  BIGINT NULL REFERENCES exercise(exercise_id) ON DELETE SET NULL,
    std_id       BIGINT NOT NULL REFERENCES std_annotation(std_id),
    student_id   BIGINT NOT NULL REFERENCES app_user(user_id),
    attempt_no   INT NOT NULL DEFAULT 1,
    scope        VARCHAR(8) NOT NULL DEFAULT 'BOTH' CHECK (scope IN ('PROP', 'REL', 'BOTH')),
    prop_status  VARCHAR(12) NOT NULL DEFAULT 'DRAFT' CHECK (prop_status IN ('DRAFT', 'SUBMITTED', 'SKIPPED')),
    status       VARCHAR(12) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'SUBMITTED')),
    is_late      BOOLEAN NOT NULL DEFAULT false,
    version      INT NOT NULL DEFAULT 1,
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    submitted_at TIMESTAMPTZ NULL,
    spent_sec    INT NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX uq_attempt_ex ON attempt (exercise_id, student_id, attempt_no) WHERE exercise_id IS NOT NULL;
CREATE UNIQUE INDEX uq_attempt_free ON attempt (std_id, student_id, attempt_no) WHERE exercise_id IS NULL;
CREATE INDEX idx_attempt_student ON attempt (student_id, status);

CREATE TABLE attempt_prop (
    item_id    BIGSERIAL PRIMARY KEY,
    attempt_id BIGINT NOT NULL REFERENCES attempt(attempt_id) ON DELETE CASCADE,
    item_kind  VARCHAR(8) NOT NULL CHECK (item_kind IN ('PROP', 'NON_ARG')),
    seq_no     INT NULL,
    char_start INT NOT NULL CHECK (char_start >= 0),
    char_end   INT NOT NULL,
    quote      TEXT NOT NULL,
    label_id   BIGINT NULL REFERENCES label(label_id),
    state      VARCHAR(8) NOT NULL DEFAULT 'LABELED' CHECK (state IN ('LABELED', 'PENDING')),
    CONSTRAINT ck_atp_range CHECK (char_start < char_end),
    CONSTRAINT ck_atp_nonarg CHECK (item_kind <> 'NON_ARG' OR (seq_no IS NULL AND state = 'LABELED')),
    CONSTRAINT ck_atp_label CHECK (state <> 'LABELED' OR label_id IS NOT NULL),
    CONSTRAINT ex_atp_no_overlap EXCLUDE USING gist (attempt_id WITH =, int4range(char_start, char_end, '[)') WITH &&)
);
CREATE UNIQUE INDEX uq_atp_seq ON attempt_prop (attempt_id, seq_no) WHERE item_kind = 'PROP' AND seq_no IS NOT NULL;

CREATE TABLE attempt_rel (
    rel_id         BIGSERIAL PRIMARY KEY,
    attempt_id     BIGINT NOT NULL REFERENCES attempt(attempt_id) ON DELETE CASCADE,
    rel_code       VARCHAR(16) NOT NULL,
    target_type    VARCHAR(8) NOT NULL CHECK (target_type IN ('PROP', 'REL', 'NONE')),
    target_prop_id BIGINT NULL REFERENCES std_prop(item_id),
    target_rel_id  BIGINT NULL REFERENCES attempt_rel(rel_id) ON DELETE CASCADE,
    CONSTRAINT ck_atr_target CHECK (
        (target_type = 'PROP' AND target_prop_id IS NOT NULL AND target_rel_id IS NULL) OR
        (target_type = 'REL'  AND target_prop_id IS NULL AND target_rel_id IS NOT NULL AND target_rel_id <> rel_id) OR
        (target_type = 'NONE' AND target_prop_id IS NULL AND target_rel_id IS NULL)
    )
);

CREATE TABLE attempt_rel_arg (
    rel_id      BIGINT NOT NULL REFERENCES attempt_rel(rel_id) ON DELETE CASCADE,
    std_prop_id BIGINT NOT NULL REFERENCES std_prop(item_id),
    PRIMARY KEY (rel_id, std_prop_id)
);

CREATE TABLE evaluation (
    eval_id      BIGSERIAL PRIMARY KEY,
    source_type  VARCHAR(12) NOT NULL CHECK (source_type IN ('PRACTICE', 'FORMAL')),
    attempt_id   BIGINT NULL REFERENCES attempt(attempt_id) ON DELETE CASCADE,
    tc_id        BIGINT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    user_id      BIGINT NOT NULL REFERENCES app_user(user_id),
    stage        VARCHAR(8) NOT NULL CHECK (stage IN ('PROP', 'REL', 'BOTH')),
    std_id       BIGINT NULL REFERENCES std_annotation(std_id),
    prop_rate    NUMERIC(5, 2) NULL,
    rel_rate     NUMERIC(5, 2) NULL,
    summary      JSONB NOT NULL DEFAULT '{}'::jsonb,
    evaluated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_eval_user_src ON evaluation (user_id, source_type, evaluated_at DESC);
CREATE INDEX idx_eval_attempt ON evaluation (attempt_id);
CREATE INDEX idx_eval_tc ON evaluation (tc_id, user_id, stage);

CREATE TABLE diff_item (
    eval_id       BIGINT NOT NULL REFERENCES evaluation(eval_id) ON DELETE CASCADE,
    item_no       INT NOT NULL,
    subject       VARCHAR(8) NOT NULL CHECK (subject IN ('PROP', 'REL')),
    diff_type     VARCHAR(20) NOT NULL
                  CHECK (diff_type IN ('MATCH', 'LABEL_DIFF', 'SPAN_DIFF', 'MISS', 'EXTRA', 'REL_TYPE_DIFF', 'REL_ARG_DIFF')),
    is_match      BOOLEAN NOT NULL,
    ref_notation  VARCHAR(120) NULL,
    std_label_id  BIGINT NULL REFERENCES label(label_id),
    my_label_id   BIGINT NULL REFERENCES label(label_id),
    std_text      TEXT NOT NULL DEFAULT '',
    my_text       TEXT NOT NULL DEFAULT '',
    quote_snippet TEXT NOT NULL DEFAULT '',
    kp_id         BIGINT NOT NULL REFERENCES knowledge_point(kp_id),
    hint          TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (eval_id, item_no)
);
CREATE INDEX idx_diff_kp_match ON diff_item (kp_id, is_match);

CREATE TABLE mastery_record (
    student_id         BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    kp_id              BIGINT NOT NULL REFERENCES knowledge_point(kp_id) ON DELETE CASCADE,
    window_cnt         SMALLINT NOT NULL DEFAULT 0,
    window_correct_cnt SMALLINT NOT NULL DEFAULT 0,
    total_cnt          INT NOT NULL DEFAULT 0,
    master_rate        NUMERIC(5, 2) NULL,
    level              VARCHAR(16) NOT NULL DEFAULT 'INSUFFICIENT'
                       CHECK (level IN ('INSUFFICIENT', 'WEAK', 'FAIR', 'MASTERED')),
    last_error_at      TIMESTAMPTZ NULL,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, kp_id)
);

CREATE TABLE stats_daily_summary (
    stat_date   DATE NOT NULL,
    user_id     BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    kp_id       BIGINT NOT NULL REFERENCES knowledge_point(kp_id) ON DELETE CASCADE,
    source_type VARCHAR(12) NOT NULL CHECK (source_type IN ('PRACTICE', 'FORMAL')),
    total_cnt   INT NOT NULL DEFAULT 0,
    correct_cnt INT NOT NULL DEFAULT 0,
    diff_counts JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (stat_date, user_id, kp_id, source_type)
);

-- ============================================================
-- 5. 反馈、通知、导出与运维（8 张 + 前置 file_store = 9 张）
-- ============================================================
CREATE TABLE feedback_message (
    msg_id      BIGSERIAL PRIMARY KEY,
    msg_type    VARCHAR(16) NOT NULL CHECK (msg_type IN ('GUIDE_FB', 'REL_MSG', 'REVIEW_MSG', 'DIFF_Q')),
    ref_id      BIGINT NOT NULL,
    sender_id   BIGINT NOT NULL REFERENCES app_user(user_id),
    receiver_id BIGINT NULL REFERENCES app_user(user_id),
    content     TEXT NOT NULL,
    reply       TEXT NOT NULL DEFAULT '',
    status      VARCHAR(16) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'REPLIED')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE notification (
    n_id       BIGSERIAL PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    event_type VARCHAR(40) NOT NULL,
    title      VARCHAR(160) NOT NULL,
    content    TEXT NOT NULL DEFAULT '',
    link       VARCHAR(200) NOT NULL DEFAULT '#dashboard',
    is_read    BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_notif_user_read ON notification (user_id, is_read, created_at DESC);

CREATE TABLE remind_log (
    tc_id          BIGINT NOT NULL REFERENCES task_case(tc_id) ON DELETE CASCADE,
    target_user_id BIGINT NOT NULL REFERENCES app_user(user_id),
    remind_date    DATE NOT NULL,
    sender_id      BIGINT NOT NULL REFERENCES app_user(user_id),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tc_id, target_user_id, remind_date)
);

CREATE TABLE export_record (
    ex_id       BIGSERIAL PRIMARY KEY,
    task_id     BIGINT NOT NULL REFERENCES task(task_id),
    operator_id BIGINT NOT NULL REFERENCES app_user(user_id),
    case_ids    JSONB NOT NULL DEFAULT '[]'::jsonb,
    options     JSONB NOT NULL DEFAULT '{}'::jsonb,
    file_name   VARCHAR(180) NOT NULL,
    file_id     BIGINT NULL REFERENCES file_store(file_id) ON DELETE SET NULL,
    status      VARCHAR(16) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'RUNNING', 'DONE', 'FAILED')),
    progress    INT NOT NULL DEFAULT 0,
    error_msg   TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE outbox_event (
    event_id      BIGSERIAL PRIMARY KEY,
    event_type    VARCHAR(48) NOT NULL,
    dedup_key     VARCHAR(160) NULL,
    payload       JSONB NOT NULL DEFAULT '{}'::jsonb,
    status        VARCHAR(16) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'DEAD')),
    retry_cnt     INT NOT NULL DEFAULT 0,
    next_retry_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error    TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_outbox_dedup ON outbox_event (dedup_key) WHERE dedup_key IS NOT NULL;
CREATE INDEX idx_outbox_pending ON outbox_event (status, next_retry_at);

CREATE TABLE audit_log (
    log_id      BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NULL REFERENCES app_user(user_id),
    role_code   VARCHAR(16) NOT NULL DEFAULT '',
    action      VARCHAR(64) NOT NULL,
    target_type VARCHAR(32) NOT NULL DEFAULT '',
    target_id   VARCHAR(64) NOT NULL DEFAULT '',
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_addr     VARCHAR(64) NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_created ON audit_log (created_at DESC);

CREATE TABLE system_config (
    config_key   VARCHAR(64) PRIMARY KEY,
    config_value TEXT NOT NULL,
    description  VARCHAR(200) NOT NULL DEFAULT '',
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE backup_record (
    backup_id    BIGSERIAL PRIMARY KEY,
    trigger_type VARCHAR(16) NOT NULL CHECK (trigger_type IN ('AUTO', 'MANUAL')),
    file_path    TEXT NOT NULL DEFAULT '',
    size_bytes   BIGINT NOT NULL DEFAULT 0,
    status       VARCHAR(16) NOT NULL CHECK (status IN ('DONE', 'FAILED')),
    error_msg    TEXT NOT NULL DEFAULT '',
    operator_id  BIGINT NULL REFERENCES app_user(user_id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
