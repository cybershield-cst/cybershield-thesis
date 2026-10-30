-- CyberShield schema. Runs once, when Postgres starts with an empty volume
-- (docker-compose.yml mounts this folder at /docker-entrypoint-initdb.d).

-- --- Accounts --------------------------------------------------------------------------

CREATE TABLE users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    mfa_secret VARCHAR(64),
    -- Last accepted TOTP time step: a code works once, not for its whole ~90 s window
    totp_last_step BIGINT NOT NULL DEFAULT 0,

-- Split-secret key pair (security/kdf.py): the private key is wrapped by
-- KEK(Secret A, Argon2id(password)), and again by KEK(Secret A, recovery key) so a
-- forgotten password can be reset without losing files. The recovery key is shown
-- once at sign-up and never stored.
kdf_salt BYTEA,
public_key BYTEA,
wrapped_private_key BYTEA,
recovery_wrapped_private_key BYTEA,

-- Account settings: display name, and reversible deactivation (sharing paused)
display_name VARCHAR(100),
deactivated_at TIMESTAMP WITH TIME ZONE,

-- Creator credit embedded in every delivered copy
creator_name VARCHAR(200),
copyright_notice VARCHAR(500),
website VARCHAR(300),

-- AI/ML usage terms embedded in delivered copies. 'notAllowed' = reserved (C2PA
-- vocabulary); the defaults reserve everything.
ai_training VARCHAR(10) NOT NULL DEFAULT 'notAllowed' CHECK (
    ai_training IN ('allowed', 'notAllowed')
),
ai_generative_training VARCHAR(10) NOT NULL DEFAULT 'notAllowed' CHECK (
    ai_generative_training IN ('allowed', 'notAllowed')
),
ai_inference VARCHAR(10) NOT NULL DEFAULT 'notAllowed' CHECK (
    ai_inference IN ('allowed', 'notAllowed')
),
data_mining VARCHAR(10) NOT NULL DEFAULT 'notAllowed' CHECK (
    data_mining IN ('allowed', 'notAllowed')
),
ai_policy_url VARCHAR(300),

-- What the shareable (simple) trace report reveals
report_recipient VARCHAR(6) NOT NULL DEFAULT 'masked' CHECK (report_recipient IN ('full', 'masked', 'hidden')),
    report_show_file_name BOOLEAN NOT NULL DEFAULT TRUE,
    report_show_analyst BOOLEAN NOT NULL DEFAULT FALSE,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- One-time recovery codes: sign in when the authenticator app is lost. Each replaces the
-- 6-digit code once; the password is still needed (it unlocks the private key). Only a
-- hash is stored, like share tokens.
CREATE TABLE recovery_codes (
    user_id UUID NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    code_hash CHAR(64) NOT NULL,
    used_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, code_hash)
);

-- --- Files ------------------------------------------------------------------------------

-- NULL parent_id = the user's root
CREATE TABLE folders (
    folder_id UUID PRIMARY KEY DEFAULT gen_random_uuid (),
    owner_id UUID NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    parent_id UUID REFERENCES folders (folder_id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    UNIQUE NULLS NOT DISTINCT (owner_id, parent_id, name)
);

CREATE INDEX folders_owner_parent_idx ON folders (owner_id, parent_id);

-- FAILED: the upload was bad or processing failed, instead of PROCESSING forever
CREATE TYPE package_status_enum AS ENUM ('PROCESSING', 'READY', 'FAILED');

CREATE TABLE transfer_packages (
    package_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id UUID NOT NULL REFERENCES users(user_id),
    -- NULL = the root. RESTRICT, not CASCADE: deleting a folder must go through the API,
    -- which also shreds each file's vault object. A bare cascade would orphan ciphertext.
    folder_id UUID REFERENCES folders(folder_id) ON DELETE RESTRICT,
    storage_uuid_path VARCHAR(512) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    status package_status_enum DEFAULT 'PROCESSING',
    -- The file's DEK, sealed to the owner's public key by the ingest job
    sealed_dek BYTEA,

-- Rights confirmation: the uploader owns the image or may distribute it, and accepts
-- the Terms. Without both, a file can be stored but not shared (never watermarked).
rights_confirmed_at TIMESTAMP WITH TIME ZONE,
terms_version VARCHAR(20),

-- Re-upload detection (security/origin_check.py): does the upload carry another
-- account's forensic mark? If so it is a re-shared delivery: the earlier credit is
-- kept and origin_mark_id links it into the custody chain (see watermark_log).
origin_checked BOOLEAN NOT NULL DEFAULT FALSE,
    foreign_origin BOOLEAN NOT NULL DEFAULT FALSE,
    origin_mark_id CHAR(16),
    watermark_enabled BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX transfer_packages_owner_folder_idx ON transfer_packages (sender_id, folder_id);

-- --- Sharing ----------------------------------------------------------------------------

CREATE TYPE share_status_enum AS ENUM ('ACTIVE', 'EXPIRED', 'REVOKED');

-- A share delivers one file (transfer_package_id) or a folder (folder_id) to one recipient
CREATE TABLE transfer_shares (
    share_id UUID PRIMARY KEY DEFAULT gen_random_uuid (),
    transfer_package_id UUID REFERENCES transfer_packages (package_id) ON DELETE CASCADE,
    folder_id UUID REFERENCES folders (folder_id) ON DELETE CASCADE,
    title VARCHAR(255),
    recipient_email VARCHAR(255) NOT NULL,
    -- SHA-256 of the link token, never the token itself
    access_token VARCHAR(256) UNIQUE NOT NULL,
    status share_status_enum DEFAULT 'ACTIVE',
    -- 'original' (full file) or 'proof' (downscaled to proof_px, visibly marked). A proof
    -- share can later be released to 'original'; never the other way.
    mode VARCHAR(10) NOT NULL DEFAULT 'original' CHECK (mode IN ('original', 'proof')),
    proof_px INT NOT NULL DEFAULT 1200 CHECK (proof_px BETWEEN 400 AND 2400),
    max_downloads INT DEFAULT 3, -- per file
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    -- One-time code emailed to the recipient before they can download
    otp_hash VARCHAR(64),
    otp_expires_at TIMESTAMP WITH TIME ZONE,
    otp_attempts INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Each file in a share: its DEK wrapped by KEK(Secret A, share token), and its own
-- download count. The wrapped DEK is destroyed when the share or the file's quota ends.
CREATE TABLE share_items (
    share_id UUID NOT NULL REFERENCES transfer_shares (share_id) ON DELETE CASCADE,
    package_id UUID NOT NULL REFERENCES transfer_packages (package_id) ON DELETE CASCADE,
    wrapped_dek BYTEA,
    download_count INT NOT NULL DEFAULT 0,
    PRIMARY KEY (share_id, package_id)
);

CREATE INDEX share_items_package_idx ON share_items (package_id);

-- --- Forensics --------------------------------------------------------------------------

-- Every watermarked copy delivered (plan.md 4.2). No foreign keys on purpose: evidence
-- must outlive package and share deletion.
-- Custody chain for re-shared deliveries (A delivers to B, B re-shares to C, ...): every
-- account uses the same watermark key, so a re-share's mark overwrites the previous one
-- in the pixels. parent_mark_id (copied from transfer_packages.origin_mark_id) keeps the
-- chain instead; walking it upwards reaches the original owner, who is credited and can
-- trace leaks of later re-shares.
CREATE TABLE watermark_log (
    mark_id CHAR(16) PRIMARY KEY, -- hex of the 64-bit mark embedded in the file
    parent_mark_id CHAR(16),
    sender_id UUID NOT NULL,
    package_id UUID NOT NULL,
    share_id UUID NOT NULL,
    recipient_email VARCHAR(255) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    mode VARCHAR(10) NOT NULL DEFAULT 'original',
    -- Delivered size, for resynchronising resized leaks
    width INT,
    height INT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX watermark_log_sender_idx ON watermark_log (sender_id);

CREATE INDEX watermark_log_parent_idx ON watermark_log (parent_mark_id);

-- Saved trace reports ("My reports"): only the index shown in the list. The report itself
-- is in the vault bucket (storage_key), encrypted with a DEK sealed to the owner's public
-- key, like a stored file. Its content is the server's own trace result, never data sent
-- by the browser.
CREATE TABLE trace_reports (
    report_id UUID PRIMARY KEY,
    owner_id UUID NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    title VARCHAR(200),
    file_name VARCHAR(255),
    sha256 CHAR(64) NOT NULL,
    found BOOLEAN NOT NULL,
    recipient_email VARCHAR(255),
    analysed_at TIMESTAMP WITH TIME ZONE NOT NULL,
    storage_key VARCHAR(512) NOT NULL,
    sealed_dek BYTEA NOT NULL,
    saved_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX trace_reports_owner_idx ON trace_reports (owner_id, saved_at DESC);