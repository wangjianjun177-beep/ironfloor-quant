# IronFloor Quant — Systematic BTC Spot & Perp Playbook Dashboard

Pure-English, zero-server-cost automated BTC market dashboard, exact trigger levels monitor, net-of-fee strategy leaderboard, X daily card renderer, and Email threshold alerter.

## Architecture (100% Free Cloud Stack)
- **Data Engine** (`scripts/fetch_and_calc.py`): Zero-pip stdlib Python fetching free public APIs (`OKX → Kraken → Coinbase` waterfall + Yahoo Finance `^VIX`/`^NDX` + Polymarket Gamma + Fear & Greed), stitched with 5,300+ days of historical BTC OHLCV (`2012-06-01` onward).
- **X Daily Card & Brand Kit** (`scripts/render_x_card.py`): Renders `docs/cards/daily_card.png` (1200×675) and `docs/cards/daily_tweet.txt`.
- **Threshold Email Alerts** (`scripts/send_email_alert.py`): Dispatches alerts via Resend API on Regime Flip, Risk Gate Escalation, Q1/Q5 Valuation Crossing, or Sunday Weekly Digest.
- **Frontend** (`docs/`): Zero-dependency static HTML/CSS/JS with `Dark / Light / System` theme toggle, inline SVG charts, and interactive calculators. Deploy `docs/` directly on **Cloudflare Pages**.
- **Automation** (`.github/workflows/update.yml`): Runs UTC 00:05 daily + every 4 hours on GitHub Actions.

## Local Run
```bash
python3 scripts/fetch_and_calc.py
python3 scripts/render_x_card.py
python3 -m http.server 8765 --directory docs
```

## GitHub Secrets (for Email Alerts)
- `RESEND_API_KEY`
- `ALERT_FROM_EMAIL`
- `ALERT_TO_EMAILS`

*Disclaimer: For informational and statistical research purposes only. Not financial advice.*
