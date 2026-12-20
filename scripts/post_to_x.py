#!/usr/bin/env python3
"""
IronFloor Quant — Automated Daily X (Twitter) Publisher via X API v2 + Resend Fallback.

Modes:
  1. FULL AUTO (when X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_TOKEN_SECRET are set):
     - Uploads docs/cards/daily_card.png via X API v2 chunked media upload (initialize -> append -> finalize).
     - Posts tweet1 (link-free for max reach & ~$0.015 Pay-Per-Use cost) via POST https://api.x.com/2/tweets.
     - Optionally posts tweet2_reply with dashboard/GitHub links when X_POST_REPLY_LINK=true.
     - Records post ID and date in data/x_post_state.json to prevent duplicate posts.
  2. EMAIL FALLBACK (when X API secrets are not yet configured):
     - Sends the selected best-angle daily tweet copy + card link to ALERT_TO_EMAILS via Resend
       so you can review and post in 10 seconds until X API keys are wired.
  3. DRY-RUN (--dry-run or DRY_RUN=true):
     - Prints the selected angle, tweet copy, char count, and image status without posting or emailing.
"""

import html
import json
import mimetypes
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TWEET_JSON = os.path.join(ROOT, "docs", "cards", "daily_tweet.json")
CARD_PNG = os.path.join(ROOT, "docs", "cards", "daily_card.png")
STATE_JSON = os.path.join(ROOT, "data", "x_post_state.json")

TOKEN_URL = "https://api.x.com/2/oauth2/token"
INIT_URL = "https://api.x.com/2/media/upload/initialize"
APPEND_URL_TPL = "https://api.x.com/2/media/upload/{media_id}/append"
FINALIZE_URL_TPL = "https://api.x.com/2/media/upload/{media_id}/finalize"
TWEETS_URL = "https://api.x.com/2/tweets"


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def env_bool(name, default=False):
    raw = os.environ.get(name, "")
    if raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def persist_rotated_refresh_token(new_refresh_token):
    """Persist rotated single-use X OAuth 2.0 refresh token via gh stdin (never echoed)."""
    sync_token = os.environ.get("GH_SECRET_SYNC_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not sync_token or not repo:
        raise RuntimeError(
            "Missing GH_SECRET_SYNC_TOKEN or GITHUB_REPOSITORY — cannot persist rotated X_REFRESH_TOKEN."
        )
    env = os.environ.copy()
    env["GH_TOKEN"] = sync_token
    proc = subprocess.run(
        ["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", repo],
        input=new_refresh_token.encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=30,
    )
    if proc.returncode != 0:
        err_msg = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Failed to persist rotated X_REFRESH_TOKEN (gh exit {proc.returncode}): {err_msg}")
    print("[OK] Persisted rotated X_REFRESH_TOKEN to GitHub Actions Secrets.")


def refresh_oauth2_token(client_id, client_secret, refresh_token, allow_unpersisted=False):
    """Exchange single-use X OAuth 2.0 refresh_token and persist the new one before posting."""
    import requests

    sync_token = os.environ.get("GH_SECRET_SYNC_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not allow_unpersisted and (not sync_token or not repo):
        raise RuntimeError(
            "Refusing to consume single-use X_REFRESH_TOKEN without GH_SECRET_SYNC_TOKEN & GITHUB_REPOSITORY. "
            "Add a repo-scoped Fine-grained PAT (Actions Secrets: Read and write) as GH_SECRET_SYNC_TOKEN."
        )

    resp = requests.post(
        TOKEN_URL,
        auth=(client_id, client_secret),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"X OAuth 2.0 token refresh failed [{resp.status_code}]: {resp.text}")

    data = resp.json()
    access_token = data.get("access_token")
    new_refresh = data.get("refresh_token")
    if not access_token:
        raise RuntimeError("X OAuth 2.0 token refresh response missing access_token.")

    if new_refresh:
        if not allow_unpersisted:
            persist_rotated_refresh_token(new_refresh)
        else:
            print("[WARN] --allow-unpersisted-refresh set; rotated refresh_token was NOT persisted.")
    else:
        print("[WARN] X token refresh response did not return a new refresh_token.")

    return access_token


def upload_media_v2(file_path, auth=None, headers=None):
    import requests

    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Card image not found: {file_path}")

    req_headers = dict(headers or {})
    total_bytes = os.path.getsize(file_path)
    media_type, _ = mimetypes.guess_type(file_path)
    if not media_type:
        media_type = "image/png"

    init_resp = requests.post(
        INIT_URL,
        json={
            "media_type": media_type,
            "total_bytes": total_bytes,
            "media_category": "tweet_image",
        },
        auth=auth,
        headers=req_headers,
        timeout=30,
    )
    if init_resp.status_code not in (200, 201):
        raise RuntimeError(f"X media init failed [{init_resp.status_code}]: {init_resp.text}")

    init_data = init_resp.json()
    media_id = (init_data.get("data") or {}).get("id") or init_data.get("id")
    if not media_id:
        raise RuntimeError(f"X media init missing media_id: {init_data}")

    chunk_size = 5 * 1024 * 1024
    segment_index = 0
    append_url = APPEND_URL_TPL.format(media_id=media_id)
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            app_resp = requests.post(
                append_url,
                data={"segment_index": str(segment_index)},
                files={"media": (os.path.basename(file_path), chunk, media_type)},
                auth=auth,
                headers=req_headers,
                timeout=30,
            )
            if app_resp.status_code not in (200, 204):
                raise RuntimeError(
                    f"X media append failed seg={segment_index} [{app_resp.status_code}]: {app_resp.text}"
                )
            segment_index += 1

    fin_resp = requests.post(
        FINALIZE_URL_TPL.format(media_id=media_id),
        auth=auth,
        headers=req_headers,
        timeout=30,
    )
    if fin_resp.status_code not in (200, 201):
        raise RuntimeError(f"X media finalize failed [{fin_resp.status_code}]: {fin_resp.text}")

    return str(media_id)


def _publish_tweet_and_reply(tweet_data, card_path, post_reply=False, auth=None, headers=None):
    import requests

    req_headers = dict(headers or {})
    media_id = upload_media_v2(card_path, auth=auth, headers=req_headers)
    payload = {
        "text": tweet_data["tweet1"],
        "media": {"media_ids": [media_id]},
    }
    resp = requests.post(TWEETS_URL, json=payload, auth=auth, headers=req_headers, timeout=30)
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"X post tweet1 failed [{resp.status_code}]: {resp.text}")

    tweet1_id = (resp.json().get("data") or {}).get("id")
    reply_id = None
    if post_reply and tweet1_id and tweet_data.get("tweet2_reply"):
        r_payload = {
            "text": tweet_data["tweet2_reply"],
            "reply": {"in_reply_to_tweet_id": str(tweet1_id)},
        }
        r_resp = requests.post(TWEETS_URL, json=r_payload, auth=auth, headers=req_headers, timeout=30)
        if r_resp.status_code not in (200, 201):
            print(f"[WARN] Reply tweet failed [{r_resp.status_code}]: {r_resp.text}", file=sys.stderr)
        else:
            reply_id = (r_resp.json().get("data") or {}).get("id")

    return {"mediaId": media_id, "tweetId": tweet1_id, "replyId": reply_id}


def post_via_x_oauth2(tweet_data, card_path, post_reply=False, allow_unpersisted=False):
    client_id = os.environ["X_CLIENT_ID"].strip()
    client_secret = os.environ["X_CLIENT_SECRET"].strip()
    refresh_token = os.environ["X_REFRESH_TOKEN"].strip()
    access_token = refresh_oauth2_token(
        client_id, client_secret, refresh_token, allow_unpersisted=allow_unpersisted
    )
    headers = {"Authorization": f"Bearer {access_token}"}
    return _publish_tweet_and_reply(tweet_data, card_path, post_reply=post_reply, headers=headers)


def post_via_x_api(tweet_data, card_path, post_reply=False):
    from requests_oauthlib import OAuth1

    api_key = os.environ["X_API_KEY"].strip()
    api_secret = os.environ["X_API_SECRET"].strip()
    access_token = os.environ["X_ACCESS_TOKEN"].strip()
    access_secret = os.environ["X_ACCESS_TOKEN_SECRET"].strip()

    auth = OAuth1(
        api_key,
        client_secret=api_secret,
        resource_owner_key=access_token,
        resource_owner_secret=access_secret,
    )
    return _publish_tweet_and_reply(tweet_data, card_path, post_reply=post_reply, auth=auth)


def send_fallback_email(tweet_data, dashboard_url):
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    from_email = os.environ.get("ALERT_FROM_EMAIL", "").strip() or "IronFloor Quant <onboarding@resend.dev>"
    to_raw = os.environ.get("ALERT_TO_EMAILS", "").strip()
    to_list = [e.strip() for e in to_raw.split(",") if e.strip()]
    if not api_key or not to_list:
        print("[INFO] Resend secrets not set; skipping fallback daily X draft email.")
        return None

    card_url = f"{dashboard_url.rstrip('/')}/cards/daily_card.png"
    t1_esc = html.escape(tweet_data["tweet1"]).replace("\n", "<br/>")
    t2_esc = html.escape(tweet_data.get("tweet2_reply", "")).replace("\n", "<br/>")
    day_n = tweet_data.get("dayNumber", 1)
    angle = html.escape(tweet_data.get("angle", ""))
    reason = html.escape(tweet_data.get("angleReason", ""))

    subject = f"[Daily X Draft] Day {day_n} ($1K→$1M) · {tweet_data['angle']}"
    body_html = f"""
    <div style="font-family:Inter,Arial,sans-serif;background:#0b0f17;color:#f1f5f9;padding:24px;max-width:640px;margin:0 auto;border-radius:12px;">
      <div style="border-bottom:2px solid #14b8a6;padding-bottom:10px;margin-bottom:16px;">
        <div style="font-size:12px;color:#14b8a6;font-weight:700;letter-spacing:1px;">IRONFLOOR QUANT · DAILY X DRAFT (EMAIL FALLBACK)</div>
        <h2 style="margin:6px 0 0;color:#ffffff;">Day {day_n} · Selected Angle: {angle}</h2>
        <p style="margin:6px 0 0;font-size:13px;color:#94a3b8;">{reason}</p>
      </div>
      <div style="background:#111827;border:1px solid #26344a;border-radius:8px;padding:14px;margin-bottom:14px;">
        <div style="font-size:12px;color:#38bdf8;font-weight:700;margin-bottom:6px;">TWEET 1 ({tweet_data.get('charCount', len(tweet_data['tweet1']))} chars · NO LINK for max reach)</div>
        <div style="font-size:14px;line-height:1.55;color:#f1f5f9;">{t1_esc}</div>
      </div>
      <div style="background:#111827;border:1px solid #26344a;border-radius:8px;padding:14px;margin-bottom:14px;">
        <div style="font-size:12px;color:#f59e0b;font-weight:700;margin-bottom:6px;">OPTIONAL REPLY (Links go in reply)</div>
        <div style="font-size:13px;line-height:1.5;color:#cbd5e1;">{t2_esc}</div>
      </div>
      <p style="text-align:center;margin:18px 0;">
        <a href="{card_url}" style="background:#14b8a6;color:#0b0f17;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:700;font-size:13px;margin-right:8px;">Open 1200×675 Card Image</a>
        <a href="https://x.com/compose/post" style="border:1px solid #334866;color:#f1f5f9;text-decoration:none;padding:9px 16px;border-radius:8px;font-weight:700;font-size:13px;">Post on 𝕏 →</a>
      </p>
      <p style="font-size:11px;color:#64748b;border-top:1px solid #1e293b;padding-top:10px;">
        X API secrets are not yet configured in GitHub Secrets. Once you add X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, and X_ACCESS_TOKEN_SECRET, this workflow automatically publishes directly to @IronFloorQuant.
      </p>
    </div>
    """

    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps({
            "from": from_email,
            "to": to_list,
            "subject": subject,
            "html": body_html,
        }).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "IronFloorQuant/2.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        print(f"[ERR] Resend fallback email HTTP {e.code}: {err_body}", file=sys.stderr)
        raise


def main():
    dry_run = ("--dry-run" in sys.argv) or env_bool("DRY_RUN", False)
    force = ("--force" in sys.argv) or env_bool("FORCE_POST", False)
    allow_unpersisted = "--allow-unpersisted-refresh" in sys.argv
    post_reply = env_bool("X_POST_REPLY_LINK", False)
    send_email = env_bool("SEND_FALLBACK_EMAIL", True)
    dashboard_url = os.environ.get("DASHBOARD_URL", "").strip() or "https://ironfloor-quant.pages.dev"

    tweet_data = load_json(TWEET_JSON, None)
    if not tweet_data or not tweet_data.get("tweet1"):
        print(f"[ERR] Missing or invalid {TWEET_JSON}. Run render_x_card.py first.", file=sys.stderr)
        sys.exit(1)

    state = load_json(STATE_JSON, {})
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = tweet_data.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    card_exists = os.path.exists(CARD_PNG)
    card_bytes = os.path.getsize(CARD_PNG) if card_exists else 0

    print(f"[INFO] Date: {today} | Day: {tweet_data.get('dayNumber')} | Angle: {tweet_data.get('angle')}")
    print(f"[INFO] Reason: {tweet_data.get('angleReason')}")
    print(f"[INFO] Card: {CARD_PNG} ({card_bytes} bytes) | Tweet1: {len(tweet_data['tweet1'])} chars")
    print("--- TWEET 1 ---")
    print(tweet_data["tweet1"])
    print("--- OPTIONAL REPLY ---")
    print(tweet_data.get("tweet2_reply", ""))
    print("---------------")

    if dry_run:
        print("[DRY-RUN] Preview complete. No tweet posted and no email sent.")
        return

    has_oauth2 = all(
        os.environ.get(k, "").strip()
        for k in ("X_CLIENT_ID", "X_CLIENT_SECRET", "X_REFRESH_TOKEN")
    )
    has_oauth1 = all(
        os.environ.get(k, "").strip()
        for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")
    )

    if has_oauth2 or has_oauth1:
        if not force and state.get("lastPostedDate") == today:
            print(f"[SKIP] Already posted to X for {today} (tweetId={state.get('lastTweetId')}). Use --force to override.")
            return
        if has_oauth2:
            res = post_via_x_oauth2(
                tweet_data, CARD_PNG, post_reply=post_reply, allow_unpersisted=allow_unpersisted
            )
            mode = "x_api_v2_oauth2"
        else:
            res = post_via_x_api(tweet_data, CARD_PNG, post_reply=post_reply)
            mode = "x_api_v2_oauth1"
        state.update({
            "lastPostedDate": today,
            "lastPostedUtc": now_iso,
            "lastAngle": tweet_data.get("angle"),
            "lastTweetId": res.get("tweetId"),
            "lastReplyId": res.get("replyId"),
            "lastMediaId": res.get("mediaId"),
            "mode": mode,
        })
        save_json(STATE_JSON, state)
        print(f"[POSTED] Published to @IronFloorQuant ({mode})! tweetId={res.get('tweetId')} replyId={res.get('replyId')}")
        return

    # Fallback: Email daily ready-to-post draft via Resend until X API keys are configured
    print("[DRY-RUN] X OAuth 2.0 secrets (X_CLIENT_ID / X_CLIENT_SECRET / X_REFRESH_TOKEN) not configured yet.")
    if send_email:
        if not force and state.get("lastEmailedDate") == today:
            print(f"[SKIP] Daily X draft email already sent for {today}.")
            return
        mail_res = send_fallback_email(tweet_data, dashboard_url)
        if mail_res:
            state.update({
                "lastEmailedDate": today,
                "lastEmailedUtc": now_iso,
                "lastAngle": tweet_data.get("angle"),
                "lastEmailId": mail_res.get("id"),
                "mode": "email_fallback",
            })
            save_json(STATE_JSON, state)
            print(f"[SENT] Fallback daily X draft email dispatched: {mail_res}")


if __name__ == "__main__":
    main()
