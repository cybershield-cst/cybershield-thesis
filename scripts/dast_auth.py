"""Automated 2FA authentication script for DAST security scans (ZAP & Nuclei).

Authenticates a dedicated DAST test user via CyberShield's 2FA TOTP flow
and exports the resulting session cookie to GitHub Actions environment.
"""

import os
import sys
from urllib.parse import urlparse

try:
    import pyotp
    import requests
except ImportError:
    print("Error: 'pyotp' and 'requests' packages are required. Run: pip install pyotp requests")
    sys.exit(1)


def authenticate() -> None:
    audit_url = os.environ.get("AUDIT_URL", "").strip().rstrip("/")
    if audit_url.endswith("/api"):
        audit_url = audit_url[:-4]
    email = os.environ.get("DAST_EMAIL", "").strip() or None
    password = os.environ.get("DAST_PASSWORD", "").strip() or None
    totp_secret = os.environ.get("DAST_TOTP_SECRET", "").strip() or None

    # If credentials are not configured, exit gracefully and let DAST run unauthenticated
    if not email or not password or not totp_secret:
        print("::notice::DAST 2FA credentials (DAST_EMAIL, DAST_PASSWORD, DAST_TOTP_SECRET) not set. Running unauthenticated scan.")
        return

    # Validate that audit URL uses HTTPS before transmitting credentials or bypass tokens
    parsed = urlparse(audit_url)
    if parsed.scheme.lower() != "https":
        print(f"::error::Audit URL must use HTTPS to safeguard credentials and bypass tokens: {audit_url}")
        sys.exit(1)

    session = requests.Session()
    raw_bypass = os.environ.get("DAST_BYPASS_TOKEN")
    bypass_token = raw_bypass.strip() if raw_bypass else None
    if bypass_token:
        # The backend accepts the bypass only in this dedicated header, never as a Turnstile token
        session.headers["x-dast-bypass"] = bypass_token

    # Step 1: Submit email & password to login endpoint
    login_url = f"{audit_url}/api/auth/login"
    print(f"Submitting credentials to: {login_url}")
    try:
        login_res = session.post(
            login_url,
            json={"email": email, "password": password},
            timeout=15,
            allow_redirects=False,
        )
        if 300 <= login_res.status_code < 400:
            print(f"::error::Unexpected redirect from login endpoint ({login_res.status_code})")
            sys.exit(1)
        login_res.raise_for_status()
        login_data = login_res.json()
        mfa_token = login_data.get("mfa_token")
        if not mfa_token:
            print(f"::error::Login response did not contain mfa_token: {login_data}")
            sys.exit(1)
    except Exception as e:
        print(f"::error::DAST login request failed: {e}")
        sys.exit(1)

    # Step 2: Compute current TOTP code using the base32 secret
    totp = pyotp.TOTP(totp_secret)
    current_code = totp.now()
    print("Generated live TOTP 2FA code.")

    # Step 3: Complete 2FA verification
    mfa_url = f"{audit_url}/api/auth/mfa/verify"
    try:
        mfa_res = session.post(
            mfa_url,
            json={"mfa_token": mfa_token, "code": current_code},
            timeout=15,
            allow_redirects=False,
        )
        if 300 <= mfa_res.status_code < 400:
            print(f"::error::Unexpected redirect from MFA verification endpoint ({mfa_res.status_code})")
            sys.exit(1)
        mfa_res.raise_for_status()
    except Exception as e:
        print(f"::error::DAST MFA verification request failed: {e}")
        sys.exit(1)

    # Step 4: Extract the session cookie
    cst_session = session.cookies.get("cst_session")
    if not cst_session:
        # Check Set-Cookie header directly if needed
        set_cookie = mfa_res.headers.get("Set-Cookie", "")
        if "cst_session=" in set_cookie:
            import re
            match = re.search(r"cst_session=([^;]+)", set_cookie)
            if match:
                cst_session = match.group(1)

    if not cst_session:
        print("::error::MFA succeeded but 'cst_session' cookie was not found in response!")
        sys.exit(1)

    # Mask token in GitHub Action logs
    print(f"::add-mask::{cst_session}")
    print("::notice::DAST test user successfully authenticated via 2FA! Session token injected for ZAP & Nuclei.")

    # Export to GitHub Environment
    domain = parsed.netloc or audit_url.replace("https://", "").replace("http://", "").split("/")[0]

    github_env = os.environ.get("GITHUB_ENV")
    if github_env and os.path.exists(github_env):
        with open(github_env, "a", encoding="utf-8") as f:
            f.write("AUTH_HEADER_NAME=Authorization\n")
            f.write(f"AUTH_HEADER_VAL=Bearer {cst_session}\n")
            f.write(f"AUTH_DOMAIN={domain}\n")
            f.write(f"NUCLEI_AUTH_FLAG=-H \"Authorization: Bearer {cst_session}\"\n")


if __name__ == "__main__":
    authenticate()
