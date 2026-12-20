#!/usr/bin/env python3
"""
IronFloor Quant — Live Free-API Data Fetcher & Systematic BTC Playbook Engine.
Zero external pip dependencies (Python 3.9+ stdlib only).
Outputs:
  - docs/data/latest.json
  - data/history_log.json (auto-appended daily public ledger)
  - docs/rss.xml
"""

import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_DAILY_PATH = os.path.join(ROOT, "data", "btc_daily_base.json")
MACRO_EVENTS_PATH = os.path.join(ROOT, "data", "macro_events.json")
HISTORY_LOG_PATH = os.path.join(ROOT, "data", "history_log.json")
CHALLENGE_LEDGER_PATH = os.path.join(ROOT, "data", "challenge_ledger.json")
OUT_LATEST_PATH = os.path.join(ROOT, "docs", "data", "latest.json")
OUT_RSS_PATH = os.path.join(ROOT, "docs", "rss.xml")

DAY_MS = 86_400_000
GENESIS_MS = int(datetime(2009, 1, 3, tzinfo=timezone.utc).timestamp() * 1000)


# =========================================================
# 1. MATH & INDICATOR HELPERS
# =========================================================
def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def avg(arr):
    return sum(arr) / len(arr) if arr else 0.0


def std(arr):
    if len(arr) < 2:
        return 0.0
    m = avg(arr)
    return math.sqrt(sum((x - m) ** 2 for x in arr) / len(arr))


def pctl(arr, q):
    if not arr:
        return 0.0
    s = sorted(arr)
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def pearson(a, b):
    if len(a) != len(b) or len(a) < 3:
        return 0.0
    ma, mb = avg(a), avg(b)
    sa, sb = std(a), std(b)
    if sa == 0 or sb == 0:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (len(a) * sa * sb)


def ranks(a):
    ord_idx = sorted(range(len(a)), key=lambda i: a[i])
    r = [0] * len(a)
    for k, idx in enumerate(ord_idx):
        r[idx] = k + 1
    return r


def spearman(a, b):
    return pearson(ranks(a), ranks(b)) if len(a) > 2 else 0.0


def sma(vals, L):
    n = len(vals)
    out = [None] * n
    s = 0.0
    for i in range(n):
        s += vals[i]
        if i >= L:
            s -= vals[i - L]
        if i >= L - 1:
            out[i] = s / L
    return out


def ema(vals, L):
    n = len(vals)
    out = [None] * n
    if n == 0:
        return out
    k = 2.0 / (L + 1.0)
    cur = vals[0]
    out[0] = cur
    for i in range(1, n):
        cur = vals[i] * k + cur * (1.0 - k)
        out[i] = cur
    return out


def rsi(vals, L=14):
    n = len(vals)
    out = [None] * n
    if n <= L:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, L + 1):
        d = vals[i] - vals[i - 1]
        if d >= 0:
            gains += d
        else:
            losses -= d
    ag, al = gains / L, losses / L
    out[L] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(L + 1, n):
        d = vals[i] - vals[i - 1]
        g = d if d > 0 else 0.0
        l = -d if d < 0 else 0.0
        ag = (ag * (L - 1) + g) / L
        al = (al * (L - 1) + l) / L
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def atr(bars, L=14):
    n = len(bars)
    out = [None] * n
    if n <= L:
        return out
    trs = [bars[0]["h"] - bars[0]["l"]]
    for i in range(1, n):
        b, prev_c = bars[i], bars[i - 1]["c"]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - prev_c), abs(b["l"] - prev_c)))
    cur = avg(trs[1 : L + 1])
    out[L] = cur
    for i in range(L + 1, n):
        cur = (cur * (L - 1) + trs[i]) / L
        out[i] = cur
    return out


def rolling_sigma(P, win=30):
    n = len(P)
    lr = [0.0] * n
    for i in range(1, n):
        lr[i] = math.log(P[i] / P[i - 1]) if P[i - 1] > 0 and P[i] > 0 else 0.0
    out = [0.03] * n
    s1, s2 = 0.0, 0.0
    for i in range(1, n):
        s1 += lr[i]
        s2 += lr[i] * lr[i]
        if i > win:
            s1 -= lr[i - win]
            s2 -= lr[i - win] * lr[i - win]
        if i >= win:
            mu = s1 / win
            v = max(0.0, s2 / win - mu * mu)
            out[i] = math.sqrt(v)
    return out


def ma_vol_band_series(P, L, sig30, k_sig=1.0):
    M = sma(P, L)
    st = [0] * len(P)
    cur = 0
    for i in range(len(P)):
        if M[i] is None:
            continue
        b = k_sig * sig30[i]
        if cur == 0:
            cur = 1 if P[i] > M[i] else -1
        elif cur == 1 and P[i] < M[i] * (1.0 - b):
            cur = -1
        elif cur == -1 and P[i] > M[i] * (1.0 + b):
            cur = 1
        st[i] = cur
    return M, st


def weekly_closes(d1):
    out = []
    cur_t = None
    cur_c = 0.0
    for b in d1:
        dt = datetime.fromtimestamp(b["t"] / 1000.0, tz=timezone.utc)
        wd = dt.weekday()  # Mon=0
        wk_t = b["t"] - wd * DAY_MS
        if cur_t != wk_t:
            if cur_t is not None:
                out.append(cur_c)
            cur_t = wk_t
            cur_c = b["c"]
        else:
            cur_c = b["c"]
    if cur_t is not None:
        out.append(cur_c)
    return out


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_call_px(S, K, T, r, sig):
    if T <= 1e-6:
        return max(0.0, S - K)
    rt = math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sig * sig) * T) / (sig * rt)
    d2 = d1 - sig * rt
    return S * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)


def next_quarterly_expiry(base_ms, min_days=150):
    target_dt = datetime.fromtimestamp((base_ms + min_days * DAY_MS) / 1000.0, tz=timezone.utc)
    y, m = target_dt.year, target_dt.month
    q_months = [3, 6, 9, 12]
    qm = next((q for q in q_months if q >= m), None)
    if qm is None:
        y += 1
        qm = 3

    def last_fri(yr, mo):
        if mo == 12:
            d = datetime(yr + 1, 1, 1, tzinfo=timezone.utc) - timedelta(days=1)
        else:
            d = datetime(yr, mo + 1, 1, tzinfo=timezone.utc) - timedelta(days=1)
        while d.weekday() != 4:
            d -= timedelta(days=1)
        return d

    exp = last_fri(y, qm)
    if (exp.timestamp() * 1000 - base_ms) / DAY_MS < 120:
        idx = q_months.index(qm)
        if idx == 3:
            y += 1
            qm = 3
        else:
            qm = q_months[idx + 1]
        exp = last_fri(y, qm)
    return {
        "date": exp.strftime("%Y-%m-%d"),
        "dte": round((exp.timestamp() * 1000 - base_ms) / DAY_MS),
    }


def fmt_date(ts_ms):
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")


# =========================================================
# 2. FREE LIVE PUBLIC API WATERFALL
# =========================================================
def fetch_json(url, timeout=8):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def stitch_daily(base_daily, live_daily):
    if not live_daily:
        return list(base_daily)
    m = {b["d"]: dict(b) for b in base_daily}
    last_emb = base_daily[-1]
    vol_scale = 1.0
    for b in live_daily:
        if b["d"] == last_emb["d"] and b.get("v", 0) > 0 and last_emb.get("v", 0) > 0:
            vol_scale = last_emb["v"] / b["v"]
            break
    for b in live_daily:
        k = b["d"]
        old = m.get(k)
        if old and old.get("v", 0) > 0:
            v_use = old["v"]
        elif b.get("v", 0) > 0:
            v_use = round(b["v"] * vol_scale, 3)
        else:
            v_use = last_emb.get("v", 0)
        dt = datetime.strptime(k, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        m[k] = {
            "d": k,
            "t": int(dt.timestamp() * 1000),
            "o": round(float(b["o"]), 2),
            "h": round(float(b["h"]), 2),
            "l": round(float(b["l"]), 2),
            "c": round(float(b["c"]), 2),
            "v": round(float(v_use), 3),
        }
    return sorted(m.values(), key=lambda x: x["t"])


def fetch_market_data(base_daily):
    now_ms = int(time.time() * 1000)

    # 1) OKX Public API (Spot 1D, Swap 4H/1H, Funding Rate)
    try:
        B = "https://www.okx.com/api/v5/"
        tk = fetch_json(B + "market/ticker?instId=BTC-USDT-SWAP")
        d1_raw = fetch_json(B + "market/candles?instId=BTC-USDT&bar=1D&limit=300")
        h4_raw = None
        h1_raw = None
        fr_raw = None
        try:
            h4_raw = fetch_json(B + "market/candles?instId=BTC-USDT-SWAP&bar=4H&limit=200")
        except Exception:
            pass
        try:
            h1_raw = fetch_json(B + "market/candles?instId=BTC-USDT-SWAP&bar=1H&limit=120")
        except Exception:
            pass
        try:
            fr_raw = fetch_json(B + "public/funding-rate?instId=BTC-USDT-SWAP")
        except Exception:
            pass

        if tk.get("code") == "0" and d1_raw.get("code") == "0" and len(d1_raw["data"]) > 30:
            def parse_okx(arr):
                res = []
                for k in reversed(arr):
                    ts = int(k[0])
                    vol_usd = float(k[7]) if len(k) > 7 and k[7] else float(k[5]) * float(k[4])
                    res.append({
                        "d": fmt_date(ts),
                        "t": ts,
                        "o": float(k[1]),
                        "h": float(k[2]),
                        "l": float(k[3]),
                        "c": float(k[4]),
                        "v": vol_usd / 1e9,
                    })
                return res

            d1 = stitch_daily(base_daily, parse_okx(d1_raw["data"]))
            c4h = parse_okx(h4_raw["data"]) if h4_raw and h4_raw.get("code") == "0" else None
            c1h = parse_okx(h1_raw["data"]) if h1_raw and h1_raw.get("code") == "0" else None
            funding = float(fr_raw["data"][0]["fundingRate"]) if fr_raw and fr_raw.get("code") == "0" and fr_raw["data"] else None
            price = float(tk["data"][0]["last"])
            open24h = float(tk["data"][0].get("open24h") or d1[-2]["c"])
            return {
                "source": "OKX Live Public API",
                "sourceType": "live",
                "updatedAt": int(tk["data"][0].get("ts") or now_ms),
                "price": price,
                "open24h": open24h,
                "funding": funding,
                "c1d": d1,
                "c4h": c4h,
                "c1h": c1h,
            }
    except Exception as e:
        print("OKX primary failed, falling back:", e, file=sys.stderr)

    # 2) Kraken Public API (100% US GitHub Actions friendly)
    try:
        kr_d1 = fetch_json("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440")
        kr_4h = None
        try:
            kr_4h = fetch_json("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=240")
        except Exception:
            pass
        key_d1 = [k for k in kr_d1["result"].keys() if k != "last"][0]
        rows_d1 = kr_d1["result"][key_d1]
        if len(rows_d1) > 30:
            def parse_kr(rows):
                return [
                    {
                        "d": fmt_date(int(r[0]) * 1000),
                        "t": int(r[0]) * 1000,
                        "o": float(r[1]),
                        "h": float(r[2]),
                        "l": float(r[3]),
                        "c": float(r[4]),
                        "v": (float(r[6]) * float(r[4])) / 1e9,
                    }
                    for r in rows
                ]
            d1 = stitch_daily(base_daily, parse_kr(rows_d1))
            c4h = None
            if kr_4h and not kr_4h.get("error"):
                key_4h = [k for k in kr_4h["result"].keys() if k != "last"][0]
                c4h = parse_kr(kr_4h["result"][key_4h][-200:])
            return {
                "source": "Kraken Live Public API",
                "sourceType": "live",
                "updatedAt": now_ms,
                "price": d1[-1]["c"],
                "open24h": d1[-2]["c"],
                "funding": None,
                "c1d": d1,
                "c4h": c4h,
                "c1h": None,
            }
    except Exception as e:
        print("Kraken fallback failed:", e, file=sys.stderr)

    # 3) Coinbase Exchange API
    try:
        cb = fetch_json("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400")
        if isinstance(cb, list) and len(cb) > 30:
            live = [
                {
                    "d": fmt_date(int(r[0]) * 1000),
                    "t": int(r[0]) * 1000,
                    "l": float(r[1]),
                    "h": float(r[2]),
                    "o": float(r[3]),
                    "c": float(r[4]),
                    "v": (float(r[5]) * float(r[4])) / 1e9,
                }
                for r in reversed(cb)
            ]
            d1 = stitch_daily(base_daily, live)
            return {
                "source": "Coinbase Live Public API",
                "sourceType": "partial",
                "updatedAt": now_ms,
                "price": d1[-1]["c"],
                "open24h": d1[-2]["c"],
                "funding": None,
                "c1d": d1,
                "c4h": None,
                "c1h": None,
            }
    except Exception as e:
        print("Coinbase fallback failed:", e, file=sys.stderr)

    # Offline fallback
    return {
        "source": f"Offline Base (through {base_daily[-1]['d']})",
        "sourceType": "offline",
        "updatedAt": base_daily[-1]["t"],
        "price": base_daily[-1]["c"],
        "open24h": base_daily[-2]["c"],
        "funding": None,
        "c1d": list(base_daily),
        "c4h": None,
        "c1h": None,
    }


def fetch_macro_and_sentiment():
    res = {
        "vix": None,
        "vixChgPct": None,
        "ndx": None,
        "ndxChgPct": None,
        "fngValue": None,
        "fngLabel": None,
        "polymarket": [],
    }
    # Yahoo VIX
    try:
        j = fetch_json("https://query1.finance.yahoo.com/v8/finance/chart/%5EVIX?range=5d&interval=1d")
        closes = [c for c in j["chart"]["result"][0]["indicators"]["quote"][0]["close"] if c is not None]
        if len(closes) >= 2:
            res["vix"] = round(closes[-1], 2)
            res["vixChgPct"] = round((closes[-1] / closes[-2] - 1.0) * 100.0, 2)
    except Exception:
        pass

    # Yahoo NDX
    try:
        j = fetch_json("https://query1.finance.yahoo.com/v8/finance/chart/%5ENDX?range=5d&interval=1d")
        closes = [c for c in j["chart"]["result"][0]["indicators"]["quote"][0]["close"] if c is not None]
        if len(closes) >= 2:
            res["ndx"] = round(closes[-1], 2)
            res["ndxChgPct"] = round((closes[-1] / closes[-2] - 1.0) * 100.0, 2)
    except Exception:
        pass

    # Fear & Greed
    try:
        j = fetch_json("https://api.alternative.me/fng/?limit=1")
        if j.get("data"):
            res["fngValue"] = int(j["data"][0]["value"])
            res["fngLabel"] = j["data"][0]["value_classification"]
    except Exception:
        pass

    # Polymarket BTC Active Markets
    try:
        j = fetch_json("https://gamma-api.polymarket.com/events?limit=8&active=true&closed=false&tag_slug=bitcoin")
        pms = []
        for ev in j:
            title = ev.get("title", "")
            if not any(k in title.lower() for k in ["bitcoin", "btc"]):
                continue
            markets = ev.get("markets") or []
            best_m = None
            best_vol = -1.0
            for mk in markets:
                vol = float(mk.get("volumeNum") or mk.get("volume") or 0)
                if vol > best_vol and mk.get("outcomePrices"):
                    best_vol = vol
                    best_m = mk
            if best_m:
                try:
                    op = json.loads(best_m["outcomePrices"]) if isinstance(best_m["outcomePrices"], str) else best_m["outcomePrices"]
                    yes_prob = round(float(op[0]) * 100.0, 1)
                except Exception:
                    yes_prob = None
                if yes_prob is not None and best_vol > 5000:
                    pms.append({
                        "question": best_m.get("question") or title,
                        "yesPct": yes_prob,
                        "volumeUsd": round(best_vol),
                        "slug": ev.get("slug", ""),
                    })
        res["polymarket"] = sorted(pms, key=lambda x: x["volumeUsd"], reverse=True)[:4]
    except Exception:
        pass

    return res


# =========================================================
# 3. BACKTEST & STRATEGY ENGINES (V4.1 EXACT FIDELITY)
# =========================================================
def backtest_weights(P, w, sa, sb, fee_one_way=0.002, cash_rf=0.0):
    curve = [1.0]
    rf_d = cash_rf / 365.0
    eq, pk, mdd, turns, exp_sum = 1.0, 1.0, 0.0, 0.0, 0.0
    prev_w = w[sa]
    ex_rets = []
    for i in range(sa, sb):
        dw = abs(w[i] - prev_w)
        turns += dw
        exp_sum += w[i]
        r = w[i] * (P[i + 1] / P[i] - 1.0) + (1.0 - w[i]) * rf_d - dw * fee_one_way
        eq *= 1.0 + r
        curve.append(eq)
        ex_rets.append(r - rf_d)
        if eq > pk:
            pk = eq
        if eq / pk - 1.0 < mdd:
            mdd = eq / pk - 1.0
        prev_w = w[i]
    yrs = max(0.1, (sb - sa) / 365.0)
    cagr = (eq ** (1.0 / yrs)) - 1.0
    sd = std(ex_rets)
    sharpe = (avg(ex_rets) / sd) * math.sqrt(365.0) if sd > 0 else 0.0
    calmar = cagr / abs(mdd) if mdd < 0 else 0.0
    return {
        "end": round(eq, 3),
        "totalRet": round(eq - 1.0, 4),
        "cagr": round(cagr, 4),
        "mdd": round(mdd, 4),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
        "avgExp": round(exp_sum / max(1, sb - sa), 3),
        "turnYr": round(turns / yrs, 2),
        "curve": curve,
    }


def compute_regime(bars):
    if not bars or len(bars) < 55:
        return None
    c = [b["c"] for b in bars]
    e20 = ema(c, 20)
    e50 = ema(c, 50)
    at = atr(bars, 14)
    rs = rsi(c, 14)
    L = len(c) - 1
    last_c = c[L]
    last_atr = at[L] or last_c * 0.02

    n = 14
    tr = pdm = mdm = pdi = mdi = 0.0
    adx = None
    dxs = []
    for i in range(1, len(bars)):
        up = bars[i]["h"] - bars[i - 1]["h"]
        dn = bars[i - 1]["l"] - bars[i]["l"]
        p = up if up > dn and up > 0 else 0.0
        m = dn if dn > up and dn > 0 else 0.0
        t = max(
            bars[i]["h"] - bars[i]["l"],
            abs(bars[i]["h"] - bars[i - 1]["c"]),
            abs(bars[i]["l"] - bars[i - 1]["c"]),
        )
        if i <= n:
            tr += t
            pdm += p
            mdm += m
            if i < n:
                continue
        else:
            tr = tr - tr / n + t
            pdm = pdm - pdm / n + p
            mdm = mdm - mdm / n + m
        pdi = 100.0 * pdm / tr if tr else 0.0
        mdi = 100.0 * mdm / tr if tr else 0.0
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0
        if adx is None:
            dxs.append(dx)
            if len(dxs) == n:
                adx = avg(dxs)
        else:
            adx = (adx * (n - 1) + dx) / n

    votes = (1 if pdi > mdi else -1) + (1 if e20[L] > e50[L] else -1) + (1 if last_c > e50[L] else -1)
    adx_val = adx if adx is not None else 18.0
    if adx_val >= 24 and abs(votes) == 3:
        rtype = "up" if votes > 0 else "down"
    else:
        rtype = "range"
    if rtype == "up":
        label = "Trending Up"
    elif rtype == "down":
        label = "Trending Down"
    elif votes >= 2:
        label = "Range (Bullish Tilt)"
    elif votes <= -2:
        label = "Range (Bearish Tilt)"
    else:
        label = "Choppy Range"
    return {
        "type": rtype,
        "label": label,
        "adx": round(adx_val, 1),
        "close": round(last_c, 2),
        "atr": round(last_atr, 2),
        "atrPct": round(last_atr / last_c, 4),
        "rsi": round(rs[L] or 50.0, 1),
        "ema20": round(e20[L], 2),
        "ema50": round(e50[L], 2),
    }


def run_4h_friction_audit(bars4h):
    if not bars4h or len(bars4h) < 70:
        return None
    c = [b["c"] for b in bars4h]
    e20 = ema(c, 20)
    e50 = ema(c, 50)
    at = atr(bars4h, 14)
    fee_rt = 0.004  # 0.1% x 2 taker + 0.2% slippage = 0.4% round-trip
    pos = 0
    entry = 0.0
    stop = 0.0
    trades = []
    for i in range(52, len(bars4h)):
        b = bars4h[i]
        sig = 1 if e20[i - 1] > e50[i - 1] else -1
        if pos != 0:
            hit_stop = (b["l"] <= stop) if pos == 1 else (b["h"] >= stop)
            if hit_stop or sig != pos:
                exit_px = stop if hit_stop else b["o"]
                gross = (exit_px / entry - 1.0) if pos == 1 else (entry / exit_px - 1.0)
                trades.append({"gross": gross, "net": gross - fee_rt})
                pos = 0
        if pos == 0 and at[i - 1]:
            pos = sig
            entry = b["o"]
            stop = entry - 1.5 * at[i - 1] if pos == 1 else entry + 1.5 * at[i - 1]
    days = round((bars4h[-1]["t"] - bars4h[52]["t"]) / DAY_MS)
    if not trades:
        return {"n": 0, "days": days, "winRate": 0.0, "grossRet": 0.0, "netRet": 0.0, "feeDrag": 0.0, "pf": 0.0}
    wins = [t for t in trades if t["net"] > 0]
    losses = [t for t in trades if t["net"] <= 0]
    gain_sum = sum(t["net"] for t in wins)
    loss_sum = abs(sum(t["net"] for t in losses))
    gross_ret = sum(t["gross"] for t in trades)
    net_ret = sum(t["net"] for t in trades)
    return {
        "n": len(trades),
        "days": days,
        "winRate": round(len(wins) / len(trades), 4),
        "grossRet": round(gross_ret, 4),
        "netRet": round(net_ret, 4),
        "feeDrag": round(gross_ret - net_ret, 4),
        "pf": round(gain_sum / loss_sum, 2) if loss_sum > 0 else (9.9 if gain_sum > 0 else 0.0),
    }


def pivots(bars, k=3):
    hi, lo = [], []
    for i in range(k, len(bars) - k):
        is_h, is_l = True, True
        for j in range(i - k, i + k + 1):
            if j == i:
                continue
            if bars[j]["h"] > bars[i]["h"]:
                is_h = False
            if bars[j]["l"] < bars[i]["l"]:
                is_l = False
        if is_h:
            hi.append(bars[i]["h"])
        if is_l:
            lo.append(bars[i]["l"])
    return hi, lo


def build_structure_setups(px, c4h, rg4h, trend_dir, risk_level, max_lev):
    if not c4h or not rg4h:
        return []
    a4 = rg4h["atr"] or px * 0.018
    recent = c4h[-42:]
    hi = max(b["h"] for b in recent)
    lo = min(b["l"] for b in recent)
    pv_hi, pv_lo = pivots(c4h[-120:], 3)
    friction = 0.004
    setups = []

    def add(side, name, z0, z1, stop, tp1, trig):
        entry = (z0 + z1) / 2.0
        risk = abs(entry - stop)
        is_long = side == "long"
        if risk <= 0:
            return
        if is_long and (stop >= z0 or tp1 <= entry):
            return
        if not is_long and (stop <= z1 or tp1 >= entry):
            return
        raw_stop = risk / entry
        eff_stop = raw_stop + friction
        net_tp = abs(tp1 - entry) / entry - friction
        net_rr = net_tp / eff_stop if eff_stop > 0 else 0.0
        if net_rr < 0.75:
            return
        dist_pct = (entry - px) / px
        exec_status = "Near Live Price" if abs(dist_pct) <= 0.015 else "Limit Order Zone"
        if trend_dir == "both":
            align = "Neutral Macro"
        elif trend_dir == side:
            align = "With-Trend"
        else:
            align = "Counter-Trend (Half Size)"
        safe_lev_setup = clamp(int(1.0 / (1.5 * raw_stop + 0.005)), 1, max_lev)
        if align.startswith("Counter"):
            safe_lev_setup = max(1, safe_lev_setup // 2)
        setups.append({
            "id": ("L" if is_long else "S") + str(len(setups) + 1),
            "side": side,
            "name": name,
            "zoneLo": round(min(z0, z1), 0),
            "zoneHi": round(max(z0, z1), 0),
            "entry": round(entry, 0),
            "stop": round(stop, 0),
            "tp1": round(tp1, 0),
            "stopPct": round(raw_stop * 100.0, 2),
            "tpPct": round(abs(tp1 - entry) / entry * 100.0, 2),
            "netRR": round(net_rr, 2),
            "distPct": round(dist_pct * 100.0, 2),
            "execStatus": exec_status,
            "align": align,
            "safeLev": safe_lev_setup,
            "triggerRule": trig,
        })

    sup_c = [v for v in pv_lo if px - 3 * a4 < v < px]
    sup = max(sup_c) if sup_c else max(lo, px - 1.2 * a4)
    add(
        "long",
        "4H Structural Support Dip",
        sup - 0.25 * a4,
        sup + 0.25 * a4,
        sup - 1.25 * a4,
        max(px + 1.5 * a4, (hi + lo) / 2.0),
        f"Enter on 4H stabilization inside ${sup - 0.25*a4:,.0f}–${sup + 0.25*a4:,.0f}" + (" (Circuit Breaker: caution)" if risk_level == "circuit" else ""),
    )

    res_c = [v for v in pv_hi if px < v < px + 3 * a4]
    res = min(res_c) if res_c else min(hi, px + 1.2 * a4)
    add(
        "short",
        "4H Structural Resistance Fade",
        res - 0.25 * a4,
        res + 0.25 * a4,
        res + 1.25 * a4,
        min(px - 1.5 * a4, (hi + lo) / 2.0),
        f"Enter on 4H rejection inside ${res - 0.25*a4:,.0f}–${res + 0.25*a4:,.0f}",
    )

    add(
        "short",
        "7-Day Range Breakdown",
        lo - 0.35 * a4,
        lo - 0.10 * a4,
        lo + 1.15 * a4,
        lo - 2.2 * a4,
        f"Enter after clean 4H close below 7D low (${lo:,.0f})",
    )

    add(
        "long",
        "7-Day Range Breakout",
        hi + 0.10 * a4,
        hi + 0.35 * a4,
        hi - 1.15 * a4,
        hi + 2.2 * a4,
        f"Enter after clean 4H close above 7D high (${hi:,.0f})",
    )

    return sorted(setups, key=lambda x: x["netRR"], reverse=True)


def compute_volume_price_low_entry(d1, T, P, zone_lo, zone_hi):
    n = len(d1)
    px_now = P[-1]
    vols = [b.get("v", 0.0) for b in d1]
    v20 = sma(vols, 20)
    cur_vol = vols[-1]
    cur_v20 = v20[-1] or 1.0
    cur_vol_ratio = cur_vol / cur_v20 if cur_v20 > 0 else 1.0

    # 3-year Volume Profile ($1,000 bins)
    vp_start = max(0, n - 1095)
    bins = {}
    for i in range(vp_start, n):
        b = d1[i]
        vol = b.get("v", 0.0)
        if vol <= 0:
            continue
        lo_b = int(b["l"] // 1000) * 1000
        hi_b = int(b["h"] // 1000) * 1000
        cnt = max(1, (hi_b - lo_b) // 1000 + 1)
        per = vol / cnt
        for p_bin in range(lo_b, hi_b + 1, 1000):
            bins[p_bin] = bins.get(p_bin, 0.0) + per

    search_lo = int((zone_lo * 0.85) // 1000) * 1000
    search_hi = int(math.ceil((zone_hi * 1.15) / 1000.0)) * 1000
    best_bin = round(((zone_lo + zone_hi) / 2.0) / 1000.0) * 1000
    best_vol = 0.0
    for p_bin, v_sum in bins.items():
        if search_lo <= p_bin <= search_hi and v_sum > best_vol:
            best_vol = v_sum
            best_bin = p_bin
    hvn_px = best_bin + 500

    climax = None
    for i in range(max(20, n - 90), n):
        vr = vols[i] / v20[i - 1] if (v20[i - 1] and v20[i - 1] > 0) else 1.0
        if vr >= 1.8 and (climax is None or d1[i]["l"] < climax["low"]):
            b = d1[i]
            wick = (min(b["o"], b["c"]) - b["l"]) / max(1.0, b["h"] - b["l"])
            climax = {"d": T[i], "idx": i, "low": b["l"], "close": b["c"], "vol": vols[i], "vr": round(vr, 2), "wick": round(wick, 2)}
    if climax is None:
        min_i = min(range(max(0, n - 90), n), key=lambda i: d1[i]["l"])
        climax = {"d": T[min_i], "idx": min_i, "low": d1[min_i]["l"], "close": d1[min_i]["c"], "vol": vols[min_i], "vr": 1.0, "wick": 0.2}

    exact_low_buy = round(hvn_px * 0.65 + climax["low"] * 0.35)
    exact_low_stop = round(climax["low"] * 0.98)
    e20_arr = ema(P, 20)
    cur_e20 = e20_arr[-1] or px_now
    post_high = max((d1[i]["h"] for i in range(climax["idx"] + 1, n)), default=0.0)
    vp_right_buy = round(max(post_high, cur_e20) if post_high > 0 else cur_e20)

    days_after = (n - 1) - climax["idx"]
    vp_state = "Normal Volume Regime"
    vp_cls = "neutral"
    vp_desc = f"Current daily volume is {cur_vol_ratio:.2f}x the 20D average."
    if cur_vol_ratio >= 1.8 and P[-1] < P[-2]:
        vp_state = "Capitulation Spike — Do Not Catch Knife"
        vp_cls = "bear"
        vp_desc = f"Volume surged to {cur_vol_ratio:.1f}x 20D average on a red candle. Wait for selling pressure to exhaust."
    elif 0 < days_after <= 30 and cur_vol_ratio <= 0.85 and px_now > climax["low"]:
        vp_state = "Volume Dry-Up Above Climax Low"
        vp_cls = "bull"
        vp_desc = f"After the {climax['d']} panic low (${climax['low']:,.0f}), volume shrank to {cur_vol_ratio:.2f}x avg — sellers exhausted."
    elif px_now >= vp_right_buy and cur_vol_ratio >= 1.15:
        vp_state = "High-Volume Reversal Breakout"
        vp_cls = "bull"
        vp_desc = f"Reclaimed ${vp_right_buy:,.0f} on {cur_vol_ratio:.2f}x average volume — right-side reversal confirmed."

    return {
        "hvnPx": round(hvn_px),
        "hvnVolB": round(best_vol, 1),
        "climax": climax,
        "exactLowBuy": exact_low_buy,
        "exactLowStop": exact_low_stop,
        "vpRightBuy": vp_right_buy,
        "curVolB": round(cur_vol, 2),
        "curVolRatio": round(cur_vol_ratio, 2),
        "vpState": vp_state,
        "vpCls": vp_cls,
        "vpDesc": vp_desc,
    }


def fit_historical_bottoms(d1, T, ts, P, ma200_arr, fit_up_to, x_log):
    n = len(d1)
    wma200_d = sma(P, 1400)
    cyc_defs = [
        ("Cycle 1 (2013–15)", "2013-11-01", "2014-01-01", "2014-06-01", "2015-10-01", False),
        ("Cycle 2 (2017–18)", "2017-11-01", "2018-01-15", "2018-06-01", "2019-03-01", False),
        ("Cycle 3 (2021–22)", "2021-01-01", "2021-12-01", "2022-05-01", "2023-02-01", False),
        ("Current (2025–Now)", "2024-10-01", "2026-01-01", "2026-01-01", "2099-01-01", True),
    ]
    hist_cycles = []
    for name, ps, pe, bs, be, is_cur in cyc_defs:
        pk_i, pk_h, bt_i, bt_l = -1, -1.0, -1, float("inf")
        for i in range(n):
            if ps <= T[i] <= pe and d1[i]["h"] > pk_h:
                pk_h, pk_i = d1[i]["h"], i
            if bs <= T[i] <= be and d1[i]["l"] < bt_l:
                bt_l, bt_i = d1[i]["l"], i
        if pk_i < 0 or bt_i < 0:
            continue
        dur = round((ts[bt_i] - ts[pk_i]) / DAY_MS)
        dd = bt_l / pk_h - 1.0
        mayer_l = bt_l / ma200_arr[bt_i] if ma200_arr[bt_i] else None
        w_ratio = bt_l / wma200_d[bt_i] if wma200_d[bt_i] else None
        a_f, b_f = fit_up_to(max(400, bt_i))
        fair = 10 ** (a_f + b_f * x_log[bt_i])
        hist_cycles.append({
            "name": name,
            "isCur": is_cur,
            "pkD": T[pk_i],
            "pkPx": round(pk_h, 0),
            "btD": T[bt_i],
            "btPx": round(bt_l, 0),
            "dur": dur,
            "dd": round(dd, 4),
            "mayerL": round(mayer_l, 3) if mayer_l else None,
            "wRatio": round(w_ratio, 3) if w_ratio else None,
            "plRatio": round(bt_l / fair, 3),
        })

    past = [c for c in hist_cycles if not c["isCur"]]
    cur_c = next((c for c in hist_cycles if c["isCur"]), hist_cycles[-1])
    avg_dur = round(avg([c["dur"] for c in past]))
    pk_ms = int(datetime.strptime(cur_c["pkD"], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    cur_elapsed = round((ts[-1] - pk_ms) / DAY_MS)

    cur_ma200 = ma200_arr[-1]
    cur_wma200 = wma200_d[-1]
    a_now, b_now = fit_up_to(n - 1)
    cur_fair = 10 ** (a_now + b_now * x_log[-1])

    dd1, dd3 = abs(past[0]["dd"]), abs(past[2]["dd"])
    step_fade = max(0.03, (dd1 - dd3) / 2.0)
    est_dd_hi = min(0.76, dd3 - step_fade * 0.5)
    est_dd_lo = max(0.62, dd3 - step_fade * 2.5)
    a1_lo = cur_c["pkPx"] * (1.0 - est_dd_hi)
    a1_hi = cur_c["pkPx"] * (1.0 - est_dd_lo)

    min_w = min(c["wRatio"] for c in past if c["wRatio"] is not None)
    a2_lo = cur_wma200 * (min_w - 0.05)
    a2_hi = cur_wma200 * (min_w + 0.07)

    p3_r = past[2]["plRatio"]
    a3_lo = cur_fair * (p3_r - 0.07)
    a3_hi = cur_fair * (p3_r + 0.05)

    avg_mayer = avg([c["mayerL"] for c in past if c["mayerL"] is not None])
    a4_lo = cur_ma200 * (avg_mayer - 0.05)
    a4_hi = cur_ma200 * (avg_mayer + 0.08)

    anchors = [
        {"name": "1. Diminishing Cycle Drawdown", "lo": round(a1_lo), "hi": round(a1_hi)},
        {"name": "2. 200-Week MA Historical Floor", "lo": round(a2_lo), "hi": round(a2_hi)},
        {"name": "3. OOS Power-Law Lower Band", "lo": round(a3_lo), "hi": round(a3_hi)},
        {"name": "4. 200-Day Mayer Extreme", "lo": round(a4_lo), "hi": round(a4_hi)},
    ]
    zone_lo = round(pctl([a["lo"] for a in anchors], 0.50))
    zone_hi = round(pctl([a["hi"] for a in anchors], 0.50))
    extreme_floor = round(min(a["lo"] for a in anchors))
    px_now = P[-1]
    in_bottom_zone = (px_now <= zone_hi * 1.12) and (cur_elapsed >= 300)
    vp = compute_volume_price_low_entry(d1, T, P, zone_lo, zone_hi)

    # Construct 4-tier Spot Left-Side Bid Ladder
    ladder = [
        {"tier": "Tier 1 (Value Upper / HVN)", "price": round(min(zone_hi, vp["exactLowBuy"] * 1.05)), "allocPct": 20, "note": "Initial left-side starter bid"},
        {"tier": "Tier 2 (3Y HVN Iron Floor)", "price": vp["exactLowBuy"], "allocPct": 30, "note": "Primary volume-backed structural support"},
        {"tier": "Tier 3 (4-Anchor Median Low)", "price": zone_lo, "allocPct": 30, "note": "Deep cycle value zone"},
        {"tier": "Tier 4 (Extreme Stress Floor)", "price": extreme_floor, "allocPct": 20, "note": "Tail-risk wick capture bid"},
    ]
    ladder = sorted(ladder, key=lambda x: x["price"], reverse=True)

    return {
        "histCycles": hist_cycles,
        "avgDur": avg_dur,
        "curElapsed": cur_elapsed,
        "curPeakPx": cur_c["pkPx"],
        "curPeakD": cur_c["pkD"],
        "curLowPx": cur_c["btPx"],
        "curLowD": cur_c["btD"],
        "anchors": anchors,
        "zoneLo": zone_lo,
        "zoneHi": zone_hi,
        "extremeFloor": extreme_floor,
        "inBottomZone": in_bottom_zone,
        "vp": vp,
        "spotBidLadder": ladder,
    }


def run_multi_gun_bt(d1, P, ma50_arr, ma200_arr, start_idx, guns_cfg, short_cfg=None):
    n = len(d1)
    fee_rate = 0.0010
    mm_rate = 0.005
    stop_slip = 0.002
    eq, pk, mdd = 1.0, 1.0, 0.0
    positions = []
    trades = []

    def daily_fund(i, side):
        m = P[i] / ma200_arr[i] if ma200_arr[i] else 1.0
        long_r = 0.00075 if m > 1.4 else (0.00030 if m > 1.0 else 0.00005)
        return long_r if side == 1 else (-0.00005 if m > 1.0 else 0.00010)

    roll_ath, roll_ath_i = 0.0, 0
    for i in range(start_idx):
        if d1[i]["h"] > roll_ath:
            roll_ath, roll_ath_i = d1[i]["h"], i

    for i in range(start_idx, n - 1):
        b = d1[i]
        if b["h"] > roll_ath:
            roll_ath, roll_ath_i = b["h"], i
        in_bot_ban = (i - roll_ath_i) >= 300 and (P[i] / roll_ath - 1.0) <= -0.55 and ma200_arr[i] and (P[i] / ma200_arr[i]) < 0.78

        next_pos = []
        for p in positions:
            sd = p["side"]
            hit_liq = (b["l"] <= p["liq"]) if sd == 1 else (b["h"] >= p["liq"])
            hit_stop = p["stop"] is not None and ((b["l"] <= p["stop"]) if sd == 1 else (b["h"] >= p["stop"]))
            if hit_liq:
                trades.append({"reason": "Liquidated", "roi": (p["locked"] - p["im"]) / p["im"]})
                continue
            if hit_stop:
                ep = min(b["o"], p["stop"]) * (1.0 - stop_slip) if sd == 1 else max(b["o"], p["stop"]) * (1.0 + stop_slip)
                if (sd == 1 and ep <= p["liq"]) or (sd == -1 and ep >= p["liq"]):
                    trades.append({"reason": "Liquidated", "roi": (p["locked"] - p["im"]) / p["im"]})
                    continue
                pnl = sd * p["qty"] * (ep - p["ae"]) - p["qty"] * ep * fee_rate - p["fund"]
                rem = max(0.0, p["m"] + pnl)
                eq += rem
                why = "Breakeven" if ((sd == 1 and p["stop"] > p["ie"]) or (sd == -1 and p["stop"] < p["ie"])) else "Stopped"
                trades.append({"reason": why, "roi": (p["locked"] + rem - p["im"]) / p["im"]})
                continue
            p["fund"] += p["qty"] * b["c"] * daily_fund(i, sd)
            ce = p["m"] + sd * p["qty"] * (b["c"] - p["ae"]) - p["fund"]
            if ce <= p["qty"] * b["c"] * mm_rate:
                trades.append({"reason": "Liquidated", "roi": (p["locked"] - p["im"]) / p["im"]})
                continue
            if sd == 1:
                p["liq"] = p["ae"] - (p["m"] - p["fund"] - p["qty"] * p["ae"] * mm_rate) / p["qty"]
                if p["beTrig"] and b["c"] >= p["ie"] * (1.0 + p["beTrig"]):
                    be = p["ie"] * 1.005
                    if p["stop"] is None or be > p["stop"]:
                        p["stop"] = be
                if p["tp200"] and not p["tpDone"] and (ce - p["m"]) / p["im"] >= 2.0:
                    take = ce * 0.30
                    eq += take
                    p["locked"] += take
                    p["m"] *= 0.70
                    p["qty"] *= 0.70
                    p["fund"] *= 0.70
                    p["tpDone"] = True
            else:
                p["liq"] = p["ae"] + (p["m"] - p["fund"] - p["qty"] * p["ae"] * mm_rate) / p["qty"]
                if p["beTrig"] and b["c"] <= p["ie"] * (1.0 - p["beTrig"]):
                    be = p["ie"] * 0.995
                    if p["stop"] is None or be < p["stop"]:
                        p["stop"] = be
            sig_out = (ma50_arr[i] and P[i] < ma50_arr[i]) if sd == 1 else (ma50_arr[i] and P[i] > ma50_arr[i])
            if sig_out:
                ep = d1[i + 1]["o"]
                pnl = sd * p["qty"] * (ep - p["ae"]) - p["qty"] * ep * fee_rate - p["fund"]
                rem = max(0.0, p["m"] + pnl)
                eq += rem
                trades.append({"reason": "MA50 Exit", "roi": (p["locked"] + rem - p["im"]) / p["im"]})
                continue
            next_pos.append(p)
        positions = next_pos

        tot = eq + sum(max(0.0, p["m"] + p["side"] * p["qty"] * (b["c"] - p["ae"]) - p["fund"]) for p in positions)
        has_short = any(p["side"] == -1 for p in positions)
        has_long = any(p["side"] == 1 for p in positions)
        if not has_short:
            for g in guns_cfg:
                if not any(p["gid"] == g["gid"] for p in positions) and g["fn"](i):
                    m_amt = min(eq * 0.88, tot * g["pct"])
                    if m_amt >= tot * 0.05:
                        eq -= m_amt
                        ep = d1[i + 1]["o"]
                        nt = m_amt * g["lev"]
                        fee = nt * fee_rate
                        q = nt / ep
                        positions.append({
                            "gid": g["gid"], "side": 1, "im": m_amt, "m": m_amt, "locked": 0.0,
                            "ie": ep, "ae": ep, "qty": q, "fund": fee,
                            "liq": ep - (m_amt - fee - nt * mm_rate) / q,
                            "stop": ep * (1.0 - g["stop"]), "beTrig": g["be"],
                            "tp200": g.get("tp200", False), "tpDone": False,
                        })
        if short_cfg and not has_long and not has_short and not in_bot_ban and short_cfg["fn"](i):
            m_amt = min(eq * 0.88, tot * short_cfg["pct"])
            if m_amt >= tot * 0.05:
                eq -= m_amt
                ep = d1[i + 1]["o"]
                nt = m_amt * short_cfg["lev"]
                fee = nt * fee_rate
                q = nt / ep
                positions.append({
                    "gid": "S1", "side": -1, "im": m_amt, "m": m_amt, "locked": 0.0,
                    "ie": ep, "ae": ep, "qty": q, "fund": fee,
                    "liq": ep + (m_amt - fee - nt * mm_rate) / q,
                    "stop": ep * (1.0 + short_cfg["stop"]), "beTrig": short_cfg["be"],
                    "tp200": False, "tpDone": False,
                })
        mtm = eq + sum(max(0.0, p["m"] + p["side"] * p["qty"] * (b["c"] - p["ae"]) - p["fund"]) for p in positions)
        if mtm > pk:
            pk = mtm
        if mtm / pk - 1.0 < mdd:
            mdd = mtm / pk - 1.0

    for p in positions:
        ep = d1[-1]["c"]
        pnl = p["side"] * p["qty"] * (ep - p["ae"]) - p["qty"] * ep * fee_rate - p["fund"]
        rem = max(0.0, p["m"] + pnl)
        eq += rem
        trades.append({"reason": "Open", "roi": (p["locked"] + rem - p["im"]) / p["im"]})

    yrs = max(0.1, (n - 1 - start_idx) / 365.25)
    cagr = (eq ** (1.0 / yrs)) - 1.0 if eq > 0 else -1.0
    wins = sum(1 for t in trades if t["roi"] > 0)
    liqs = sum(1 for t in trades if t["reason"] == "Liquidated")
    return {
        "end": round(eq, 2),
        "totalRet": round(eq - 1.0, 4),
        "cagr": round(cagr, 4),
        "mdd": round(mdd, 4),
        "n": len(trades),
        "winRate": round(wins / len(trades), 4) if trades else 0.0,
        "liqs": liqs,
    }


def run_option_plan_bt(d1, P, sig30_arr, ma50_arr, ma200_arr, hi50_arr, start_idx, otm_mult=1.25, dte_days=180, bullet_pct=0.30):
    n = len(d1)
    rf = 0.04
    eq, pk, mdd = 1.0, 1.0, 0.0
    opt = None
    trades = []

    def get_iv(i):
        return clamp((sig30_arr[i] or 0.035) * math.sqrt(365.0) * 1.15, 0.65, 1.30)

    for i in range(start_idx, n - 1):
        S = P[i]
        iv = get_iv(i)
        if opt:
            rem_d = opt["expI"] - i
            if rem_d <= 0 or (ma50_arr[i] and P[i] < ma50_arr[i]):
                ep = d1[i + 1]["o"]
                px_out = bs_call_px(ep, opt["K"], max(0, opt["expI"] - (i + 1)) / 365.0, rf, iv) * 0.98
                proc = opt["qty"] * px_out
                eq += proc
                trades.append({"roi": (proc - opt["cost"]) / opt["cost"]})
                opt = None
        if not opt and eq > 0.05 and ma200_arr[i] and hi50_arr[i] and P[i] > ma200_arr[i] and P[i] > hi50_arr[i]:
            cost = eq * bullet_pct
            eq -= cost
            s_in = d1[i + 1]["o"]
            K = s_in * otm_mult
            px_in = bs_call_px(s_in, K, dte_days / 365.0, rf, iv) * 1.02
            opt = {"K": K, "qty": cost / px_in, "cost": cost, "expI": i + 1 + dte_days}
        mtm = eq + (opt["qty"] * bs_call_px(S, opt["K"], max(0, opt["expI"] - i) / 365.0, rf, iv) if opt else 0.0)
        if mtm > pk:
            pk = mtm
        if mtm / pk - 1.0 < mdd:
            mdd = mtm / pk - 1.0

    if opt:
        iv = get_iv(n - 1)
        px_out = bs_call_px(P[-1], opt["K"], max(0, opt["expI"] - (n - 1)) / 365.0, rf, iv) * 0.98
        proc = opt["qty"] * px_out
        eq += proc
        trades.append({"roi": (proc - opt["cost"]) / opt["cost"]})

    yrs = max(0.1, (n - 1 - start_idx) / 365.25)
    cagr = (eq ** (1.0 / yrs)) - 1.0 if eq > 0 else -1.0
    wins = sum(1 for t in trades if t["roi"] > 0)
    return {
        "end": round(eq, 2),
        "totalRet": round(eq - 1.0, 4),
        "cagr": round(cagr, 4),
        "mdd": round(mdd, 4),
        "n": len(trades),
        "winRate": round(wins / len(trades), 4) if trades else 0.0,
        "liqs": 0,
    }


# =========================================================
# 4. MAIN MODEL PIPELINE
# =========================================================
def run():
    with open(BASE_DAILY_PATH, "r", encoding="utf-8") as f:
        base_daily = json.load(f)
    with open(MACRO_EVENTS_PATH, "r", encoding="utf-8") as f:
        macro_events = json.load(f)

    M = fetch_market_data(base_daily)
    macro = fetch_macro_and_sentiment()

    d1 = M["c1d"]
    n = len(d1)
    px = M["price"]
    T = [b["d"] for b in d1]
    ts = [b["t"] for b in d1]
    P = [b["c"] for b in d1]

    def find_idx(ds):
        for i, d_str in enumerate(T):
            if d_str >= ds:
                return i
        return 0

    start_cand = find_idx("2013-06-01")
    start_wf = find_idx("2017-01-01")
    start_2023 = find_idx("2023-01-01")
    start_2024 = find_idx("2024-01-01")

    # Cycle ATH
    cur_ath, cur_ath_idx = 0.0, start_2024
    for i in range(start_2024, n):
        hi_v = max(d1[i]["h"], d1[i]["c"])
        if hi_v > cur_ath:
            cur_ath, cur_ath_idx = hi_v, i
    if px > cur_ath:
        cur_ath, cur_ath_idx = px, n - 1

    sig30 = rolling_sigma(P, 30)
    cur_sig30 = sig30[-1]

    # Expanding-window OOS Power-Law OLS
    x_log = [math.log10(max(1.0, (t_v - GENESIS_MS) / DAY_MS)) for t_v in ts]
    y_log = [math.log10(max(0.01, p_v)) for p_v in P]
    Sx, Sy, Sxx, Sxy = [0.0], [0.0], [0.0], [0.0]
    for i in range(n):
        Sx.append(Sx[i] + x_log[i])
        Sy.append(Sy[i] + y_log[i])
        Sxx.append(Sxx[i] + x_log[i] * x_log[i])
        Sxy.append(Sxy[i] + x_log[i] * y_log[i])

    def fit_up_to(k):
        mx, my = Sx[k] / k, Sy[k] / k
        b = (Sxy[k] / k - mx * my) / (Sxx[k] / k - mx * mx)
        return my - b * mx, b

    pl_pct_series = [0.5] * n
    pl_res_oos = [None] * n
    for i in range(start_wf, n):
        a_f, b_f = fit_up_to(i)
        cur_r = y_log[i] - (a_f + b_f * x_log[i])
        pl_res_oos[i] = cur_r
        le = 0
        cnt = 0
        for k in range(start_cand, i, 3):
            if y_log[k] - (a_f + b_f * x_log[k]) <= cur_r:
                le += 1
            cnt += 1
        pl_pct_series[i] = le / cnt if cnt else 0.5

    a_now, b_now = fit_up_to(n - 1)
    now_x = math.log10(max(1.0, (max(ts[-1], M["updatedAt"]) - GENESIS_MS) / DAY_MS))
    pl_fair = 10 ** (a_now + b_now * now_x)
    pl_fair_1y = 10 ** (a_now + b_now * math.log10(max(1.0, (max(ts[-1], M["updatedAt"]) + 365 * DAY_MS - GENESIS_MS) / DAY_MS)))
    cur_res = math.log10(px) - (a_now + b_now * now_x)
    past_res = [y_log[k] - (a_now + b_now * x_log[k]) for k in range(start_cand, n - 1)]
    cur_pl_pct = sum(1 for r in past_res if r <= cur_res) / max(1, len(past_res))
    cur_pl_q = min(5, int(cur_pl_pct * 5) + 1)
    pl_q20 = pctl(past_res, 0.20)
    pl_q80 = pctl(past_res, 0.80)
    pl_q1_upper = 10 ** (a_now + b_now * now_x + pl_q20)
    pl_q5_lower = 10 ** (a_now + b_now * now_x + pl_q80)

    oos_buckets = [[] for _ in range(5)]
    oos_res_v, oos_fw_v = [], []
    for i in range(start_wf, n - 365, 7):
        q_idx = min(5, int(pl_pct_series[i] * 5) + 1)
        fw = P[i + 365] / P[i] - 1.0
        oos_buckets[q_idx - 1].append(fw)
        oos_res_v.append(pl_res_oos[i])
        oos_fw_v.append(fw)
    pl_rank_ic = round(spearman(oos_res_v, oos_fw_v), 3)
    pl_q_stats = [
        {
            "q": idx + 1,
            "n": len(arr),
            "win": round(sum(1 for v in arr if v > 0) / len(arr), 3) if arr else None,
            "med": round(pctl(arr, 0.50), 3) if arr else None,
        }
        for idx, arr in enumerate(oos_buckets)
    ]

    # Ens4 (±1.0 σ₃₀ volatility-buffered MAs: 100/120/150/200)
    ens_lens = [100, 120, 150, 200]
    ma_cards = []
    ma_states = {}
    for L in ens_lens:
        M_arr, st_arr = ma_vol_band_series(P, L, sig30, 1.0)
        ma_states[L] = st_arr
        val = M_arr[-1]
        st_now = st_arr[-1]
        days_in = 0
        for i in range(n - 1, 0, -1):
            if st_arr[i] == st_now:
                days_in += 1
            else:
                break
        flip_px = val * (1.0 - cur_sig30) if st_now == 1 else val * (1.0 + cur_sig30)
        ma_cards.append({
            "len": L,
            "ma": round(val, 0),
            "state": "BULL" if st_now == 1 else "BEAR",
            "daysIn": days_in,
            "distPct": round((px / val - 1.0) * 100.0, 2),
            "flipPx": round(flip_px, 0),
            "flipDistPct": round((flip_px / px - 1.0) * 100.0, 2),
        })

    w_ens4 = [sum(0.25 for L in ens_lens if ma_states[L][i] == 1) for i in range(n)]
    cur_ens4 = w_ens4[-1]
    ma_bull_count = round(cur_ens4 * 4)

    def calc_spot(ens_val, pl_pct):
        val_mult = 1.0 if pl_pct <= 0.80 else max(0.50, 1.0 - 2.5 * (pl_pct - 0.80))
        left_floor = 0.25 if pl_pct <= 0.20 else 0.0
        return {"target": max(left_floor, ens_val * val_mult), "valMult": round(val_mult, 3), "leftFloor": left_floor}

    w_ortho = [0.0] * n
    for i in range(start_wf, n):
        w_ortho[i] = calc_spot(w_ens4[i], pl_pct_series[i])["target"]
    cur_spot = calc_spot(cur_ens4, cur_pl_pct)
    spot_target_pct = round(cur_spot["target"] * 100)

    # OOS Spot Backtests (2017–Now)
    bt_bh_2017 = backtest_weights(P, [1.0] * n, start_wf, n - 1, 0.0, 0.0)
    bt_spot_2017 = backtest_weights(P, w_ortho, start_wf, n - 1, 0.002, 0.0)

    # Downsample equity curves for fast inline SVG (approx 160 pts, always include exact final point)
    c_len = len(bt_bh_2017["curve"])
    step = max(1, c_len // 160)
    idxs = list(range(0, c_len, step))
    if idxs[-1] != c_len - 1:
        idxs.append(c_len - 1)
    eq_dates = [T[start_wf + i] for i in idxs]
    eq_bh = [round(bt_bh_2017["curve"][i], 3) for i in idxs]
    eq_spot = [round(bt_spot_2017["curve"][i], 3) for i in idxs]

    # Rolling highs/lows & satellite triggers
    ma50_arr = sma(P, 50)
    ma100_arr = sma(P, 100)
    ma200_arr = sma(P, 200)
    w_closes = weekly_closes(d1)
    wma200 = round(sma(w_closes, 200)[-1], 0)

    def roll_hi(w):
        a = [None] * n
        for i in range(w, n):
            a[i] = max(d1[k]["h"] for k in range(i - w, i))
        return a

    def roll_lo(w):
        a = [None] * n
        for i in range(w, n):
            a[i] = min(d1[k]["l"] for k in range(i - w, i))
        return a

    hi20_arr = roll_hi(20)
    hi50_arr = roll_hi(50)
    lo50_arr = roll_lo(50)

    cur_ma50, cur_ma100, cur_ma200 = ma50_arr[-1], ma100_arr[-1], ma200_arr[-1]
    cur_hi20, cur_hi50, cur_lo50 = hi20_arr[-1], hi50_arr[-1], lo50_arr[-1]

    above200 = px > cur_ma200
    below50 = px < cur_ma50
    fire_gun1 = above200 and px > cur_hi20
    fire_long = above200 and px > cur_hi50
    fire_short = (not above200) and px < cur_lo50

    gun1_px = round(max(cur_ma200, cur_hi20))
    fire_long_px = round(max(cur_ma200, cur_hi50))
    short_trigger_px = round(min(cur_ma200, cur_lo50))

    bot_fit = fit_historical_bottoms(d1, T, ts, P, ma200_arr, fit_up_to, x_log)

    # 5-Stage Regime State Machine
    if fire_long:
        stage = {"idx": 3, "code": "STAGE 3", "name": "Bull Breakout Ignition", "tone": "bull", "summary": "Price above MA200 & breaking 50D high. Asymmetric long playbooks active."}
    elif above200 and not below50:
        stage = {"idx": 4, "code": "STAGE 4", "name": "Primary Bull Uptrend", "tone": "bull", "summary": "Trend structure intact above MA50 & MA200. Ride spot core; trail stops at MA50."}
    elif above200 and below50:
        stage = {"idx": 5, "code": "STAGE 5", "name": "Trend Warning / Harvest", "tone": "warn", "summary": "Lost MA50 while still above MA200. Harvest satellite leverage; watch Ens4 flips."}
    elif bot_fit["inBottomZone"]:
        stage = {"idx": 2, "code": "STAGE 2", "name": "Macro Value / Iron Floor Zone", "tone": "value", "summary": "Inside 14-yr bottom anchor band & >300D post-ATH. Left-side spot ladder active; macro shorting banned."}
    else:
        stage = {"idx": 1, "code": "STAGE 1", "name": "Bear Downtrend", "tone": "bear", "summary": "Below MA200 outside macro floor. Preserve capital; respect strict Risk Gate on rallies."}

    # 7D / 15D / 30D projected breakout path if price consolidates here
    proj_path = []
    for add_d in [0, 7, 15, 30]:
        if add_d == 0:
            f_hi = cur_hi50
        else:
            f_hi = max([px] + [d1[k]["h"] for k in range(max(0, n - (50 - add_d)), n)])
        s200 = sum(P[max(0, n - (200 - add_d)) : n])
        p_ma200 = (s200 + add_d * px) / 200.0
        proj_path.append({
            "days": add_d,
            "hi50": round(f_hi),
            "ma200": round(p_ma200),
            "breakoutPx": round(max(f_hi, p_ma200)),
        })

    # Satellite OOS Backtests (2017–Now)
    f_m200_20 = lambda i: bool(ma200_arr[i] and hi20_arr[i] and P[i] > ma200_arr[i] and P[i] > hi20_arr[i])
    f_m200_50 = lambda i: bool(ma200_arr[i] and hi50_arr[i] and P[i] > ma200_arr[i] and P[i] > hi50_arr[i])
    f_bear_50 = lambda i: bool(ma200_arr[i] and lo50_arr[i] and P[i] < ma200_arr[i] and P[i] < lo50_arr[i])

    bt_8x_2gun = run_multi_gun_bt(
        d1, P, ma50_arr, ma200_arr, start_wf,
        [
            {"gid": "G1", "pct": 0.20, "lev": 8, "stop": 0.07, "be": 0.14, "tp200": True, "fn": f_m200_20},
            {"gid": "G2", "pct": 0.20, "lev": 8, "stop": 0.07, "be": 0.14, "tp200": True, "fn": f_m200_50},
        ],
    )
    bt_dual = run_multi_gun_bt(
        d1, P, ma50_arr, ma200_arr, start_wf,
        [{"gid": "G1", "pct": 0.30, "lev": 8, "stop": 0.07, "be": 0.14, "tp200": True, "fn": f_m200_50}],
        {"pct": 0.25, "lev": 4, "stop": 0.10, "be": 0.12, "fn": f_bear_50},
    )
    bt_opt = run_option_plan_bt(d1, P, sig30, ma50_arr, ma200_arr, hi50_arr, start_wf, 1.25, 180, 0.30)

    # 6M Call Option current spec
    cur_iv = round(clamp(cur_sig30 * math.sqrt(365.0) * 1.15, 0.65, 1.30), 3)
    opt_exp = next_quarterly_expiry(max(ts[-1], M["updatedAt"]), 150)
    opt_strike = round((px * 1.25) / 1000.0) * 1000
    opt_theo_px = round(bs_call_px(px, opt_strike, opt_exp["dte"] / 365.0, 0.04, cur_iv))

    # 4H Intraday & Risk Gate
    rg1d = compute_regime(d1[-220:])
    rg4h = compute_regime(M["c4h"]) if M["c4h"] else None
    h4_audit = run_4h_friction_audit(M["c4h"]) if M["c4h"] else None

    now_ms = int(time.time() * 1000)
    upcoming_events = []
    soon_3star = []
    for ev in macro_events:
        ev_ms = int(datetime.fromisoformat(ev["t"].replace("Z", "+00:00")).timestamp() * 1000)
        hrs_away = (ev_ms - now_ms) / 3_600_000.0
        if hrs_away >= -2.0:
            upcoming_events.append({**ev, "hoursAway": round(hrs_away, 1)})
        if ev["imp"] >= 3 and -1.0 <= hrs_away <= 24.0:
            soon_3star.append(ev)
    upcoming_events = sorted(upcoming_events, key=lambda x: x["hoursAway"])[:5]

    fund_ann = round(M["funding"] * 3 * 365 * 100.0, 1) if M["funding"] is not None else None
    fund_trig = fund_ann is not None and (fund_ann >= 50.0 or fund_ann <= -20.0)
    vix_trig = macro["vix"] is not None and (macro["vix"] >= 25.0 or (macro["vixChgPct"] or 0) >= 15.0)
    ndx_trig = macro["ndxChgPct"] is not None and macro["ndxChgPct"] <= -2.5
    ev_trig = len(soon_3star) > 0

    trend_dir = "long" if cur_ens4 >= 0.75 else ("short" if cur_ens4 <= 0.25 else "both")
    st_dir = ("long" if rg4h["type"] == "up" else "short" if rg4h["type"] == "down" else "none") if rg4h else "none"
    cross_conflict = st_dir != "none" and trend_dir != "both" and st_dir != trend_dir

    risk_reasons = []
    if ev_trig:
        risk_reasons.append(f"24h High-Impact Event: {', '.join(e['title'] for e in soon_3star)}")
    if fund_trig:
        risk_reasons.append(f"Extreme Perp Funding ({fund_ann:+.1f}% ann.)")
    if vix_trig:
        risk_reasons.append(f"VIX Fear Spike ({macro['vix']}, {macro['vixChgPct']:+.1f}%)")
    if ndx_trig:
        risk_reasons.append(f"Nasdaq-100 Selloff ({macro['ndxChgPct']:+.2f}%)")
    if cross_conflict:
        risk_reasons.append(f"4H ({st_dir.upper()}) conflicts with Daily Ens4 ({trend_dir.upper()})")

    if vix_trig or ndx_trig or (ev_trig and fund_trig):
        risk_level = "CIRCUIT BREAKER"
    elif ev_trig or fund_trig or cross_conflict:
        risk_level = "CAUTION"
    else:
        risk_level = "NORMAL"

    ref_atr_pct = rg4h["atrPct"] if rg4h else (rg1d["atrPct"] * 0.45 if rg1d else 0.018)
    est_stop_pct = max(0.012, 1.5 * ref_atr_pct)
    max_lev = clamp(int(1.0 / (1.5 * est_stop_pct + 0.005)), 2, 12)
    if cross_conflict:
        max_lev = max(1, max_lev // 2)
    if risk_level == "CAUTION":
        max_lev = max(1, max_lev // 2)
    elif risk_level == "CIRCUIT BREAKER":
        max_lev = max(1, max_lev // 3)

    setups_4h = build_structure_setups(px, M["c4h"], rg4h, trend_dir, risk_level.lower(), max_lev)

    # Assemble nearest Next-Day Flip Price
    nearest_flip = min(ma_cards, key=lambda x: abs(x["flipDistPct"]))

    # Assemble clean payload
    payload = {
        "brand": "IronFloor Quant",
        "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": M["source"],
        "dataThroughDate": T[-1],
        "historyDays": n,
        "market": {
            "price": round(px, 2),
            "open24h": round(M["open24h"], 2),
            "chg24hPct": round((px / M["open24h"] - 1.0) * 100.0, 2),
            "cycleAth": round(cur_ath, 0),
            "cycleAthDate": T[cur_ath_idx],
            "ddFromAthPct": round((px / cur_ath - 1.0) * 100.0, 2),
            "daysSinceAth": bot_fit["curElapsed"],
            "sigma30Pct": round(cur_sig30 * 100.0, 2),
            "fundingAnnPct": fund_ann,
            "wma200": wma200,
            "ma50": round(cur_ma50, 0),
            "ma100": round(cur_ma100, 0),
            "ma200": round(cur_ma200, 0),
        },
        "stage": stage,
        "riskGate": {
            "level": risk_level,
            "maxSafeLev": max_lev,
            "reasons": risk_reasons,
            "factors": {
                "fundingAnnPct": fund_ann,
                "fundingTrig": fund_trig,
                "vix": macro["vix"],
                "vixChgPct": macro["vixChgPct"],
                "vixTrig": vix_trig,
                "ndx": macro["ndx"],
                "ndxChgPct": macro["ndxChgPct"],
                "ndxTrig": ndx_trig,
                "event24hTrig": ev_trig,
                "crossConflict": cross_conflict,
                "fngValue": macro["fngValue"],
                "fngLabel": macro["fngLabel"],
            },
            "upcomingEvents": upcoming_events,
        },
        "spotPlaybook": {
            "targetPct": spot_target_pct,
            "ens4BullCount": ma_bull_count,
            "ens4Pct": round(cur_ens4 * 100),
            "leftFloorPct": round(cur_spot["leftFloor"] * 100),
            "overheatMult": cur_spot["valMult"],
            "nearestFlip": nearest_flip,
            "maCards": ma_cards,
            "bidLadder": bot_fit["spotBidLadder"],
            "rightReversalPx": bot_fit["vp"]["vpRightBuy"],
            "volumeState": bot_fit["vp"]["vpState"],
            "volumeCls": bot_fit["vp"]["vpCls"],
            "volumeDesc": bot_fit["vp"]["vpDesc"],
            "ironFloorPx": bot_fit["vp"]["exactLowBuy"],
            "bottomZoneLo": bot_fit["zoneLo"],
            "bottomZoneHi": bot_fit["zoneHi"],
            "extremeFloor": bot_fit["extremeFloor"],
            "bottomAnchors": bot_fit["anchors"],
            "inBottomZone": bot_fit["inBottomZone"],
        },
        "perpPlaybook": {
            "trendDir": trend_dir,
            "rg4h": rg4h,
            "setups4h": setups_4h,
            "h4Audit": h4_audit,
            "satellite": {
                "gun1Status": "TRIGGERED" if fire_gun1 else "WAIT",
                "gun1TriggerPx": gun1_px,
                "gun2Status": "TRIGGERED" if fire_long else "WAIT",
                "gun2TriggerPx": fire_long_px,
                "longStopRule": "-7% hard stop | Move to BE at +14% | Exit on MA50 close",
                "bearShortStatus": "BANNED (Macro Value Zone)" if bot_fit["inBottomZone"] else ("TRIGGERED" if fire_short else "WAIT"),
                "bearShortTriggerPx": short_trigger_px,
                "bearShortStopRule": "+10% hard stop | Move to BE at -12% | Exit on MA50 close",
                "optionStatus": "ACTIVE TRIGGER" if fire_long else "STANDBY",
                "optionExpiry": opt_exp["date"],
                "optionDte": opt_exp["dte"],
                "optionStrike": opt_strike,
                "optionIvPct": round(cur_iv * 100.0, 1),
                "optionTheoUsd": opt_theo_px,
                "projectedPath": proj_path,
            },
        },
        "valuation": {
            "plFair": round(pl_fair, 0),
            "plFair1y": round(pl_fair_1y, 0),
            "plRatio": round(px / pl_fair, 3),
            "plPct": round(cur_pl_pct * 100.0, 1),
            "quintile": f"Q{cur_pl_q}",
            "q1UpperPx": round(pl_q1_upper, 0),
            "q5LowerPx": round(pl_q5_lower, 0),
            "oosRankIc": pl_rank_ic,
            "quintileStats": pl_q_stats,
        },
        "leaderboard": {
            "window": "2017-01-01 to Present (Strict OOS, Net of Fees & Slippage)",
            "strategies": [
                {
                    "name": "Buy & Hold BTC (Baseline)",
                    "track": "Benchmark",
                    "endMult": bt_bh_2017["end"],
                    "cagrPct": round(bt_bh_2017["cagr"] * 100, 1),
                    "mddPct": round(bt_bh_2017["mdd"] * 100, 1),
                    "sharpe": bt_bh_2017["sharpe"],
                    "liqs": 0,
                    "friction": "0% fee baseline",
                },
                {
                    "name": "Hands-Off Spot (Ens4 ±1σ + Power-Law)",
                    "track": "Hands-Off",
                    "endMult": bt_spot_2017["end"],
                    "cagrPct": round(bt_spot_2017["cagr"] * 100, 1),
                    "mddPct": round(bt_spot_2017["mdd"] * 100, 1),
                    "sharpe": bt_spot_2017["sharpe"],
                    "liqs": 0,
                    "friction": "0.2% one-way fee",
                },
                {
                    "name": "Hands-Off 8x 2-Gun Breakout (5–10% Sleeve)",
                    "track": "Hands-Off",
                    "endMult": bt_8x_2gun["end"],
                    "cagrPct": round(bt_8x_2gun["cagr"] * 100, 1),
                    "mddPct": round(bt_8x_2gun["mdd"] * 100, 1),
                    "sharpe": None,
                    "liqs": bt_8x_2gun["liqs"],
                    "winRatePct": round(bt_8x_2gun["winRate"] * 100, 1),
                    "trades": bt_8x_2gun["n"],
                    "friction": "0.1% fee + 0.2% stop slip + funding",
                },
                {
                    "name": "Hands-Off Bull-Bear Dual (8x L / 4x S)",
                    "track": "Hands-Off",
                    "endMult": bt_dual["end"],
                    "cagrPct": round(bt_dual["cagr"] * 100, 1),
                    "mddPct": round(bt_dual["mdd"] * 100, 1),
                    "sharpe": None,
                    "liqs": bt_dual["liqs"],
                    "winRatePct": round(bt_dual["winRate"] * 100, 1),
                    "trades": bt_dual["n"],
                    "friction": "0.1% fee + 0.2% stop slip + funding",
                },
                {
                    "name": "Hands-Off 6M Call Option (Zero Liquidation)",
                    "track": "Hands-Off",
                    "endMult": bt_opt["end"],
                    "cagrPct": round(bt_opt["cagr"] * 100, 1),
                    "mddPct": round(bt_opt["mdd"] * 100, 1),
                    "sharpe": None,
                    "liqs": 0,
                    "winRatePct": round(bt_opt["winRate"] * 100, 1),
                    "trades": bt_opt["n"],
                    "friction": "2% option spread each way",
                },
            ],
            "active4h": h4_audit,
            "equityCurve": {
                "dates": eq_dates,
                "bh": eq_bh,
                "spot": eq_spot,
            },
        },
        "polymarket": macro["polymarket"],
    }

    # Update Public Verification Ledger (data/history_log.json)
    history_log = []
    if os.path.exists(HISTORY_LOG_PATH):
        try:
            with open(HISTORY_LOG_PATH, "r", encoding="utf-8") as f:
                history_log = json.load(f)
        except Exception:
            history_log = []

    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    top_setup = setups_4h[0] if setups_4h else None
    entry_rec = {
        "date": today_utc,
        "price": round(px, 2),
        "stage": stage["code"] + " " + stage["name"],
        "spotTargetPct": spot_target_pct,
        "riskGate": risk_level,
        "maxLev": max_lev,
        "top4h": f"{top_setup['side'].upper()} @ ${top_setup['entry']:,.0f} (R:R {top_setup['netRR']})" if top_setup else "None",
        "ret7d": None,
        "ret30d": None,
    }
    history_log = [r for r in history_log if r.get("date") != today_utc]
    history_log.append(entry_rec)

    # Backfill matured +7D / +30D actual outcomes from daily price map
    px_by_date = {b["d"]: b["c"] for b in d1}
    for r in history_log:
        try:
            dt0 = datetime.strptime(r["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            for days, key in [(7, "ret7d"), (30, "ret30d")]:
                if r.get(key) is None:
                    d_tgt = (dt0 + timedelta(days=days)).strftime("%Y-%m-%d")
                    if d_tgt in px_by_date and r["price"] > 0:
                        r[key] = round((px_by_date[d_tgt] / r["price"] - 1.0) * 100.0, 2)
        except Exception:
            pass
    history_log = sorted(history_log, key=lambda x: x["date"], reverse=True)[:90]

    with open(HISTORY_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(history_log, f, indent=2)

    payload["publicLedger"] = history_log[:20]

    challenge_state = update_challenge_ledger(
        px=px,
        spot_target_pct=spot_target_pct,
        setups_4h=setups_4h,
        risk_level=risk_level,
        max_lev=max_lev,
        iron_floor_px=bot_fit["vp"]["exactLowBuy"],
        right_rev_px=bot_fit["vp"]["vpRightBuy"],
        nearest_flip_px=nearest_flip["flipPx"],
        today_utc=today_utc,
        in_bottom_zone=bot_fit["inBottomZone"],
        fng_value=macro["fngValue"],
        quintile=payload["valuation"]["quintile"],
        stage_idx=stage["idx"],
        fire_gun1=fire_gun1,
        fire_long=fire_long,
        fire_short=fire_short,
    )
    payload["challenge"] = challenge_state

    os.makedirs(os.path.dirname(OUT_LATEST_PATH), exist_ok=True)
    with open(OUT_LATEST_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    # Generate RSS feed (docs/rss.xml)
    rss_title = f"BTC ${px:,.0f} | {stage['code']} | Spot {spot_target_pct}% | Risk: {risk_level} (Max {max_lev}x)"
    rss_desc = (
        f"Spot Target: {spot_target_pct}% (Iron Floor ${bot_fit['vp']['exactLowBuy']:,.0f}, Next Flip ${nearest_flip['flipPx']:,.0f}). "
        f"Top 4H Setup: {entry_rec['top4h']}. OOS Power-Law: {payload['valuation']['quintile']} ({payload['valuation']['plPct']}%). "
        f"For informational and statistical research purposes only. Not financial advice."
    )
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
  <title>IronFloor Quant — Daily BTC Systematic Playbook</title>
  <link>https://ironfloor-quant.pages.dev/</link>
  <description>Rule-based BTC Spot &amp; Perp playbooks, exact trigger levels, and net-of-fee ledgers. Zero hype. NFA.</description>
  <lastBuildDate>{datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</lastBuildDate>
  <item>
    <title>{rss_title}</title>
    <link>https://ironfloor-quant.pages.dev/</link>
    <guid isPermaLink="false">ironfloor-{today_utc}</guid>
    <pubDate>{datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>
    <description>{rss_desc}</description>
  </item>
</channel>
</rss>
"""
    with open(OUT_RSS_PATH, "w", encoding="utf-8") as f:
        f.write(rss_xml)

    print(f"[OK] IronFloor Quant computed live snapshot ({M['source']}):")
    print(f"     BTC: ${px:,.2f} ({payload['market']['chg24hPct']:+.2f}%) | Stage: {stage['code']} {stage['name']}")
    print(f"     Spot Target: {spot_target_pct}% | Iron Floor: ${bot_fit['vp']['exactLowBuy']:,.0f} | Next Flip: ${nearest_flip['flipPx']:,.0f} (MA{nearest_flip['len']})")
    print(f"     Risk Gate: {risk_level} (Max Lev {max_lev}x) | Top 4H Setup: {entry_rec['top4h']}")
    print(f"     OOS Power-Law: {payload['valuation']['quintile']} ({payload['valuation']['plPct']}%) | Fair: ${pl_fair:,.0f}")
    if h4_audit:
        print(f"     Active 4H ({h4_audit['days']}d, {h4_audit['n']} trades, -0.4%/RT): Net {h4_audit['netRet']*100:+.1f}% vs Gross {h4_audit['grossRet']*100:+.1f}% (WR {h4_audit['winRate']*100:.0f}%)")


def update_challenge_ledger(
    px,
    spot_target_pct,
    setups_4h,
    risk_level,
    max_lev,
    iron_floor_px,
    right_rev_px,
    nearest_flip_px,
    today_utc,
    in_bottom_zone=False,
    fng_value=None,
    quintile="Q3",
    stage_idx=2,
    fire_gun1=False,
    fire_long=False,
    fire_short=False,
):
    """High-Convexity Sprint V2: $1,000 -> $1,000,000 Public Systematic BTC Challenge."""
    ENGINE_VER = "AGGRESSIVE_SPRINT_V2"
    milestones = [1000, 2500, 10000, 50000, 250000, 1000000]
    spot_fee_rate = 0.002  # 0.20% one-way Spot fee + slippage
    perp_side_fee = 0.002  # 0.20% per side (0.40% RT) Perp fee + slippage
    start_cap = 1000.0
    target_cap = 1000000.0
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def phase_params(eq_val):
        if eq_val < 10000.0:
            return 1, "PHASE 1 · HIGH-CONVEXITY SPRINT", 0.25, 0.05, 8.0
        if eq_val < 100000.0:
            return 2, "PHASE 2 · CYCLE COMPOUNDING", 0.15, 0.03, 6.0
        return 3, "PHASE 3 · INSTITUTIONAL SCALE", 0.10, 0.02, 4.0

    def eff_spot_target(eq_val):
        if eq_val < 10000.0 and in_bottom_zone and quintile == "Q1":
            if px <= iron_floor_px:
                return max(75, spot_target_pct)
            return max(60, spot_target_pct)
        return spot_target_pct

    def est_liq_price(side, entry_px, lev):
        lev = max(1.0, float(lev))
        dist = 0.90 / lev  # ~90% margin buffer before isolated liquidation
        if side == "long":
            return round(max(1.0, entry_px * (1.0 - dist)), 0)
        return round(entry_px * (1.0 + dist), 0)

    def maybe_open_perp(eq_val, cash_val, open_pos, trades_list, total_fees_val):
        if open_pos or risk_level == "CIRCUIT BREAKER" or eq_val <= 25.0:
            return open_pos, cash_val, total_fees_val

        p_num, _, max_margin_pct, risk_pct, phase_lev_cap = phase_params(eq_val)
        caution_mult = 0.5 if risk_level == "CAUTION" else 1.0
        eff_max_lev = max(1.0, min(float(max_lev), phase_lev_cap) * caution_mult)

        chosen = None
        # 1) Stage 3 Bull Breakout (8x 2-Gun Long)
        if fire_long or fire_gun1:
            lev = min(eff_max_lev, 8.0 if fire_long else 5.0)
            stop_px = round(px * 0.93, 0)
            tp_px = round(px * 1.28, 0)
            chosen = {
                "side": "long",
                "name": "Stage 3 Bull Breakout (2-Gun)" if fire_long else "Stage 3 Ignition (Gun 1)",
                "lev": lev,
                "stop": stop_px,
                "tp1": tp_px,
                "marginPct": max_margin_pct,
                "riskPct": risk_pct,
            }
        # 2) Stage 1 Bear Breakdown (4x Bear Short, forbidden in Macro Value Zone)
        elif fire_short and not in_bottom_zone:
            lev = min(eff_max_lev, 4.0)
            stop_px = round(px * 1.10, 0)
            tp_px = round(px * 0.78, 0)
            chosen = {
                "side": "short",
                "name": "Stage 1 Bear Breakdown (4x)",
                "lev": lev,
                "stop": stop_px,
                "tp1": tp_px,
                "marginPct": max_margin_pct,
                "riskPct": risk_pct,
            }
        # 3) Phase 1 Q1 Extreme-Fear Macro Swing Long (3x)
        elif p_num == 1 and in_bottom_zone and (fng_value is not None and fng_value <= 20) and quintile == "Q1" and risk_level == "NORMAL":
            lev = min(eff_max_lev, 3.0)
            stop_px = round(min(iron_floor_px * 0.96, px * 0.91), 0)
            tp_px = round(max(right_rev_px, px * 1.10), 0)
            chosen = {
                "side": "long",
                "name": "Q1 Extreme-Fear Swing (3x)",
                "lev": lev,
                "stop": stop_px,
                "tp1": tp_px,
                "marginPct": 0.20,
                "riskPct": 0.06,
            }
        # 4) 4H Structural Sniper (within +/-1% of top 4H zone)
        elif setups_4h:
            top_s = setups_4h[0]
            z_lo, z_hi = float(top_s["zoneLo"]) * 0.99, float(top_s["zoneHi"]) * 1.01
            if z_lo <= px <= z_hi:
                lev = min(eff_max_lev, float(top_s.get("safeLev", eff_max_lev)))
                chosen = {
                    "side": top_s["side"],
                    "name": top_s["name"],
                    "lev": lev,
                    "stop": round(float(top_s["stop"]), 0),
                    "tp1": round(float(top_s["tp1"]), 0),
                    "marginPct": min(max_margin_pct, 0.15),
                    "riskPct": min(risk_pct, 0.03),
                }

        if not chosen:
            return open_pos, cash_val, total_fees_val

        stop_pct = abs(px - chosen["stop"]) / px if px > 0 else 0.0
        if stop_pct <= 0.005:
            return open_pos, cash_val, total_fees_val

        lev = max(1.0, chosen["lev"])
        risk_budget = eq_val * chosen["riskPct"]
        notional_by_risk = risk_budget / (stop_pct + 0.004)
        # Keep >= 95% of free cash available for margin+fee
        max_margin = min(eq_val * chosen["marginPct"], cash_val / (1.0 + lev * perp_side_fee) * 0.98)
        notional = min(notional_by_risk, max_margin * lev)
        # In Phase 1 Q1 Extreme-Fear Swing, enforce at least ~20% margin when cash allows
        if chosen["name"] == "Q1 Extreme-Fear Swing (3x)" and cash_val >= 205.0:
            notional = min(eq_val * 0.20 * lev, max_margin * lev)

        if notional < 25.0:
            return open_pos, cash_val, total_fees_val

        margin = notional / lev
        entry_fee = notional * perp_side_fee
        if cash_val < (margin + entry_fee):
            return open_pos, cash_val, total_fees_val

        qty = notional / px
        cash_val -= (margin + entry_fee)
        total_fees_val += entry_fee
        liq_px = est_liq_price(chosen["side"], px, lev)
        open_pos = {
            "side": chosen["side"],
            "name": chosen["name"],
            "entryPrice": round(px, 2),
            "stop": float(chosen["stop"]),
            "tp1": float(chosen["tp1"]),
            "liqPrice": liq_px,
            "leverage": round(lev, 1),
            "marginUsd": round(margin, 2),
            "notionalUsd": round(notional, 2),
            "btcQty": round(qty, 6),
            "entryFeeUsd": round(entry_fee, 4),
            "openedDate": today_utc,
            "beMoved": False,
        }
        trades_list.insert(0, {
            "date": today_utc,
            "timeUtc": now_iso,
            "action": f"PERP {chosen['side'].upper()} ({lev:.0f}x)",
            "side": chosen["side"],
            "price": round(px, 2),
            "sizeUsd": round(notional, 2),
            "btcQty": round(qty, 6),
            "feeUsd": round(entry_fee, 2),
            "pnlUsd": None,
            "note": f"{chosen['name']} | SL ${chosen['stop']:,.0f} · TP ${chosen['tp1']:,.0f}",
        })
        return open_pos, cash_val, total_fees_val

    state = None
    if os.path.exists(CHALLENGE_LEDGER_PATH):
        try:
            with open(CHALLENGE_LEDGER_PATH, "r", encoding="utf-8") as f:
                state = json.load(f)
        except Exception:
            state = None

    if not state or not isinstance(state, dict) or state.get("engineVersion") != ENGINE_VER:
        start_date = "2026-12-20"
        target_pct = eff_spot_target(start_cap)
        buy_notional = round(start_cap * (target_pct / 100.0), 4)
        spot_fee = round(buy_notional * spot_fee_rate, 4)
        spot_btc = buy_notional / px if px > 0 else 0.0
        cash_usd = round(start_cap - buy_notional - spot_fee, 4)
        total_fees = spot_fee
        trades = []
        if buy_notional > 0:
            trades.append({
                "date": today_utc,
                "timeUtc": now_iso,
                "action": "SPOT BUY",
                "side": "spot",
                "price": round(px, 2),
                "sizeUsd": round(buy_notional, 2),
                "btcQty": round(spot_btc, 6),
                "feeUsd": round(spot_fee, 2),
                "pnlUsd": None,
                "note": f"Sprint V2 Day 1: {target_pct}% Spot core (Iron Floor ${iron_floor_px:,.0f})",
            })
        open_perp, cash_usd, total_fees = maybe_open_perp(start_cap, cash_usd, None, trades, total_fees)
        state = {
            "engineVersion": ENGINE_VER,
            "startDate": start_date,
            "startCapitalUsd": start_cap,
            "targetCapitalUsd": target_cap,
            "milestones": milestones,
            "cashUsd": round(cash_usd, 4),
            "spotBtc": round(spot_btc, 8),
            "avgSpotEntry": round(px, 2) if spot_btc > 0 else 0.0,
            "openPerp": open_perp,
            "totalFeesPaidUsd": round(total_fees, 4),
            "peakEquityUsd": start_cap,
            "maxDrawdownPct": 0.0,
            "trades": trades,
            "dailySnapshots": [],
        }
    else:
        cash_usd = float(state.get("cashUsd", start_cap))
        spot_btc = float(state.get("spotBtc", 0.0))
        avg_spot_entry = float(state.get("avgSpotEntry", px))
        total_fees = float(state.get("totalFeesPaidUsd", 0.0))
        open_perp = state.get("openPerp")
        trades = state.get("trades", [])

        # 1) Manage open paper-trade Perp position (BE move at +12% leveraged ROI, close on SL / TP1)
        if open_perp:
            side = open_perp["side"]
            entry_px = float(open_perp["entryPrice"])
            qty = float(open_perp["btcQty"])
            margin = float(open_perp["marginUsd"])
            lev = max(1.0, float(open_perp.get("leverage", 1.0)))
            gross_pnl = (px - entry_px) * qty if side == "long" else (entry_px - px) * qty
            roi_pct = (gross_pnl / margin * 100.0) if margin > 0 else 0.0

            if not open_perp.get("beMoved") and roi_pct >= 12.0:
                open_perp["stop"] = round(entry_px * (1.004 if side == "long" else 0.996), 0)
                open_perp["beMoved"] = True

            stop_px = float(open_perp["stop"])
            tp_px = float(open_perp["tp1"])
            hit_stop = (px <= stop_px) if side == "long" else (px >= stop_px)
            hit_tp = (px >= tp_px) if side == "long" else (px <= tp_px)
            if hit_stop or hit_tp:
                exit_notional = qty * px
                exit_fee = exit_notional * perp_side_fee
                net_pnl = gross_pnl - exit_fee - float(open_perp.get("entryFeeUsd", 0.0))
                cash_usd = max(0.0, cash_usd + margin + gross_pnl - exit_fee)
                total_fees += exit_fee
                trades.insert(0, {
                    "date": today_utc,
                    "timeUtc": now_iso,
                    "action": f"CLOSE {side.upper()} ({'TP1' if hit_tp else 'STOP'})",
                    "side": side,
                    "price": round(px, 2),
                    "sizeUsd": round(exit_notional, 2),
                    "btcQty": round(qty, 6),
                    "feeUsd": round(exit_fee, 2),
                    "pnlUsd": round(net_pnl, 2),
                    "note": f"{open_perp.get('name', 'Perp')} closed @ {'TP1' if hit_tp else 'Stop'} (entry ${entry_px:,.0f})",
                })
                open_perp = None

        # Current equity before rebalance
        perp_eq = 0.0
        if open_perp:
            qty = float(open_perp["btcQty"])
            entry_px = float(open_perp["entryPrice"])
            u_pnl = (px - entry_px) * qty if open_perp["side"] == "long" else (entry_px - px) * qty
            perp_eq = max(0.0, float(open_perp["marginUsd"]) + u_pnl)
        spot_val = spot_btc * px
        eq_now = max(0.0, cash_usd + spot_val + perp_eq)
        cur_spot_pct = (spot_val / eq_now * 100.0) if eq_now > 0 else 0.0

        # 2) Rebalance Spot Core only when drift >= 5%
        target_pct = eff_spot_target(eq_now)
        if eq_now > 0 and abs(target_pct - cur_spot_pct) >= 5.0:
            target_spot_val = eq_now * (target_pct / 100.0)
            diff_usd = target_spot_val - spot_val
            if diff_usd > 10.0 and cash_usd > 10.0:
                buy_usd = min(diff_usd, cash_usd / (1.0 + spot_fee_rate))
                fee = buy_usd * spot_fee_rate
                add_btc = buy_usd / px
                new_total_btc = spot_btc + add_btc
                avg_spot_entry = ((spot_btc * avg_spot_entry) + (add_btc * px)) / new_total_btc if new_total_btc > 0 else px
                spot_btc = new_total_btc
                cash_usd -= (buy_usd + fee)
                total_fees += fee
                trades.insert(0, {
                    "date": today_utc,
                    "timeUtc": now_iso,
                    "action": "SPOT BUY",
                    "side": "spot",
                    "price": round(px, 2),
                    "sizeUsd": round(buy_usd, 2),
                    "btcQty": round(add_btc, 6),
                    "feeUsd": round(fee, 2),
                    "pnlUsd": None,
                    "note": f"Rebalanced Spot {cur_spot_pct:.0f}% → {target_pct}%",
                })
            elif diff_usd < -10.0 and spot_btc > 0:
                sell_btc = min(spot_btc, abs(diff_usd) / px)
                sell_usd = sell_btc * px
                fee = sell_usd * spot_fee_rate
                realized = (px - avg_spot_entry) * sell_btc - fee
                spot_btc -= sell_btc
                cash_usd += (sell_usd - fee)
                total_fees += fee
                trades.insert(0, {
                    "date": today_utc,
                    "timeUtc": now_iso,
                    "action": "SPOT SELL",
                    "side": "spot",
                    "price": round(px, 2),
                    "sizeUsd": round(sell_usd, 2),
                    "btcQty": round(sell_btc, 6),
                    "feeUsd": round(fee, 2),
                    "pnlUsd": round(realized, 2),
                    "note": f"Rebalanced Spot {cur_spot_pct:.0f}% → {target_pct}%",
                })

        # 3) Try opening Active Leveraged Sleeve if flat
        open_perp, cash_usd, total_fees = maybe_open_perp(eq_now, cash_usd, open_perp, trades, total_fees)

        state["cashUsd"] = round(cash_usd, 4)
        state["spotBtc"] = round(spot_btc, 8)
        state["avgSpotEntry"] = round(avg_spot_entry, 2)
        state["openPerp"] = open_perp
        state["totalFeesPaidUsd"] = round(total_fees, 4)
        state["trades"] = trades[:30]

    # Mark-to-market summary
    cash_usd = float(state["cashUsd"])
    spot_btc = float(state["spotBtc"])
    spot_val = round(spot_btc * px, 2)
    open_perp = state.get("openPerp")
    perp_unreal = 0.0
    perp_unreal_pct = 0.0
    perp_val = 0.0
    perp_notional_signed = 0.0
    enriched_perp = None
    if open_perp:
        qty = float(open_perp["btcQty"])
        entry_px = float(open_perp["entryPrice"])
        margin = float(open_perp["marginUsd"])
        perp_unreal = (px - entry_px) * qty if open_perp["side"] == "long" else (entry_px - px) * qty
        perp_unreal_pct = (perp_unreal / margin * 100.0) if margin > 0 else 0.0
        perp_val = max(0.0, margin + perp_unreal)
        sign = 1.0 if open_perp["side"] == "long" else -1.0
        perp_notional_signed = sign * qty * px
        enriched_perp = dict(open_perp)
        enriched_perp["unrealPnlUsd"] = round(perp_unreal, 2)
        enriched_perp["unrealPnlPct"] = round(perp_unreal_pct, 2)
        enriched_perp["markPrice"] = round(px, 2)
        enriched_perp["liqPrice"] = open_perp.get("liqPrice") or est_liq_price(open_perp["side"], entry_px, open_perp.get("leverage", 1.0))

    equity = round(cash_usd + spot_val + perp_val, 2)
    start_cap = float(state.get("startCapitalUsd", 1000.0))
    target_cap = float(state.get("targetCapitalUsd", 1000000.0))
    total_ret_pct = round((equity / start_cap - 1.0) * 100.0, 2) if start_cap > 0 else 0.0
    eff_exposure_x = round((spot_val + perp_notional_signed) / equity, 2) if equity > 0 else 0.0

    peak_eq = max(float(state.get("peakEquityUsd", start_cap)), equity)
    cur_dd = (equity / peak_eq - 1.0) * 100.0 if peak_eq > 0 else 0.0
    max_dd = min(float(state.get("maxDrawdownPct", 0.0)), cur_dd)

    state["peakEquityUsd"] = round(peak_eq, 2)
    state["maxDrawdownPct"] = round(max_dd, 2)

    dt_start = datetime.strptime(state["startDate"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    dt_today = datetime.strptime(today_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    day_num = max(1, (dt_today - dt_start).days + 1)

    p_num, p_label, _, _, _ = phase_params(equity)
    spot_alloc_pct = round((spot_val / equity) * 100.0, 1) if equity > 0 else 0.0
    cash_alloc_pct = round((cash_usd / equity) * 100.0, 1) if equity > 0 else 0.0
    perp_alloc_pct = round((perp_val / equity) * 100.0, 1) if equity > 0 else 0.0

    log_prog = clamp(
        (math.log10(max(equity, 1.0)) - math.log10(start_cap))
        / max(0.01, math.log10(target_cap) - math.log10(start_cap))
        * 100.0,
        0.0,
        100.0,
    )
    next_ms = next((m for m in milestones if m > max(equity, start_cap)), int(target_cap))

    if enriched_perp:
        next_trigger = (
            f"SL ${enriched_perp['stop']:,.0f} · TP ${enriched_perp['tp1']:,.0f} · Liq ${enriched_perp['liqPrice']:,.0f}"
        )
    else:
        next_trigger = (
            f"Floor ${iron_floor_px:,.0f} · Rev ${right_rev_px:,.0f} · Flip ${nearest_flip_px:,.0f}"
        )

    snaps = [s for s in state.get("dailySnapshots", []) if s.get("date") != today_utc]
    snaps.append({
        "date": today_utc,
        "day": day_num,
        "btcPrice": round(px, 2),
        "equityUsd": equity,
        "retPct": total_ret_pct,
        "spotAllocPct": spot_alloc_pct,
        "exposureX": eff_exposure_x,
    })
    snaps = sorted(snaps, key=lambda x: x["date"])[-365:]
    state["dailySnapshots"] = snaps

    os.makedirs(os.path.dirname(CHALLENGE_LEDGER_PATH), exist_ok=True)
    with open(CHALLENGE_LEDGER_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)

    return {
        "engineVersion": ENGINE_VER,
        "startDate": state["startDate"],
        "dayNumber": day_num,
        "phaseNum": p_num,
        "phaseLabel": p_label,
        "startCapitalUsd": start_cap,
        "targetCapitalUsd": target_cap,
        "equityUsd": equity,
        "totalRetPct": total_ret_pct,
        "effectiveExposureX": eff_exposure_x,
        "spotValueUsd": spot_val,
        "spotBtc": round(spot_btc, 6),
        "avgSpotEntry": state["avgSpotEntry"],
        "spotAllocPct": spot_alloc_pct,
        "cashUsd": round(cash_usd, 2),
        "cashAllocPct": cash_alloc_pct,
        "perpAllocPct": perp_alloc_pct,
        "openPerp": enriched_perp,
        "perpUnrealPnlUsd": round(perp_unreal, 2),
        "perpUnrealPnlPct": round(perp_unreal_pct, 2),
        "peakEquityUsd": state["peakEquityUsd"],
        "maxDrawdownPct": state["maxDrawdownPct"],
        "totalFeesPaidUsd": round(float(state["totalFeesPaidUsd"]), 2),
        "logProgressPct": round(log_prog, 2),
        "milestones": milestones,
        "nextMilestoneUsd": next_ms,
        "nextTriggerText": next_trigger,
        "updatedAtUtc": now_iso,
        "trades": state["trades"][:10],
        "dailySnapshots": snaps[-30:],
        "githubLedgerUrl": "https://github.com/wangjianjun177-beep/ironfloor-quant/commits/main/data/challenge_ledger.json",
    }


if __name__ == "__main__":
    run()
