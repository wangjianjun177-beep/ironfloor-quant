#!/usr/bin/env python3
"""
IronFloor Quant — Threshold Email Alerter via Resend API (Free tier: 3,000 emails/mo).
Replaces Telegram completely. Sends email ONLY on objective events (zero spam):
  1. Ens4 MA Regime Flip (bull count changes)
  2. Risk Gate Escalation (upgrades to CAUTION or CIRCUIT BREAKER)
  3. OOS Power-Law Valuation Boundary Crossing (enters Q1 or Q5)
  4. Sunday Weekly Digest (UTC Sunday 00:00–02:00)

Environment Variables (GitHub Secrets):
  - RESEND_API_KEY
  - ALERT_FROM_EMAIL (e.g. alerts@yourdomain.com or onboarding@resend.dev for testing)
  - ALERT_TO_EMAILS  (comma-separated subscriber emails)
  - DASHBOARD_URL    (e.g. https://ironfloor-quant.pages.dev)
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LATEST_JSON = os.path.join(ROOT, "docs", "data", "latest.json")
STATE_JSON = os.path.join(ROOT, "data", "alert_state.json")


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def send_resend(api_key, from_email, to_list, subject, html_body):
    url = "https://api.resend.com/emails"
    payload = json.dumps({
        "from": from_email,
        "to": to_list,
        "subject": subject,
        "html": html_body,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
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
        print(f"[ERR] Resend API HTTP {e.code}: {err_body}", file=sys.stderr)
        raise


def build_email_html(d, triggers, dashboard_url):
    px = d["market"]["price"]
    sp = d["spotPlaybook"]
    rg = d["riskGate"]
    setups = d["perpPlaybook"]["setups4h"][:2]
    setup_rows = "".join(
        f"<tr><td style='padding:8px;border-bottom:1px solid #26344a;'><b>{s['side'].upper()}</b> · {s['name']}</td>"
        f"<td style='padding:8px;border-bottom:1px solid #26344a;'>${s['zoneLo']:,.0f}–${s['zoneHi']:,.0f}</td>"
        f"<td style='padding:8px;border-bottom:1px solid #26344a;'>${s['stop']:,.0f}</td>"
        f"<td style='padding:8px;border-bottom:1px solid #26344a;'>${s['tp1']:,.0f} (R:R {s['netRR']}x)</td></tr>"
        for s in setups
    )
    trig_html = "".join(f"<li style='margin:4px 0;'>{t}</li>" for t in triggers)
    return f"""
    <div style="font-family:Inter,Arial,sans-serif;background:#0b0f17;color:#f1f5f9;padding:24px;max-width:640px;margin:0 auto;border-radius:12px;">
      <div style="border-bottom:2px solid #14b8a6;padding-bottom:12px;margin-bottom:16px;">
        <div style="font-size:12px;color:#14b8a6;font-weight:700;letter-spacing:1px;">IRONFLOOR QUANT · OBJECTIVE RULE ALERT</div>
        <h2 style="margin:6px 0 0;color:#ffffff;">BTC ${px:,.0f} ({d['market']['chg24hPct']:+.2f}%) — {d['stage']['code']}</h2>
      </div>
      <div style="background:#111827;border:1px solid #26344a;border-radius:8px;padding:14px;margin-bottom:16px;">
        <div style="font-size:13px;color:#f59e0b;font-weight:700;margin-bottom:6px;">TRIGGERED EVENTS:</div>
        <ul style="margin:0;padding-left:18px;font-size:14px;">{trig_html}</ul>
      </div>
      <div style="background:#111827;border:1px solid #26344a;border-radius:8px;padding:14px;margin-bottom:16px;">
        <div style="font-size:13px;color:#38bdf8;font-weight:700;margin-bottom:8px;">SPOT PLAYBOOK (HANDS-OFF)</div>
        <p style="margin:4px 0;font-size:14px;">Target Spot Allocation: <b>{sp['targetPct']}%</b> | Ens4: {sp['ens4BullCount']}/4 | Power-Law: {d['valuation']['quintile']} ({d['valuation']['plPct']}%)</p>
        <p style="margin:4px 0;font-size:14px;">Macro Iron Floor: <b>${sp['ironFloorPx']:,.0f}</b> | Next MA Flip (MA{sp['nearestFlip']['len']}): <b>${sp['nearestFlip']['flipPx']:,.0f}</b></p>
      </div>
      <div style="background:#111827;border:1px solid #26344a;border-radius:8px;padding:14px;margin-bottom:16px;">
        <div style="font-size:13px;color:#14b8a6;font-weight:700;margin-bottom:8px;">TOP 4H PERP SETUPS (RISK GATE: {rg['level']} · MAX {rg['maxSafeLev']}x)</div>
        <table style="width:100%;border-collapse:collapse;font-size:13px;color:#e2e8f0;">
          <thead><tr style="color:#94a3b8;text-align:left;"><th style="padding:6px;">Setup</th><th style="padding:6px;">Entry Zone</th><th style="padding:6px;">Stop</th><th style="padding:6px;">Target</th></tr></thead>
          <tbody>{setup_rows}</tbody>
        </table>
      </div>
      <p style="text-align:center;margin:20px 0;">
        <a href="{dashboard_url}" style="background:#14b8a6;color:#0b0f17;text-decoration:none;padding:10px 22px;border-radius:8px;font-weight:700;font-size:14px;margin-right:8px;">Open Full Interactive Dashboard →</a>
        <a href="https://x.com/IronFloorQuant" style="border:1px solid #334866;color:#f1f5f9;text-decoration:none;padding:9px 16px;border-radius:8px;font-weight:700;font-size:13px;">𝕏 @IronFloorQuant</a>
      </p>
      <p style="font-size:11px;color:#64748b;border-top:1px solid #1e293b;padding-top:12px;">
        For informational and statistical research purposes only. Not financial advice. Systematic model output; past rule-based backtests do not guarantee future results.
      </p>
    </div>
    """


def main():
    d = load_json(LATEST_JSON, None)
    if not d:
        print("[ERR] latest.json not found")
        sys.exit(1)

    prev = load_json(STATE_JSON, {})
    now_utc = datetime.now(timezone.utc)
    today = now_utc.strftime("%Y-%m-%d")

    cur_ens4 = d["spotPlaybook"]["ens4BullCount"]
    cur_rg = d["riskGate"]["level"]
    cur_q = d["valuation"]["quintile"]

    triggers = []
    if prev.get("ens4BullCount") is not None and prev["ens4BullCount"] != cur_ens4:
        triggers.append(f"Ens4 Trend Regime Flip: {prev['ens4BullCount']}/4 → {cur_ens4}/4")
    if prev.get("riskGate") != cur_rg and cur_rg in ("CAUTION", "CIRCUIT BREAKER"):
        triggers.append(f"Risk Gate Escalated to {cur_rg} (Max Safe Leverage capped at {d['riskGate']['maxSafeLev']}x)")
    if prev.get("quintile") is not None and prev["quintile"] != cur_q and cur_q in ("Q1", "Q5"):
        triggers.append(f"OOS Power-Law Valuation entered {cur_q} ({d['valuation']['plPct']}%)")
    # Weekly Sunday Digest (UTC Sunday, once per date)
    if now_utc.weekday() == 6 and prev.get("lastWeeklyDate") != today:
        triggers.append("Sunday Weekly Playbook & Net-of-Fee Strategy Digest")

    force_mode = ("--force" in sys.argv) or (
        os.environ.get("FORCE_ALERT", "").strip().lower() in ("1", "true", "yes")
    )
    if force_mode and not triggers:
        triggers.append("Manual Test Alert (Force Mode)")

    new_state = {
        "ens4BullCount": cur_ens4,
        "riskGate": cur_rg,
        "quintile": cur_q,
        "lastCheckedUtc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lastWeeklyDate": today if (now_utc.weekday() == 6 and triggers) else prev.get("lastWeeklyDate"),
    }
    with open(STATE_JSON, "w", encoding="utf-8") as f:
        json.dump(new_state, f, indent=2)

    if not triggers:
        print("[OK] No threshold alert triggered. State synced silently (anti-spam).")
        return

    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    from_email = os.environ.get("ALERT_FROM_EMAIL", "").strip() or "IronFloor Quant <onboarding@resend.dev>"
    to_raw = os.environ.get("ALERT_TO_EMAILS", "").strip()
    to_list = [e.strip() for e in to_raw.split(",") if e.strip()]
    dashboard_url = os.environ.get("DASHBOARD_URL", "").strip() or "https://ironfloor-quant.pages.dev"

    subject = f"[IronFloor Quant] BTC ${d['market']['price']:,.0f} — {triggers[0]}"
    html = build_email_html(d, triggers, dashboard_url)

    if not api_key or not to_list:
        print(f"[DRY-RUN] Triggers detected ({len(triggers)}): {triggers}")
        print("[DRY-RUN] Set RESEND_API_KEY and ALERT_TO_EMAILS in GitHub Secrets to enable live sending.")
        return

    res = send_resend(api_key, from_email, to_list, subject, html)
    print(f"[SENT] Resend email dispatched to {len(to_list)} recipient(s):", res)


if __name__ == "__main__":
    main()
