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
ALTER TABLE family_members ADD COLUMN IF NOT EXISTS display_order INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_family_members_parent_code ON family_members(parent_code);
CREATE INDEX IF NOT EXISTS idx_family_members_generation ON family_members(generation);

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
