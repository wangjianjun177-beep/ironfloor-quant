#!/usr/bin/env python3
"""
IronFloor Quant — One-Time X API v2 OAuth 2.0 PKCE Code Exchange.
Runs inside GitHub Actions so X_CLIENT_SECRET and the returned refresh_token
never leave GitHub's encrypted runner/secret boundary.

NEVER prints access_token or refresh_token. Logs only scope, token_type, and expires_in.
"""

import os
import subprocess
import sys

import requests

TOKEN_URL = "https://api.x.com/2/oauth2/token"


def main():
    auth_code = os.environ.get("AUTH_CODE", "").strip()
    code_verifier = os.environ.get("CODE_VERIFIER", "").strip()
    redirect_uri = os.environ.get("REDIRECT_URI", "").strip() or "https://ironfloor-quant.pages.dev"
    client_id = os.environ.get("X_CLIENT_ID", "").strip()
    client_secret = os.environ.get("X_CLIENT_SECRET", "").strip()
    sync_token = os.environ.get("GH_SECRET_SYNC_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()

    missing = [
        k for k, v in (
            ("AUTH_CODE", auth_code),
            ("CODE_VERIFIER", code_verifier),
            ("X_CLIENT_ID", client_id),
            ("X_CLIENT_SECRET", client_secret),
            ("GH_SECRET_SYNC_TOKEN", sync_token),
            ("GITHUB_REPOSITORY", repo),
        ) if not v
    ]
    if missing:
        print(f"[ERR] Missing required environment variable(s): {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    resp = requests.post(
        TOKEN_URL,
        auth=(client_id, client_secret),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        print(f"[ERR] Token exchange failed [{resp.status_code}]: {resp.text}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    scope = data.get("scope", "")
    token_type = data.get("token_type", "")
    expires_in = data.get("expires_in", "")
    has_access = bool(data.get("access_token"))
    refresh_token = data.get("refresh_token", "")

    print(f"[OK] Token exchange succeeded: token_type={token_type} expires_in={expires_in}s access_token_received={has_access}")
    print(f"[OK] Granted scopes: {scope}")
    if "media.write" not in scope.split():
        print("[WARN] Granted scope list does NOT include media.write!", file=sys.stderr)
    if not refresh_token:
        print("[ERR] Response did NOT include refresh_token (check offline.access scope).", file=sys.stderr)
        sys.exit(1)

    env = os.environ.copy()
    env["GH_TOKEN"] = sync_token
    proc = subprocess.run(
        ["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", repo],
        input=refresh_token.encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=30,
    )
    if proc.returncode != 0:
        err_msg = proc.stderr.decode("utf-8", errors="replace").strip()
        print(f"[ERR] Failed to save X_REFRESH_TOKEN secret (gh exit {proc.returncode}): {err_msg}", file=sys.stderr)
        sys.exit(1)

    print("[OK] Saved new X_REFRESH_TOKEN (with granted scopes above) to GitHub Actions Secrets.")


if __name__ == "__main__":
    main()
