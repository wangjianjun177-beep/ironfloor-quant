#!/usr/bin/env python3
"""
IronFloor — BTC Cycle Thermometer 1200x675 X Card Renderer & Brand Kit Generator.
Designed for 1-second readability on mobile Crypto Twitter feeds:
  - Giant live BTC price + 5-color Cycle Thermometer gauge (0-100)
  - 3 Key Prices Today (Iron Floor / Reversal / Bull Line)
  - Compact $1K -> $1M Live Proof Card + Historical 1Y Win Rate
  - Plain-language, link-free daily tweet copy (<= 275 chars, NFA)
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


def get_zone_meta(pl_pct):
    """Map 0-100 strict OOS historical percentile to 5 plain-English thermometer zones."""
    GREEN = (34, 197, 94)
    TEAL = (20, 184, 166)
    BLUE = (56, 189, 248)
    AMBER = (245, 158, 11)
    RED = (239, 68, 68)
    if pl_pct < 20:
        return 0, "DEEP DISCOUNT", GREEN, (16, 44, 34), "Cheapest 1% in 14-Yr History" if pl_pct < 1.5 else f"Cheapest {max(1, round(pl_pct))}% in 14-Yr History"
    if pl_pct < 40:
        return 1, "VALUE ZONE", TEAL, (15, 42, 46), f"Bottom {round(pl_pct)}% of 14-Yr Cycle"
    if pl_pct < 60:
        return 2, "NEUTRAL", BLUE, (16, 36, 56), f"Near Fair Value ({round(pl_pct)}/100)"
    if pl_pct < 80:
        return 3, "WARM", AMBER, (50, 36, 14), f"Top {max(1, 100 - round(pl_pct))}% Expensive Zone"
    return 4, "OVERHEATED", RED, (55, 18, 22), f"Top {max(1, 100 - round(pl_pct))}% Historic Euphoria"


def get_q_stat(val):
    q_num = int(str(val.get("quintile", "Q1")).replace("Q", "") or 1)
    for item in val.get("quintileStats") or []:
        if item.get("q") == q_num:
            return item
    return None


def fmt_k(px):
    return f"${px / 1000.0:.1f}K" if px >= 1000 else f"${px:,.0f}"


def select_best_tweet_angle(d):
    """Plain-language retail-friendly tweet generator (strictly <= 275 chars, no links in tweet1)."""
    m = d["market"]
    px = m["price"]
    chg = m["chg24hPct"]
    dd_ath = m.get("ddFromAthPct", 0.0)
    sp = d["spotPlaybook"]
    rg = d["riskGate"]
    fng = rg["factors"].get("fngValue")
    fng_lbl = rg["factors"].get("fngLabel", "")
    val = d["valuation"]
    ch = d.get("challenge") or {}

    pl_pct = max(0.0, min(100.0, float(val.get("plPct", 50.0))))
    score_txt = "<1" if pl_pct < 1 else str(round(pl_pct))
    _, zone_name, _, _, hist_line = get_zone_meta(pl_pct)

    day_n = ch.get("dayNumber", 1)
    eq_usd = ch.get("equityUsd", 1000.0)
    ret_pct = ch.get("totalRetPct", 0.0)
    spot_pct = ch.get("spotAllocPct", 60.0)
    op = ch.get("openPerp")
    gh_url = ch.get(
        "githubLedgerUrl",
        "https://github.com/wangjianjun177-beep/ironfloor-quant/commits/main/data/challenge_ledger.json",
    )
    card_date = d.get("generatedAtUtc", d["dataThroughDate"])[:10]
    trades_today = [t for t in ch.get("trades", []) if t.get("date") == card_date]

    floor_px = sp["ironFloorPx"]
    rev_px = sp["rightReversalPx"]
    bull_px = sp["nearestFlip"]["flipPx"]
    floor_dist = abs((px / floor_px - 1.0) * 100.0) if floor_px else 99.0
    rev_dist = abs((px / rev_px - 1.0) * 100.0) if rev_px else 99.0
    bull_dist = abs((px / bull_px - 1.0) * 100.0) if bull_px else 99.0

    q_stat = get_q_stat(val)
    win_txt = f"{round(q_stat['win']*100)}%" if (q_stat and q_stat.get("win") is not None) else "N/A"
    med_txt = f"{round(q_stat['med']*100):+d}%" if (q_stat and q_stat.get("med") is not None) else "N/A"

    if op:
        pos_short = f"{spot_pct:.0f}% Spot + {op['leverage']:.0f}x {op['side'].upper()} (SL {fmt_k(op['stop'])} | TP {fmt_k(op['tp1'])})"
    else:
        pos_short = f"{spot_pct:.0f}% Spot | Cash ${ch.get('cashUsd', 0):,.0f}"

    if trades_today and day_n > 1:
        t0 = trades_today[0]
        angle = "CHALLENGE_TRADE"
        reason = f"New public challenge trade on Day {day_n}: {t0['action']} @ ${t0['price']:,.0f}."
        tweet1 = (
            f"BTC Thermometer: {zone_name} ({score_txt}/100)\n"
            f"Day {day_n} ($1K -> $1M) NEW TRADE: {t0['action']} @ ${t0['price']:,.0f}\n\n"
            f"Equity: ${eq_usd:,.2f} ({ret_pct:+.2f}%)\n"
            f"3 Key Prices: Floor {fmt_k(floor_px)} | Rev {fmt_k(rev_px)} | Bull {fmt_k(bull_px)}\n\n"
            f"Free chart & verified ledger in bio. (NFA) #Bitcoin #BTC"
        )
    elif pl_pct < 20 or pl_pct >= 80 or (fng is not None and (fng <= 20 or fng >= 80)):
        angle = "THERMOMETER_EXTREME"
        reason = f"BTC Thermometer in extreme zone ({zone_name}, {score_txt}/100) and F&G {fng} ({fng_lbl})."
        tweet1 = (
            f"BTC Thermometer: {zone_name} ({score_txt}/100)\n"
            f"BTC ${px:,.0f} ({dd_ath:.0f}% from ATH) | F&G: {fng} ({fng_lbl})\n\n"
            f"Hist. 1Y odds here: {win_txt} Up (median {med_txt})\n"
            f"Floor {fmt_k(floor_px)} | Rev {fmt_k(rev_px)} | Bull {fmt_k(bull_px)}\n"
            f"$1K->$1M Day {day_n}: ${eq_usd:,.2f} ({ret_pct:+.1f}%)\n\n"
            f"Free thermometer in bio. (NFA) #BTC"
        )
    elif min(floor_dist, rev_dist, bull_dist) <= 5.0:
        nearest = "Iron Floor" if floor_dist <= min(rev_dist, bull_dist) else ("Reversal Level" if rev_dist <= bull_dist else "Bull Market Line")
        n_px = floor_px if nearest == "Iron Floor" else (rev_px if nearest == "Reversal Level" else bull_px)
        angle = "KEY_PRICE_ALERT"
        reason = f"BTC is close to {nearest} ({fmt_k(n_px)})."
        tweet1 = (
            f"BTC ${px:,.0f} is testing the {nearest} ({fmt_k(n_px)})\n\n"
            f"Thermometer: {zone_name} ({score_txt}/100)\n"
            f"3 Key Prices: Floor {fmt_k(floor_px)} | Rev {fmt_k(rev_px)} | Bull {fmt_k(bull_px)}\n"
            f"$1K->$1M Day {day_n}: ${eq_usd:,.2f} ({ret_pct:+.1f}%)\n\n"
            f"Free BTC thermometer in bio. (NFA) #BTC"
        )
    else:
        angle = "DAILY_THERMOMETER"
        reason = "Clean daily 5-second BTC Thermometer & 3 Key Prices snapshot."
        tweet1 = (
            f"BTC Cycle Thermometer: {zone_name} ({score_txt}/100)\n"
            f"BTC ${px:,.0f} ({chg:+.1f}% 24h) | {hist_line}\n\n"
            f"Iron Floor: ${floor_px:,.0f} | Reversal: ${rev_px:,.0f} | Bull: ${bull_px:,.0f}\n"
            f"$1K->$1M Day {day_n}: ${eq_usd:,.2f} ({ret_pct:+.1f}%)\n"
            f"{pos_short}\n\n"
            f"Link in bio. (NFA) #Bitcoin #BTC"
        )

    if len(tweet1) > 275:
        tweet1 = tweet1[:272].rstrip() + "..."

    tweet2_reply = (
        f"Check the free 5-second BTC Cycle Thermometer & Pro Quant mode:\n"
        f"{DASHBOARD_URL}\n"
        f"Verified $1K->$1M ledger: {gh_url}\n"
        f"Historical data only. Not financial advice."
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
    BORDER = (38, 52, 74)
    TEXT = (241, 245, 249)
    MUTED = (148, 163, 184)
    TEAL = (20, 184, 166)
    GREEN = (34, 197, 94)
    BLUE = (56, 189, 248)
    AMBER = (245, 158, 11)
    RED = (239, 68, 68)
    WHITE = (255, 255, 255)

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # Top accent bar
    draw.rectangle([(0, 0), (W, 6)], fill=TEAL)

    # Subtle background grid dots
    for gx in range(40, W, 56):
        for gy in range(40, H, 56):
            draw.point((gx, gy), fill=(24, 33, 50))

    # Fonts (big, bold, mobile-first!)
    f_brand = load_font(26, bold=True)
    f_sub = load_font(15, bold=True, mono=True)
    f_price = load_font(54, bold=True, mono=True)
    f_zone = load_font(42, bold=True)
    f_score = load_font(24, bold=True, mono=True)
    f_leg = load_font(13, bold=True, mono=True)
    f_meta = load_font(19, bold=True)
    f_card_hd = load_font(16, bold=True, mono=True)
    f_row_lbl = load_font(21, bold=True)
    f_row_px = load_font(26, bold=True, mono=True)
    f_row_dist = load_font(17, bold=True, mono=True)
    f_big_eq = load_font(36, bold=True, mono=True)
    f_eq_ret = load_font(21, bold=True, mono=True)
    f_pos = load_font(18, bold=True)
    f_foot = load_font(14, bold=False, mono=True)

    m = d["market"]
    px = m["price"]
    chg = m["chg24hPct"]
    dd_ath = m.get("ddFromAthPct", 0.0)
    rg = d["riskGate"]
    fng = rg["factors"].get("fngValue")
    fng_lbl = rg["factors"].get("fngLabel", "")
    sp = d["spotPlaybook"]
    val = d["valuation"]
    ch = d.get("challenge") or {}

    pl_pct = max(0.0, min(100.0, float(val.get("plPct", 50.0))))
    score_disp = "<1" if pl_pct < 1 else str(round(pl_pct))
    z_idx, z_name, z_col, z_bg, hist_line = get_zone_meta(pl_pct)
    card_date = d.get("generatedAtUtc", d["dataThroughDate"])[:10]

    # =====================================================
    # 1. TOP HEADER BAR (y: 22..118)
    # =====================================================
    draw_rounded(draw, (32, 22, W - 32, 118), 16, CARD, BORDER, 1)
    draw_rounded(draw, (52, 42, 106, 96), 12, (15, 42, 56), TEAL, 2)
    draw.line([(65, 80), (93, 80)], fill=TEAL, width=5)
    draw.line([(65, 67), (79, 53), (93, 67)], fill=TEXT, width=4)

    draw.text((126, 36), "IRONFLOOR", font=f_brand, fill=TEXT)
    draw.text((126, 70), f"BTC CYCLE THERMOMETER  |  {card_date}", font=f_sub, fill=TEAL)

    # Giant BTC Price (right-aligned)
    px_str = f"${px:,.0f}"
    px_bb = draw.textbbox((0, 0), px_str, font=f_price)
    px_w = px_bb[2] - px_bb[0]
    chg_str = f"24H {chg:+.2f}%"
    chg_bb = draw.textbbox((0, 0), chg_str, font=f_sub)
    chg_w = chg_bb[2] - chg_bb[0]
    draw.text((W - 56 - px_w, 26), px_str, font=f_price, fill=TEXT)
    draw.text((W - 56 - chg_w, 90), chg_str, font=f_sub, fill=(GREEN if chg >= 0 else RED))

    # =====================================================
    # 2. CENTER HERO: 0-100 CYCLE THERMOMETER (y: 136..372)
    # =====================================================
    draw_rounded(draw, (32, 136, W - 32, 372), 18, CARD, z_col, 2)

    # Zone verdict big title (left) + Score pill (right)
    draw.text((64, 158), z_name, font=f_zone, fill=z_col)

    score_str = f"SCORE: {score_disp} / 100"
    sc_bb = draw.textbbox((0, 0), score_str, font=f_score)
    sc_w = sc_bb[2] - sc_bb[0]
    pill_x2 = W - 64
    pill_x1 = pill_x2 - sc_w - 44
    draw_rounded(draw, (pill_x1, 158, pill_x2, 210), 12, z_bg, z_col, 2)
    draw.text((pill_x1 + 22, 170), score_str, font=f_score, fill=TEXT)

    # 5-Segment Rounded Thermometer Bar
    bx1, bx2 = 64, W - 64
    by1, by2 = 246, 282
    bw = bx2 - bx1
    seg_colors = [
        (22, 163, 74),   # 0-20 Deep Discount
        (20, 184, 166),  # 20-40 Value
        (56, 189, 248),  # 40-60 Neutral
        (245, 158, 11),  # 60-80 Warm
        (239, 68, 68),   # 80-100 Overheated
    ]
    seg_labels = [
        "0-20 DEEP DISCOUNT",
        "20-40 VALUE",
        "40-60 NEUTRAL",
        "60-80 WARM",
        "80-100 OVERHEATED",
    ]
    gap = 6
    seg_w = (bw - gap * 4) / 5.0
    for i in range(5):
        sx1 = int(bx1 + i * (seg_w + gap))
        sx2 = int(sx1 + seg_w)
        draw_rounded(draw, (sx1, by1, sx2, by2), 10, seg_colors[i])
        # Zone label centered beneath segment
        lb = seg_labels[i]
        l_bb = draw.textbbox((0, 0), lb, font=f_leg)
        lw = l_bb[2] - l_bb[0]
        lx = sx1 + (seg_w - lw) / 2
        draw.text((lx, by2 + 11), lb, font=f_leg, fill=(TEXT if i == z_idx else MUTED))

    # Glowing Marker Pin at pl_pct
    pin_x = int(bx1 + max(0.02, min(0.98, pl_pct / 100.0)) * bw)
    pin_cy = (by1 + by2) // 2
    draw.ellipse([(pin_x - 21, pin_cy - 21), (pin_x + 21, pin_cy + 21)], fill=WHITE, outline=BG, width=6)
    draw.ellipse([(pin_x - 8, pin_cy - 8), (pin_x + 8, pin_cy + 8)], fill=z_col)

    # Floating NOW tag right above pin (clamped cleanly inside panel)
    now_str = f"NOW: {score_disp}"
    nw_bb = draw.textbbox((0, 0), now_str, font=f_leg)
    nw_w = nw_bb[2] - nw_bb[0]
    tx1 = max(bx1, min(bx2 - nw_w - 20, pin_x - (nw_w + 20) // 2))
    draw_rounded(draw, (tx1, 214, tx1 + nw_w + 20, 238), 8, WHITE)
    draw.text((tx1 + 10, 218), now_str, font=f_leg, fill=BG)

    # Single high-readability proof summary line
    summary = f"{hist_line}   |   {dd_ath:.0f}% from ATH   |   Fear & Greed: {fng} ({fng_lbl})"
    sum_bb = draw.textbbox((0, 0), summary, font=f_meta)
    sum_w = sum_bb[2] - sum_bb[0]
    draw.text(((W - sum_w) // 2, 326), summary, font=f_meta, fill=TEXT)

    # =====================================================
    # 3. BOTTOM 2-COLUMN CARDS (y: 390..616)
    # =====================================================
    # LEFT: 3 Key Prices Today
    lx1, lx2 = 32, 600
    draw_rounded(draw, (lx1, 390, lx2, 616), 16, CARD, BORDER, 1)
    draw.text((lx1 + 28, 412), "3 KEY BTC PRICES TODAY", font=f_card_hd, fill=TEAL)

    floor_px = sp["ironFloorPx"]
    rev_px = sp["rightReversalPx"]
    bull_px = sp["nearestFlip"]["flipPx"]
    rows = [
        ("Iron Floor", floor_px, GREEN),
        ("Reversal", rev_px, BLUE),
        ("Bull Line", bull_px, AMBER),
    ]
    ry = 456
    for lbl, rpx, rcol in rows:
        dist_pct = (rpx / px - 1.0) * 100.0
        # Color dot + label
        draw.ellipse([(lx1 + 28, ry + 7), (lx1 + 42, ry + 21)], fill=rcol)
        draw.text((lx1 + 54, ry), lbl, font=f_row_lbl, fill=TEXT)

        # Right-aligned % distance
        d_str = f"({dist_pct:+.1f}%)"
        d_bb = draw.textbbox((0, 0), d_str, font=f_row_dist)
        d_w = d_bb[2] - d_bb[0]
        draw.text((lx2 - 28 - d_w, ry + 5), d_str, font=f_row_dist, fill=MUTED)

        # Price right before %
        p_str = f"${rpx:,.0f}"
        p_bb = draw.textbbox((0, 0), p_str, font=f_row_px)
        p_w = p_bb[2] - p_bb[0]
        draw.text((lx2 - 28 - d_w - 16 - p_w, ry - 2), p_str, font=f_row_px, fill=rcol)
        ry += 50

    # RIGHT: $1K -> $1M Live Proof Card
    rx1, rx2 = 620, W - 32
    draw_rounded(draw, (rx1, 390, rx2, 616), 16, CARD, TEAL, 2)
    day_n = ch.get("dayNumber", 1)
    eq_usd = ch.get("equityUsd", 1000.0)
    ret_pct = ch.get("totalRetPct", 0.0)
    spot_pct = ch.get("spotAllocPct", 60.0)
    op = ch.get("openPerp")

    draw.text((rx1 + 28, 412), f"$1K -> $1M LIVE PROOF  (DAY {day_n})", font=f_card_hd, fill=TEAL)

    eq_str = f"${eq_usd:,.2f}"
    draw.text((rx1 + 28, 448), eq_str, font=f_big_eq, fill=TEXT)
    ret_str = f"{ret_pct:+.2f}%"
    ret_col = GREEN if ret_pct >= 0 else RED
    eq_bb = draw.textbbox((0, 0), eq_str, font=f_big_eq)
    draw.text((rx1 + 28 + (eq_bb[2] - eq_bb[0]) + 18, 460), ret_str, font=f_eq_ret, fill=ret_col)

    if op:
        pos_txt = f"Active: {spot_pct:.0f}% Spot + {op['leverage']:.0f}x {op['side'].upper()}   |   SL {fmt_k(op['stop'])}   |   TP {fmt_k(op['tp1'])}"
    else:
        pos_txt = f"Active: {spot_pct:.0f}% Spot   |   Cash: ${ch.get('cashUsd', 0):,.0f}"
    draw.text((rx1 + 28, 508), pos_txt, font=f_pos, fill=TEXT)

    # Bottom highlight bar: Historical 1Y Odds
    q_stat = get_q_stat(val)
    if q_stat and q_stat.get("win") is not None:
        win_p = round(q_stat["win"] * 100)
        med_p = round(q_stat["med"] * 100)
        odds_txt = f"Hist. 1Y: {win_p}% Up  |  Median {med_p:+d}%  (n={q_stat['n']})"
        draw_rounded(draw, (rx1 + 24, 550, rx2 - 24, 594), 10, (16, 44, 34) if win_p >= 60 else (36, 26, 24), GREEN if win_p >= 60 else AMBER, 1)
        od_bb = draw.textbbox((0, 0), odds_txt, font=f_sub)
        od_w = od_bb[2] - od_bb[0]
        od_h = od_bb[3] - od_bb[1]
        box_cx = (rx1 + rx2) // 2
        box_cy = (550 + 594) // 2
        draw.text((box_cx - od_w // 2, box_cy - od_h // 2 - 2), odds_txt, font=f_sub, fill=TEXT)

    # Footer
    foot_txt = f"@IronFloorQuant  |  Free BTC Thermometer & Verified Ledger: {DASHBOARD_URL.replace('https://', '')}  |  NFA"
    ft_bb = draw.textbbox((0, 0), foot_txt, font=f_foot)
    ft_w = ft_bb[2] - ft_bb[0]
    draw.text(((W - ft_w) // 2, 636), foot_txt, font=f_foot, fill=MUTED)

    os.makedirs(os.path.dirname(CARD_OUT), exist_ok=True)
    img.save(CARD_OUT, "PNG", optimize=True)
    print(f"[OK] Saved daily X card: {CARD_OUT}")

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
    d.rectangle([(185, 515), (615, 555)], fill=TEAL)
    d.line([(205, 455), (320, 345), (415, 415), (585, 225)], fill=TEXT, width=26, joint="curve")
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
    pts = [(980, 370), (1080, 320), (1160, 355), (1270, 230), (1360, 255), (1445, 130)]
    db.line(pts, fill=TEAL, width=6)
    db.line([(960, 395), (1450, 395)], fill=BORDER, width=4)
    db.line([(960, 388), (1450, 388)], fill=TEAL, width=2)
    for px_i, py_i in pts:
        db.ellipse([(px_i - 7, py_i - 7), (px_i + 7, py_i + 7)], fill=TEXT, outline=TEAL, width=2)

    db.text((160, 130), "IRONFLOOR", font=load_font(70, bold=True), fill=TEXT)
    db.text((162, 224), "BTC Cycle Thermometer  |  3 Key Prices  |  Public $1K->$1M Proof", font=load_font(26, bold=False), fill=TEAL)
    db.text((162, 276), "Simple 5-Second View  +  Full Pro Quant Mode  ·  Updated Every 4H", font=load_font(21, bold=False, mono=True), fill=MUTED)
    pill_txt = "ZERO HYPE  ·  TRANSPARENT DATA  ·  NFA"
    f_pill = load_font(18, bold=True, mono=True)
    pb = db.textbbox((0, 0), pill_txt, font=f_pill)
    pw = pb[2] - pb[0]
    draw_rounded(db, (162, 338, 162 + pw + 56, 394), 10, (17, 24, 39), TEAL, 2)
    db.text((190, 354), pill_txt, font=f_pill, fill=TEXT)
    bn.save(BANNER_OUT, "PNG", optimize=True)
    print(f"[OK] Saved brand assets: {AVATAR_OUT}, {BANNER_OUT}")


if __name__ == "__main__":
    with open(LATEST_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    render_daily_card(data)
    render_brand_assets()
