#!/usr/bin/env python3
"""
IronFloor Quant — X (Twitter) Daily 1200x675 Data Card Renderer & Brand Kit Generator.
Generates:
  - docs/cards/daily_card.png  (1200x675 high-contrast dark engineering X card)
  - docs/cards/daily_tweet.txt (ready-to-post English tweet copy)
  - assets/brand/ironfloor_avatar.png (800x800 X / YouTube profile logo)
  - assets/brand/ironfloor_banner.png (1500x500 X profile header banner)
"""

import json
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LATEST_JSON = os.path.join(ROOT, "docs", "data", "latest.json")
CARD_OUT = os.path.join(ROOT, "docs", "cards", "daily_card.png")
TWEET_OUT = os.path.join(ROOT, "docs", "cards", "daily_tweet.txt")
TWEET_JSON_OUT = os.path.join(ROOT, "docs", "cards", "daily_tweet.json")
AVATAR_OUT = os.path.join(ROOT, "assets", "brand", "ironfloor_avatar.png")
BANNER_OUT = os.path.join(ROOT, "assets", "brand", "ironfloor_banner.png")

DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "https://ironfloor-quant.pages.dev")


def load_font(size, bold=False, mono=False):
    candidates = []
    if mono:
        candidates += [
            "/System/Library/Fonts/Menlo.ttc",
            "/System/Library/Fonts/SFNSMono.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        ]
    if bold:
        candidates += [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
    else:
        candidates += [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def draw_rounded(draw, xy, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def select_best_tweet_angle(d):
    """Score 5 high-engagement Crypto Twitter hooks and pick the strongest for today."""
    px = d["market"]["price"]
    chg = d["market"]["chg24hPct"]
    st = d["stage"]
    sp = d["spotPlaybook"]
    rg = d["riskGate"]
    fng = rg["factors"].get("fngValue")
    fng_lbl = rg["factors"].get("fngLabel", "")
    rg_lvl = rg["level"]
    max_lev = rg["maxSafeLev"]
    h4 = d["leaderboard"].get("active4h") or {}
    val = d["valuation"]
    ch = d.get("challenge") or {}

    day_n = ch.get("dayNumber", 1)
    eq_usd = ch.get("equityUsd", 1000.0)
    ret_pct = ch.get("totalRetPct", 0.0)
    spot_pct = ch.get("spotAllocPct", sp["targetPct"])
    cash_usd = ch.get("cashUsd", 0.0)
    fees_usd = ch.get("totalFeesPaidUsd", 0.0)
    gh_url = ch.get(
        "githubLedgerUrl",
        "https://github.com/wangjianjun177-beep/ironfloor-quant/commits/main/data/challenge_ledger.json",
    )
    card_date = d.get("generatedAtUtc", d["dataThroughDate"])[:10]
    trades_today = [t for t in ch.get("trades", []) if t.get("date") == card_date]

    top_l = next((s for s in d["perpPlaybook"]["setups4h"] if s["side"] == "long"), None)
    top_s = next((s for s in d["perpPlaybook"]["setups4h"] if s["side"] == "short"), None)

    flip_dist = abs(sp["nearestFlip"].get("flipDistPct", 99.0))
    floor_dist = abs((px / sp["ironFloorPx"] - 1.0) * 100.0) if sp.get("ironFloorPx") else 99.0

    # Priority selector across 5 viral angles
    exp_x = ch.get("effectiveExposureX", round(spot_pct / 100.0, 2))
    exp_dir = "LONG" if exp_x > 0.02 else ("SHORT" if exp_x < -0.02 else "FLAT")
    op = ch.get("openPerp")
    pos_line = (
        f"Live {op['side'].upper()} {op['leverage']:.0f}x: SL ${op['stop']:,.0f} | TP ${op['tp1']:,.0f}"
        if op
        else f"Iron Floor: ${sp['ironFloorPx']:,.0f} | Flip: ${sp['nearestFlip']['flipPx']:,.0f}"
    )

    if day_n == 1 and op:
        angle = "CHALLENGE_LAUNCH_OR_EVENT"
        reason = "Day 1 High-Convexity Sprint launch with active leveraged swing position."
        tweet1 = (
            f"Day 1: $1K -> $1M BTC Sprint ({exp_x:.2f}x {exp_dir})\n\n"
            f"Spot {spot_pct:.0f}% + {op['leverage']:.0f}x {op['side'].upper()} @ ${op['entryPrice']:,.0f}\n"
            f"SL ${op['stop']:,.0f} | TP ${op['tp1']:,.0f} | Liq ${op['liqPrice']:,.0f}\n"
            f"F&G {fng} | Q1 | Eq ${eq_usd:,.2f} (fee -${fees_usd:.2f})\n\n"
            f"GitHub-timestamped. Live ledger in bio. (NFA) #BTC"
        )
    elif day_n == 1:
        angle = "CHALLENGE_LAUNCH_OR_EVENT"
        reason = "Day 1 launch of the public $1,000 -> $1,000,000 systematic BTC challenge."
        tweet1 = (
            f"Day 1: $1,000 -> $1,000,000 Public BTC Challenge\n\n"
            f"Zero hindsight. Every trade GitHub-timestamped with -0.4% real fees.\n\n"
            f"BTC ${px:,.0f} | F&G {fng} ({fng_lbl})\n"
            f"Spot: {spot_pct:.0f}% | Exposure: {exp_x:.2f}x {exp_dir}\n"
            f"Equity: ${eq_usd:,.2f} (fee -${fees_usd:.2f})\n\n"
            f"Live ledger in bio. (NFA) #Bitcoin #BTC"
        )
    elif trades_today and day_n > 1:
        t0 = trades_today[0]
        angle = "CHALLENGE_LAUNCH_OR_EVENT"
        reason = f"New challenge execution today: {t0['action']} @ ${t0['price']:,.0f}."
        tweet1 = (
            f"Day {day_n} ($1K -> $1M Sprint · {exp_x:.2f}x {exp_dir})\n"
            f"NEW TRADE: {t0['action']} @ ${t0['price']:,.0f}\n\n"
            f"Size: ${t0['sizeUsd']:,.0f} | Fee: -${t0['feeUsd']:.2f}\n"
            f"Eq: ${eq_usd:,.2f} ({ret_pct:+.2f}%) | BTC ${px:,.0f}\n"
            f"{pos_line}\n\n"
            f"GitHub-timestamped. Live ledger in bio. (NFA) #BTC"
        )
    elif fng is not None and (fng <= 20 or fng >= 80):
        mood = "EXTREME FEAR" if fng <= 20 else "EXTREME GREED"
        angle = "EXTREME_SENTIMENT"
        reason = f"Fear & Greed hit extreme reading ({fng}, {fng_lbl})."
        tweet1 = (
            f"Day {day_n} | $1K->$1M Sprint ({exp_x:.2f}x {exp_dir})\n"
            f"F&G = {fng} ({mood}). Panic outside. Rules inside.\n\n"
            f"BTC ${px:,.0f} ({chg:+.1f}%) | Power-Law {val['quintile']}\n"
            f"{pos_line}\n"
            f"Equity: ${eq_usd:,.2f} ({ret_pct:+.2f}%)\n\n"
            f"Live ledger in bio. (NFA) #Bitcoin #BTC"
        )
    elif abs(chg) >= 4.0 or rg_lvl != "NORMAL":
        angle = "BIG_MOVE_RISK_GATE"
        reason = f"High volatility or Risk Gate escalated ({chg:+.1f}% 24H, Risk Gate {rg_lvl})."
        tweet1 = (
            f"Day {day_n} | $1K->$1M BTC Challenge\n"
            f"RISK GATE: {rg_lvl} (Max Safe Lev {max_lev}x)\n\n"
            f"BTC ${px:,.0f} ({chg:+.1f}% 24H) | {st['code']}\n"
            f"Iron Floor: ${sp['ironFloorPx']:,.0f} | Flip: ${sp['nearestFlip']['flipPx']:,.0f}\n"
            f"Challenge Eq: ${eq_usd:,.2f} ({ret_pct:+.2f}%)\n\n"
            f"Don't guess leverage. Live ledger in bio. (NFA) #Bitcoin #BTC"
        )
    elif flip_dist <= 4.0 or floor_dist <= 5.0:
        angle = "TRIGGER_PROXIMITY"
        reason = f"Price near structural inflection (MA Flip dist {flip_dist:.1f}%, Iron Floor dist {floor_dist:.1f}%)."
        tweet1 = (
            f"Day {day_n} | $1K->$1M BTC Challenge\n"
            f"BTC ${px:,.0f} is right next to a major rule trigger.\n\n"
            f"Iron Floor (3Y HVN): ${sp['ironFloorPx']:,.0f}\n"
            f"Next MA{sp['nearestFlip']['len']} Flip: ${sp['nearestFlip']['flipPx']:,.0f} ({sp['nearestFlip']['flipDistPct']:+.1f}%)\n"
            f"Spot: {spot_pct:.0f}% | Eq: ${eq_usd:,.2f} ({ret_pct:+.2f}%)\n\n"
            f"Live ledger in bio. (NFA) #Bitcoin #BTC"
        )
    else:
        angle = "NET_OF_FEE_TRUTH"
        reason = "Default contrarian angle highlighting transparent -0.4% RT fee drag."
        net_s = f"{h4['netRet']*100:+.1f}%" if h4 else "N/A"
        drag_s = f"-{abs(h4.get('feeDrag', 0)*100):.1f}%" if h4 else "-0.4%/RT"
        s_line = f"4H Short: ${top_s['zoneLo']:,.0f}-${top_s['zoneHi']:,.0f}" if top_s else f"Reversal: ${sp['rightReversalPx']:,.0f}"
        tweet1 = (
            f"Day {day_n} | $1K->$1M BTC Challenge\n"
            f"Most signal pages hide fees. We audit -0.4%/RT daily.\n\n"
            f"Active 4H ({h4.get('days', 0)}D): Net {net_s} (drag {drag_s})\n"
            f"BTC ${px:,.0f} | Spot {spot_pct:.0f}% | {s_line}\n"
            f"Challenge Eq: ${eq_usd:,.2f} ({ret_pct:+.2f}%)\n\n"
            f"Live ledger in bio. (NFA) #Bitcoin #BTC"
        )

    # Hard cap <= 275 chars to guarantee X API acceptance
    if len(tweet1) > 275:
        tweet1 = tweet1[:272].rstrip() + "..."

    tweet2_reply = (
        f"Verify every trade & live level (GitHub-timestamped, -0.4% fees):\n"
        f"Dashboard: {DASHBOARD_URL}\n"
        f"Ledger: {gh_url}\n"
        f"For statistical research only. Not financial advice."
    )

    return {
        "date": card_date,
        "dayNumber": day_n,
        "angle": angle,
        "angleReason": reason,
        "tweet1": tweet1,
        "tweet2_reply": tweet2_reply,
        "imagePath": "docs/cards/daily_card.png",
        "charCount": len(tweet1),
    }


def render_daily_card(d):
    W, H = 1200, 675
    BG = (11, 15, 23)
    CARD = (17, 24, 39)
    CARD2 = (22, 31, 48)
    BORDER = (38, 52, 74)
    TEXT = (241, 245, 249)
    MUTED = (148, 163, 184)
    TEAL = (20, 184, 166)
    GREEN = (34, 197, 94)
    RED = (239, 68, 68)
    AMBER = (245, 158, 11)
    BLUE = (56, 189, 248)

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # Subtle top accent bar
    draw.rectangle([(0, 0), (W, 5)], fill=TEAL)

    # Subtle engineering grid dots
    for gx in range(36, W, 48):
        for gy in range(36, H, 48):
            draw.point((gx, gy), fill=(26, 35, 52))

    # Fonts
    f_brand = load_font(22, bold=True)
    f_tag = load_font(14, bold=True, mono=True)
    f_tag_sm = load_font(13, bold=True, mono=True)
    f_price = load_font(44, bold=True, mono=True)
    f_sec = load_font(15, bold=True, mono=True)
    f_lbl = load_font(15, bold=False)
    f_val = load_font(19, bold=True, mono=True)
    f_val_sm = load_font(14, bold=True, mono=True)
    f_small = load_font(13, bold=False)
    f_foot = load_font(13, bold=False, mono=True)

    ch = d.get("challenge") or {}
    day_n = ch.get("dayNumber", 1)
    eq_usd = ch.get("equityUsd", 1000.0)
    ret_pct = ch.get("totalRetPct", 0.0)
    exp_x = ch.get("effectiveExposureX", 0.6)
    exp_dir = "LONG" if exp_x > 0.02 else ("SHORT" if exp_x < -0.02 else "FLAT")

    # Header bar
    draw_rounded(draw, (32, 24, W - 32, 124), 14, CARD, BORDER, 1)
    draw_rounded(draw, (50, 42, 96, 88), 10, (15, 42, 56), TEAL, 2)
    draw.line([(61, 74), (85, 74)], fill=TEAL, width=4)
    draw.line([(61, 63), (73, 52), (85, 63)], fill=TEXT, width=3)

    draw.text((112, 40), "IRONFLOOR QUANT", font=f_brand, fill=TEXT)
    card_date = d.get("generatedAtUtc", d["dataThroughDate"])[:10]
    draw.text((112, 69), f"@IronFloorQuant · SPRINT DAY {day_n} ({exp_x:.2f}x) · {card_date}", font=f_tag_sm, fill=TEAL)

    # Live Price
    px = d["market"]["price"]
    chg = d["market"]["chg24hPct"]
    chg_col = GREEN if chg >= 0 else RED
    draw.text((545, 36), f"${px:,.0f}", font=f_price, fill=TEXT)
    draw.text((545, 86), f"24H {chg:+.2f}%   |   POWER-LAW: {d['valuation']['quintile']} ({d['valuation']['plPct']:.1f}%)", font=f_tag_sm, fill=chg_col)

    # Risk Gate Badge (Top Right)
    rg_lvl = d["riskGate"]["level"]
    rg_col = GREEN if rg_lvl == "NORMAL" else (AMBER if rg_lvl == "CAUTION" else RED)
    rg_bg = (16, 44, 34) if rg_lvl == "NORMAL" else ((50, 36, 14) if rg_lvl == "CAUTION" else (55, 18, 22))
    draw_rounded(draw, (935, 38, W - 48, 110), 10, rg_bg, rg_col, 2)
    draw.text((953, 48), f"RISK GATE: {rg_lvl}", font=f_tag, fill=rg_col)
    draw.text((953, 72), f"MAX SAFE LEV: {d['riskGate']['maxSafeLev']}x", font=f_val, fill=TEXT)

    # Challenge + Regime Banner Strip (dynamically spaced so zero overlap)
    st = d["stage"]
    st_col = TEAL if st["tone"] in ("value", "bull") else (AMBER if st["tone"] == "warn" else RED)
    draw_rounded(draw, (32, 138, W - 32, 180), 10, (19, 32, 48), st_col, 1)
    left_banner = f"DAY {day_n} | $1K->$1M SPRINT · EQ ${eq_usd:,.2f} ({ret_pct:+.2f}%) · {exp_x:.2f}x {exp_dir}"
    draw.text((50, 150), left_banner, font=f_tag, fill=st_col)
    right_banner = f"{st['code']}  |  F&G: {d['riskGate']['factors']['fngValue']}  |  VIX: {d['riskGate']['factors']['vix']}  |  Fund: {d['market']['fundingAnnPct']:+.1f}%"
    rb_box = draw.textbbox((0, 0), right_banner, font=f_tag_sm)
    rb_w = rb_box[2] - rb_box[0]
    draw.text((W - 50 - rb_w, 151), right_banner, font=f_tag_sm, fill=TEXT)

    # =====================================================
    # LEFT PANEL: SPOT & PERP EXACT ACTION LEVELS
    # =====================================================
    draw_rounded(draw, (32, 196, 615, 612), 14, CARD, BORDER, 1)
    draw.text((52, 212), "TODAY'S EXACT MODEL LEVELS (SPOT + PERP)", font=f_sec, fill=TEAL)

    # Spot Plan Box
    sp = d["spotPlaybook"]
    draw_rounded(draw, (48, 242, 599, 390), 10, CARD2, BORDER, 1)
    draw.text((64, 252), f"SPOT PLAYBOOK (HANDS-OFF)   —   TARGET ALLOCATION: {sp['targetPct']}%", font=f_tag, fill=BLUE)

    spot_rows = [
        ("Macro Iron Floor (3Y HVN)", f"${sp['ironFloorPx']:,.0f}", GREEN),
        ("4-Anchor Value Band", f"${sp['bottomZoneLo']:,.0f} – ${sp['bottomZoneHi']:,.0f}", TEAL),
        ("Right-Side Reversal", f"${sp['rightReversalPx']:,.0f}", TEXT),
        (f"Next-Day Flip (MA{sp['nearestFlip']['len']} ±1σ)", f"${sp['nearestFlip']['flipPx']:,.0f} ({sp['nearestFlip']['flipDistPct']:+.1f}%)", AMBER),
    ]
    ry = 280
    for lbl, val, col in spot_rows:
        draw.text((64, ry), lbl, font=f_lbl, fill=MUTED)
        draw.text((315, ry - 1), val, font=f_val_sm, fill=col)
        ry += 27

    # Perp Plan Box
    draw_rounded(draw, (48, 404, 599, 596), 10, CARD2, BORDER, 1)
    draw.text((64, 414), "ACTIVE 4H PERP SETUPS (NET OF 0.4% FEES + SLIPPAGE)", font=f_tag, fill=AMBER)

    setups = d["perpPlaybook"]["setups4h"][:2]
    sy = 442
    for s in setups:
        scol = GREEN if s["side"] == "long" else RED
        badge_bg = (16, 46, 36) if s["side"] == "long" else (55, 20, 24)
        draw_rounded(draw, (64, sy, 134, sy + 24), 5, badge_bg, scol, 1)
        draw.text((74, sy + 4), s["side"].upper(), font=f_tag, fill=scol)
        draw.text((146, sy + 3), f"{s['name']}  (Net R:R {s['netRR']}x | Max {s['safeLev']}x)", font=f_tag, fill=TEXT)
        draw.text(
            (64, sy + 30),
            f"Entry ${s['zoneLo']:,.0f}-${s['zoneHi']:,.0f} | Stop ${s['stop']:,.0f} | TP ${s['tp1']:,.0f}",
            font=f_val_sm,
            fill=scol,
        )
        sy += 64

    sat = d["perpPlaybook"]["satellite"]
    draw.text(
        (64, 570),
        f"8x 2-Gun Breakout: {sat['gun2Status']} (${sat['gun2TriggerPx']:,.0f})  |  Bear 4x Short: {sat['bearShortStatus']}",
        font=f_small,
        fill=MUTED,
    )

    # =====================================================
    # RIGHT PANEL: HANDS-OFF vs ACTIVE NET-OF-FEE LEDGER
    # =====================================================
    draw_rounded(draw, (633, 196, W - 32, 612), 14, CARD, BORDER, 1)
    draw.text((653, 212), "HANDS-OFF vs. ACTIVE LEDGER (NET OF REAL FEES)", font=f_sec, fill=TEAL)

    # OOS 2017-Present Comparison Cards
    strats = d["leaderboard"]["strategies"]
    bh = strats[0]
    spot_s = strats[1]
    opt_s = strats[4]

    # Visual comparison bars
    draw_rounded(draw, (649, 242, W - 48, 456), 10, CARD2, BORDER, 1)
    draw.text((665, 252), "2017–2026 STRICT OOS: MAX DRAWDOWN & SHARPE", font=f_tag, fill=BLUE)

    comp_rows = [
        ("Buy & Hold BTC", f"{bh['endMult']:.1f}x", f"CAGR {bh['cagrPct']}%", f"MaxDD {bh['mddPct']}%", RED, 0.84),
        ("Hands-Off Spot (Ens4+PL)", f"{spot_s['endMult']:.1f}x", f"CAGR {spot_s['cagrPct']}%", f"MaxDD {spot_s['mddPct']}%", GREEN, 0.55),
        ("6M Call Option (0 Liq)", f"{opt_s['endMult']:.1f}x", f"CAGR {opt_s['cagrPct']}%", f"MaxDD {opt_s['mddPct']}%", TEAL, 0.55),
    ]
    cy = 282
    for name, mult, cagr_s, dd_s, col, dd_bar in comp_rows:
        draw.text((665, cy), name, font=f_lbl, fill=TEXT)
        draw.text((925, cy), f"{mult}  |  {cagr_s}", font=f_tag, fill=col)
        # Drawdown bar
        bar_x, bar_y, bar_w = 665, cy + 25, 455
        draw_rounded(draw, (bar_x, bar_y, bar_x + bar_w, bar_y + 12), 4, (30, 41, 59))
        fill_w = int(bar_w * dd_bar)
        draw_rounded(draw, (bar_x, bar_y, bar_x + fill_w, bar_y + 12), 4, col)
        draw.text((bar_x + fill_w - 92 if fill_w > 110 else bar_x + fill_w + 8, bar_y - 1), dd_s, font=load_font(11, bold=True, mono=True), fill=BG if fill_w > 110 else col)
        cy += 54

    # Active 4H Friction Reality Check Box
    h4 = d["leaderboard"]["active4h"]
    draw_rounded(draw, (649, 470, W - 48, 596), 10, (32, 22, 28), AMBER, 1)
    draw.text((665, 481), "BRUTAL HONESTY: ACTIVE 4H FRICTION AUDIT (-0.4%/RT)", font=f_tag, fill=AMBER)
    if h4:
        net_col = GREEN if h4["netRet"] >= 0 else RED
        draw.text(
            (665, 508),
            f"Last {h4['days']}D ({h4['n']} Trades): Net {h4['netRet']*100:+.1f}% vs Gross {h4['grossRet']*100:+.1f}%",
            font=f_val_sm,
            fill=net_col,
        )
        draw.text(
            (665, 536),
            f"Win Rate: {h4['winRate']*100:.0f}%   |   Fee & Slippage Drag: -{abs(h4['feeDrag']*100):.1f}%   |   PF: {h4['pf']:.2f}",
            font=f_lbl,
            fill=TEXT,
        )
        draw.text(
            (665, 564),
            "Most 'signal' pages hide fees. We audit 0.4% round-trip friction daily.",
            font=f_small,
            fill=MUTED,
        )

    # Footer
    draw.text(
        (32, 632),
        f"X: @IronFloorQuant  ·  Systematic model output (NFA)  ·  Interactive playbook & alerts: {DASHBOARD_URL}",
        font=f_foot,
        fill=MUTED,
    )

    os.makedirs(os.path.dirname(CARD_OUT), exist_ok=True)
    img.save(CARD_OUT, "PNG", optimize=True)
    print(f"[OK] Saved daily X card: {CARD_OUT}")

    # Generate structured tweet JSON (link-free main tweet + reply link) and human-readable txt
    best = select_best_tweet_angle(d)
    os.makedirs(os.path.dirname(TWEET_JSON_OUT), exist_ok=True)
    with open(TWEET_JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(best, f, indent=2, ensure_ascii=False)
    print(f"[OK] Saved daily tweet JSON ({best['angle']}, {best['charCount']} chars): {TWEET_JSON_OUT}")

    txt_content = (
        f"[ANGLE: {best['angle']}] {best['angleReason']}\n"
        f"--- TWEET 1 ({best['charCount']} chars, NO LINK for max X reach) ---\n"
        f"{best['tweet1']}\n\n"
        f"--- OPTIONAL REPLY (put links in reply, not main tweet) ---\n"
        f"{best['tweet2_reply']}\n"
    )
    with open(TWEET_OUT, "w", encoding="utf-8") as f:
        f.write(txt_content)
    print(f"[OK] Saved daily tweet copy: {TWEET_OUT}")


def render_brand_assets():
    os.makedirs(os.path.dirname(AVATAR_OUT), exist_ok=True)
    BG = (11, 15, 23)
    TEAL = (20, 184, 166)
    TEXT = (241, 245, 249)
    MUTED = (148, 163, 184)
    BORDER = (38, 52, 74)

    # 1. Avatar 800x800
    av = Image.new("RGB", (800, 800), BG)
    d = ImageDraw.Draw(av)
    draw_rounded(d, (55, 55, 745, 745), 110, (17, 24, 39), TEAL, 8)
    # Geometric "Iron Floor" + Quantitative Step Line Emblem
    d.rectangle([(185, 515), (615, 555)], fill=TEAL)  # Solid iron floor beam
    d.line([(205, 455), (320, 345), (415, 415), (585, 225)], fill=TEXT, width=26, joint="curve")
    # Arrowhead
    d.polygon([(595, 212), (528, 228), (575, 280)], fill=TEAL)
    f_av = load_font(64, bold=True, mono=True)
    bbox = d.textbbox((0, 0), "IRONFLOOR", font=f_av)
    tw = bbox[2] - bbox[0]
    d.text(((800 - tw) // 2, 598), "IRONFLOOR", font=f_av, fill=TEXT)
    av.save(AVATAR_OUT, "PNG", optimize=True)

    # 2. X Header Banner 1500x500
    bn = Image.new("RGB", (1500, 500), BG)
    db = ImageDraw.Draw(bn)
    db.rectangle([(0, 0), (1500, 8)], fill=TEAL)
    for gx in range(40, 1500, 55):
        for gy in range(40, 500, 55):
            db.point((gx, gy), fill=(26, 36, 54))
    # Right geometric accent chart
    pts = [(980, 370), (1080, 320), (1160, 355), (1270, 230), (1360, 255), (1445, 130)]
    db.line(pts, fill=TEAL, width=6)
    db.line([(960, 395), (1450, 395)], fill=BORDER, width=4)
    db.line([(960, 388), (1450, 388)], fill=TEAL, width=2)
    for px_i, py_i in pts:
        db.ellipse([(px_i - 7, py_i - 7), (px_i + 7, py_i + 7)], fill=TEXT, outline=TEAL, width=2)

    # Left typography (shifted right of X avatar safe zone)
    db.text((160, 130), "IRONFLOOR QUANT", font=load_font(66, bold=True), fill=TEXT)
    db.text((162, 220), "Rule-Based BTC Spot & Perp Playbooks  |  Exact Trigger Levels", font=load_font(28, bold=False), fill=TEAL)
    db.text((162, 272), "14-Yr Bottom Anchors  ·  ±1σ Volatility Bands  ·  Net-of-Fee Ledgers", font=load_font(22, bold=False, mono=True), fill=MUTED)
    pill_txt = "ZERO HYPE  ·  TRANSPARENT MATH  ·  NFA"
    f_pill = load_font(18, bold=True, mono=True)
    pb = db.textbbox((0, 0), pill_txt, font=f_pill)
    pw = pb[2] - pb[0]
    draw_rounded(db, (162, 336, 162 + pw + 56, 392), 10, (17, 24, 39), TEAL, 2)
    db.text((190, 352), pill_txt, font=f_pill, fill=TEXT)
    bn.save(BANNER_OUT, "PNG", optimize=True)
    print(f"[OK] Saved brand assets: {AVATAR_OUT}, {BANNER_OUT}")


if __name__ == "__main__":
    with open(LATEST_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    render_daily_card(data)
    render_brand_assets()
