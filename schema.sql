-- Chhabra Family Tree & Lineage Portal PostgreSQL Schema
-- Compatible with PostgreSQL 14+ (Local & Managed e.g. Aiven)

CREATE TABLE IF NOT EXISTS family_members (
    id SERIAL PRIMARY KEY,
    member_code VARCHAR(20) UNIQUE NOT NULL,
    member_name VARCHAR(150) NOT NULL,
    generation INTEGER NOT NULL,
    generation_title VARCHAR(120) NOT NULL,
    father_name VARCHAR(150) NOT NULL,
    parent_code VARCHAR(20) REFERENCES family_members(member_code) ON DELETE SET NULL,
    primary_branch VARCHAR(120) NOT NULL,
    sub_branch VARCHAR(120) NOT NULL,
    offspring_count INTEGER NOT NULL DEFAULT 0,
    ancestral_origin VARCHAR(200) NOT NULL DEFAULT 'खण्डेला (सीकर, राजस्थान)',
    lineage_path TEXT NOT NULL,
    mobile_number VARCHAR(20) UNIQUE,
    email VARCHAR(150) DEFAULT '',
    current_city VARCHAR(100) DEFAULT '',
    current_address TEXT DEFAULT '',
    occupation VARCHAR(150) DEFAULT '',
    date_of_birth VARCHAR(30) DEFAULT '',
    bio_notes TEXT DEFAULT '',
    relationship VARCHAR(100) DEFAULT 'Lineage Member',
    gender VARCHAR(20) DEFAULT 'Male',
    mother_name VARCHAR(150) DEFAULT '',
    spouse_name VARCHAR(150) DEFAULT '',
    spouse_father_name VARCHAR(150) DEFAULT '',
    spouse_mother_name VARCHAR(150) DEFAULT '',
    spouse_origin VARCHAR(200) DEFAULT '',
    marriage_date VARCHAR(30) DEFAULT '',
    member_name_hi VARCHAR(150) DEFAULT '',
    father_name_hi VARCHAR(150) DEFAULT '',
    spouse_name_hi VARCHAR(150) DEFAULT '',
    lineage_path_hi TEXT DEFAULT '',
    approval_status VARCHAR(30) NOT NULL DEFAULT 'approved',
    profile_pic_url TEXT DEFAULT '',
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    map_place_name VARCHAR(200) DEFAULT '',
    display_order INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Safe additive migrations for existing tables
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS relationship VARCHAR(100) DEFAULT 'Lineage Member';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS gender VARCHAR(20) DEFAULT 'Male';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS mother_name VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS spouse_name VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS spouse_father_name VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS spouse_mother_name VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS spouse_origin VARCHAR(200) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS marriage_date VARCHAR(30) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS member_name_hi VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS father_name_hi VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS spouse_name_hi VARCHAR(150) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS lineage_path_hi TEXT DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS approval_status VARCHAR(30) NOT NULL DEFAULT 'approved';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS profile_pic_url TEXT DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION;
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION;
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS map_place_name VARCHAR(200) DEFAULT '';
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS display_order INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_family_members_parent_code ON family_members(parent_code);
CREATE INDEX IF NOT EXISTS idx_family_members_generation ON family_members(generation);
CREATE INDEX IF NOT EXISTS idx_family_members_approval_status ON family_members(approval_status);

CREATE TABLE IF NOT EXISTS otp_sessions (
    id SERIAL PRIMARY KEY,
    mobile_number VARCHAR(20) NOT NULL,
    otp_code VARCHAR(10) NOT NULL,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_otp_sessions_mobile ON otp_sessions(mobile_number, created_at DESC);

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key VARCHAR(100) PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id SERIAL PRIMARY KEY,
    actor_code VARCHAR(20) DEFAULT 'GUEST',
    actor_name VARCHAR(150) NOT NULL DEFAULT 'Family Visitor',
    action_type VARCHAR(60) NOT NULL,
    target_member_code VARCHAR(20) DEFAULT '',
    target_member_name VARCHAR(150) DEFAULT '',
    details_json TEXT DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_created_at ON activity_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_actor ON activity_logs(actor_name, created_at DESC);

CREATE TABLE IF NOT EXISTS ai_conversations (
    id SERIAL PRIMARY KEY,
    actor_code VARCHAR(20) DEFAULT 'GUEST',
    actor_name VARCHAR(150) NOT NULL DEFAULT 'Family Visitor',
    input_mode VARCHAR(20) NOT NULL DEFAULT 'text',
    user_message TEXT NOT NULL,
    ai_reply TEXT NOT NULL,
    matched_codes TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_conv_actor ON ai_conversations(actor_name, created_at DESC);

CREATE TABLE IF NOT EXISTS user_activity (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(60) NOT NULL DEFAULT 'guest',
    user_name VARCHAR(120) NOT NULL DEFAULT 'Family Guest',
    action_type VARCHAR(60) NOT NULL,
    target_member_id VARCHAR(20) DEFAULT '',
    ai_transcript TEXT DEFAULT '',
    metadata_json TEXT DEFAULT '{}',
    device VARCHAR(120) DEFAULT 'web',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_activity_user ON user_activity(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_activity_target ON user_activity(target_member_id, created_at DESC);

CREATE TABLE IF NOT EXISTS relative_suggestions (
    id SERIAL PRIMARY KEY,
    submitted_by_user_id VARCHAR(60) NOT NULL DEFAULT 'guest',
    submitted_by_name VARCHAR(120) NOT NULL DEFAULT 'Family Member',
    parent_code VARCHAR(20),
    suggested_name VARCHAR(150) NOT NULL,
    relationship VARCHAR(100) DEFAULT 'Relative',
    mobile_number VARCHAR(20) DEFAULT '',
    spouse_name VARCHAR(150) DEFAULT '',
    spouse_father_name VARCHAR(150) DEFAULT '',
    spouse_mother_name VARCHAR(150) DEFAULT '',
    current_city VARCHAR(100) DEFAULT '',
    notes TEXT DEFAULT '',
    status VARCHAR(30) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS quiz_scores (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(60) NOT NULL,
    user_name VARCHAR(120) NOT NULL,
    score INTEGER NOT NULL DEFAULT 0,
    total_questions INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS namaste_nudges (
    id SERIAL PRIMARY KEY,
    from_user_id VARCHAR(60) NOT NULL,
    from_name VARCHAR(120) NOT NULL,
    to_member_code VARCHAR(20) NOT NULL,
    to_name VARCHAR(150) NOT NULL,
    message TEXT DEFAULT '🙏 सादर नमस्ते!',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
