# Daily Tech & AI Pre-Market Pulse

An automated daily news briefing platform for 8 major US tech/AI stocks:
**Nvidia (`NVDA`) · Anthropic (`ANT`) · Alphabet-A (`GOOGL`) · Tesla (`TSLA`) · SpaceX (`SPCX`) · Meta (`META`) · Amazon (`AMZN`) · Microsoft (`MSFT`)**

Reports are scheduled for **08:30 AM ET (`America/New_York`)** — exactly **1 hour before the US stock market opens at 09:30 AM ET** — automatically skipping weekends and US market holidays while flagging early-close sessions.

## Seasonal Schedule (Malaysia Time / UTC)

Because the US observes Daylight Saving Time while Malaysia (`MYT`, UTC+8) does not, `scheduler.py` uses `America/New_York` directly:

| Season | US Time (Report) | UTC | Malaysia Time (MYT) |
|---|---|---|---|
| **EST (Nov – Mar)** | 08:30 AM EST | 13:30 UTC | **9:30 PM MYT** |
| **EDT (Mar – Nov)** | 08:30 AM EDT | 12:30 UTC | **8:30 PM MYT** |

## Project Structure

- `config.json` — Tracked companies, RSS queries, market hours, and 2026–2027 US market holidays/early closes.
- `fetch_and_analyze.py` — Fetches previous-day headlines from Google News RSS, scores sentiment & potential intraday stock impact, and writes `reports/YYYY-MM-DD.json`, `reports/YYYY-MM-DD.html`, and `reports/latest.html`.
- `scheduler.py` — DST-aware scheduler supporting `--print-next`, `--cron-guard`, and `--daemon`.
- `.github/workflows/daily_briefing.yml` — Ready-to-use GitHub Actions workflow so reports run in the cloud even when your computer is off.
- `reports/2026-12-24.json` — Live-researched initial briefing covering December 23, 2026 news.

## Quick Commands

```bash
# Check next scheduled 08:30 AM ET run
python3 scheduler.py --print-next

# Run a fresh live RSS fetch and generate today's briefing
python3 fetch_and_analyze.py --force

# Re-render HTML from an existing JSON archive
python3 fetch_and_analyze.py --render-only reports/2026-12-24.json

# Run continuous DST-aware daemon
python3 scheduler.py --daemon
```

## Automating Every Trading Day (08:30 AM ET)

Add this DST-safe cron entry on Linux/macOS:

```cron
30 12,13 * * 1-5 python3 /home/antigravity/daily-tech-pulse/scheduler.py --cron-guard
```

The `--cron-guard` flag checks the live `America/New_York` clock so only the true `08:30 AM ET` hour executes (and skips weekends/US holidays).

*Disclaimer: Briefings are for informational purposes only and do not constitute financial advice.*
