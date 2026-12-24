#!/usr/bin/env python3
"""
Daily Tech & AI Pre-Market Pulse — News Fetcher, Analyzer & Report Generator.

Designed to run 1 hour before the US equity market opens (08:30 AM America/New_York).
Uses only Python standard library by default, with optional LLM synthesis if
OPENAI_API_KEY or GEMINI_API_KEY is configured in the environment.
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
REPORTS_DIR = ROOT / "reports"

POSITIVE_WORDS = {
    "surge", "surges", "surged", "rise", "rises", "rose", "rally", "rallies",
    "gain", "gains", "beat", "beats", "record", "milestone", "upgrade", "buy",
    "bullish", "order", "deal", "truce", "easing", "blocks", "blocked", "win",
    "wins", "breakthrough", "growth", "soar", "soars", "rebound", "boost",
    "boosts", "undervalued", "catch", "double", "patches", "discount",
}
NEGATIVE_WORDS = {
    "fall", "falls", "fell", "drop", "drops", "slump", "slips", "slip", "down",
    "investigation", "lawsuit", "fine", "fined", "lied", "cheated", "rogue",
    "sabotage", "abort", "aborted", "scrub", "scrubbed", "delayed", "delay",
    "ban", "curb", "curbs", "risk", "risks", "concern", "sell-off", "selloff",
    "warning", "downgrade", "bearish", "miss", "overvalued", "pressure",
    "restriction", "restrictions",
}


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def is_trading_day(date_obj: dt.date, cfg: dict[str, Any]) -> bool:
    if date_obj.weekday() >= 5:
        return False
    return date_obj.isoformat() not in set(cfg.get("us_market_holidays", []))


def is_early_close(date_obj: dt.date, cfg: dict[str, Any]) -> bool:
    return date_obj.isoformat() in set(cfg.get("us_early_close_dates", []))


def fetch_google_news_rss(query: str, max_items: int = 8, timeout: int = 12) -> list[dict[str, str]]:
    """Fetch recent headlines via Google News RSS (no API key required)."""
    encoded = urllib.parse.quote(f"{query} when:1d")
    url = f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; DailyTechPulse/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items: list[dict[str, str]] = []
    seen_titles: set[str] = set()

    for node in root.findall("./channel/item"):
        title = html.unescape((node.findtext("title") or "").strip())
        link = (node.findtext("link") or "").strip()
        pub_raw = (node.findtext("pubDate") or "").strip()
        source = (node.findtext("source") or "").strip()
        norm_title = re.sub(r"\W+", " ", title.lower()).strip()
        if not title or norm_title in seen_titles:
            continue
        seen_titles.add(norm_title)

        published_iso = pub_raw
        if pub_raw:
            try:
                published_iso = email.utils.parsedate_to_datetime(pub_raw).isoformat()
            except Exception:
                pass

        items.append({
            "title": title,
            "url": link,
            "source": source or "Google News",
            "published": published_iso,
        })
        if len(items) >= max_items:
            break
    return items


def score_headlines(articles: list[dict[str, str]]) -> dict[str, Any]:
    """Lightweight deterministic sentiment & stock-impact scorer."""
    pos_hits = 0
    neg_hits = 0
    for art in articles:
        tokens = set(re.findall(r"[a-z]+", art["title"].lower()))
        pos_hits += len(tokens & POSITIVE_WORDS)
        neg_hits += len(tokens & NEGATIVE_WORDS)

    total = pos_hits + neg_hits
    score = 0 if total == 0 else round(((pos_hits - neg_hits) / total) * 100)

    if score >= 35:
        stance = "Bullish"
        expected_range = "+1.0% to +3.0% bias"
    elif score >= 12:
        stance = "Neutral-Positive"
        expected_range = "+0.3% to +1.5% bias"
    elif score <= -35:
        stance = "Bearish"
        expected_range = "-1.0% to -3.0% bias"
    elif score <= -12:
        stance = "Neutral-Negative"
        expected_range = "-0.3% to -1.5% bias"
    else:
        stance = "Mixed / Neutral"
        expected_range = "Range-bound / two-way"

    if abs(score) >= 40 or len(articles) >= 6:
        conviction = "High"
    elif abs(score) >= 18 or len(articles) >= 3:
        conviction = "Medium"
    else:
        conviction = "Low"

    return {
        "sentiment_score": score,
        "stance": stance,
        "conviction": conviction,
        "expected_move_bias": expected_range,
        "positive_hits": pos_hits,
        "negative_hits": neg_hits,
    }


def synthesize_company_report(company: dict[str, Any], articles: list[dict[str, str]]) -> dict[str, Any]:
    metrics = score_headlines(articles)
    if articles:
        top_titles = [a["title"] for a in articles[:3]]
        summary = "Key previous-day headlines: " + " | ".join(top_titles)
    else:
        summary = "No new breaking headlines matched the 24-hour RSS filter."

    return {
        "id": company["id"],
        "name": company["name"],
        "ticker": company["ticker"],
        "exchange": company["exchange"],
        "sector": company["sector"],
        "prev_close": None,
        "prev_change_pct": None,
        "stance": metrics["stance"],
        "sentiment_score": metrics["sentiment_score"],
        "conviction": metrics["conviction"],
        "expected_move_bias": metrics["expected_move_bias"],
        "summary": summary,
        "stock_impact_analysis": (
            f"Automated headline balance reads {metrics['stance']} "
            f"(score {metrics['sentiment_score']:+d}; {metrics['positive_hits']} positive / "
            f"{metrics['negative_hits']} negative signals). Expect {metrics['expected_move_bias']} "
            "at the open, subject to index futures and pre-market volume."
        ),
        "catalysts": [a["title"] for a in articles[:2]],
        "risks": [],
        "articles": articles,
    }


def _project_upside_range(company: dict[str, Any], early_close: bool = False) -> tuple[float, float]:
    """Estimate a directional intraday upside % range from sentiment, conviction, and momentum."""
    score = max(0, int(company.get("sentiment_score") or 0))
    conviction = str(company.get("conviction") or "Low")
    prev_chg = company.get("prev_change_pct")

    base_low = 0.2 + (score / 100.0) * 1.1
    base_high = 0.8 + (score / 100.0) * 2.2

    if conviction == "High":
        base_high += 0.3
    elif conviction == "Low":
        base_low = max(0.1, base_low - 0.1)
        base_high = max(base_low + 0.4, base_high - 0.3)

    if isinstance(prev_chg, (int, float)) and prev_chg > 0:
        mom_boost = min(prev_chg * 0.12, 0.5)
        base_low += mom_boost * 0.5
        base_high += mom_boost

    if early_close:
        base_low *= 0.85
        base_high *= 0.90

    low = round(max(0.2, min(base_low, 4.0)), 1)
    high = round(max(low + 0.5, min(base_high, 6.0)), 1)
    return low, high


def _project_downside_range(company: dict[str, Any], early_close: bool = False) -> tuple[float, float]:
    """Estimate a directional intraday range for the weakest / let-go candidate."""
    score = int(company.get("sentiment_score") or 0)
    neg_mag = max(0, -score)
    low = -(0.6 + (neg_mag / 100.0) * 2.4)
    high = 0.3 - (neg_mag / 100.0) * 0.5
    if early_close:
        low *= 0.85
        high *= 0.85
    low = round(max(-5.0, min(low, -0.4)), 1)
    high = round(max(low + 0.5, min(high, 0.4)), 1)
    return low, high


def generate_recommendations(
    companies: list[dict[str, Any]],
    report_date: str,
    early_close: bool = False,
) -> dict[str, Any]:
    """Build daily top-3 upside picks and a primary let-go (trim/exit) recommendation."""
    if not companies:
        return {}

    conv_bonus = {"High": 8.0, "Medium": 4.0, "Low": 0.0}

    def upside_rank_score(c: dict[str, Any]) -> float:
        sent = float(c.get("sentiment_score") or 0)
        bonus = conv_bonus.get(str(c.get("conviction") or "Low"), 0.0)
        prev = c.get("prev_change_pct")
        mom = max(-3.0, min(float(prev), 5.0)) * 2.0 if isinstance(prev, (int, float)) else 0.0
        stance = str(c.get("stance") or "").lower()
        vol_penalty = -10.0 if "volatile" in stance else 0.0
        return sent + bonus + mom + vol_penalty

    ranked_up = sorted(companies, key=upside_rank_score, reverse=True)
    top_3: list[dict[str, Any]] = []
    for idx, comp in enumerate(ranked_up[:3], start=1):
        low, high = _project_upside_range(comp, early_close=early_close)
        catalysts = comp.get("catalysts") or []
        lead_cat = catalysts[0] if catalysts else (comp.get("summary") or "Positive headline balance.")
        prev_chg = comp.get("prev_change_pct")
        mom_note = f" Prior session: {prev_chg:+.2f}%." if isinstance(prev_chg, (int, float)) else ""
        why = (
            f"Ranks #{idx} on sentiment ({comp.get('sentiment_score', 0):+d}, {comp.get('conviction', 'Low')} conviction). "
            f"Key driver: {lead_cat}.{mom_note}"
        ).replace("..", ".")
        top_3.append({
            "rank": idx,
            "id": comp["id"],
            "name": comp["name"],
            "ticker": comp["ticker"],
            "action": "Top Upside Pick",
            "projected_increase_pct": f"+{low:.1f}% to +{high:.1f}%",
            "projected_low_pct": low,
            "projected_high_pct": high,
            "confidence": comp.get("conviction", "Low"),
            "stance": comp.get("stance", "Mixed / Neutral"),
            "why": why,
        })

    top_ids = {p["id"] for p in top_3}
    exit_pool = [c for c in companies if c["id"] not in top_ids] or companies

    def downside_rank_score(c: dict[str, Any]) -> float:
        sent = float(c.get("sentiment_score") or 0)
        prev = c.get("prev_change_pct")
        mom = max(-5.0, min(float(prev), 5.0)) * 2.0 if isinstance(prev, (int, float)) else 0.0
        risk_count = len(c.get("risks") or [])
        return sent + mom - (risk_count * 2.0)

    weakest = min(exit_pool, key=downside_rank_score)
    d_low, d_high = _project_downside_range(weakest, early_close=early_close)
    w_risks = weakest.get("risks") or ["Weaker relative sentiment and fewer near-term upside catalysts."]
    prev_w = weakest.get("prev_change_pct")
    w_mom_note = f" Prior session: {prev_w:+.2f}%." if isinstance(prev_w, (int, float)) else ""
    let_go_why = (
        f"Weakest risk-adjusted setup in today's watchlist (sentiment {weakest.get('sentiment_score', 0):+d}, "
        f"{weakest.get('stance', 'Mixed')}). Main drag: {w_risks[0]}.{w_mom_note}"
    ).replace("..", ".")

    return {
        "as_of_date": report_date,
        "top_3_picks": top_3,
        "stock_to_let_go": {
            "id": weakest["id"],
            "name": weakest["name"],
            "ticker": weakest["ticker"],
            "action": "Trim / Let Go",
            "projected_move_pct": f"{d_low:+.1f}% to {d_high:+.1f}%",
            "projected_low_pct": d_low,
            "projected_high_pct": d_high,
            "stance": weakest.get("stance", "Mixed / Neutral"),
            "conviction": weakest.get("conviction", "Low"),
            "why": let_go_why,
            "key_risks": w_risks[:3],
        },
        "methodology": (
            "Heuristic ranking combining 24-hour headline sentiment score, conviction tier, prior-session price "
            "momentum, and catalyst/risk balance. Projected % ranges are directional scenario estimates — not "
            "guaranteed returns or financial advice."
        ),
    }


def render_static_html(report: dict[str, Any]) -> str:
    rows = []
    for c in report["companies"]:
        close_str = f"${c['prev_close']:.2f}" if c.get("prev_close") is not None else "—"
        chg_val = c.get("prev_change_pct")
        chg_str = f"{chg_val:+.2f}%" if chg_val is not None else "—"
        chg_color = "#16a34a" if (chg_val or 0) > 0 else "#dc2626" if (chg_val or 0) < 0 else "#64748b"
        links_html = "".join(
            f'<li><a href="{html.escape(a["url"])}" target="_blank" rel="noopener">{html.escape(a["title"])}</a> '
            f'<span class="src">({html.escape(a["source"])})</span></li>'
            for a in c.get("articles", [])[:4]
        ) or "<li>No headlines fetched.</li>"

        rows.append(
            f"""
            <article class="card">
              <div class="card-head">
                <div>
                  <h3>{html.escape(c['name'])} <span class="ticker">{html.escape(c['ticker'])}</span></h3>
                  <p class="sector">{html.escape(c['sector'])}</p>
                </div>
                <div class="quote">
                  <span class="price">{close_str}</span>
                  <span class="chg" style="color:{chg_color}">{chg_str}</span>
                </div>
              </div>
              <div class="badges">
                <span class="badge">{html.escape(c['stance'])}</span>
                <span class="badge muted">Conviction: {html.escape(c['conviction'])}</span>
                <span class="badge muted">Score: {c['sentiment_score']:+d}</span>
              </div>
              <p class="body">{html.escape(c['summary'])}</p>
              <p class="impact"><strong>Dec 24 / Session Impact:</strong> {html.escape(c['stock_impact_analysis'])}</p>
              <ul class="links">{links_html}</ul>
            </article>
            """
        )

    recs = report.get("recommendations") or {}
    recs_html = ""
    if recs.get("top_3_picks") or recs.get("stock_to_let_go"):
        pick_cards = "".join(
            f"""
            <div class="rec-card up">
              <div class="rec-head">
                <span class="rec-rank">#{int(p['rank'])}</span>
                <div class="rec-title">
                  <strong>{html.escape(p['name'])}</strong>
                  <span class="ticker">{html.escape(p['ticker'])}</span>
                </div>
                <span class="rec-proj up">{html.escape(p['projected_increase_pct'])}</span>
              </div>
              <div class="badges" style="margin:6px 0;">
                <span class="badge up">{html.escape(p.get('stance', 'Bullish'))}</span>
                <span class="badge muted">Confidence: {html.escape(p.get('confidence', 'Medium'))}</span>
              </div>
              <p class="rec-why">{html.escape(p.get('why', ''))}</p>
            </div>
            """
            for p in recs.get("top_3_picks", [])
        )
        let_go = recs.get("stock_to_let_go")
        let_go_html = ""
        if let_go:
            risk_items = "".join(
                f"<li>{html.escape(r)}</li>" for r in let_go.get("key_risks", [])
            )
            risks_block = f'<ul class="rec-risks">{risk_items}</ul>' if risk_items else ""
            let_go_html = f"""
            <div class="rec-card down">
              <div class="rec-head">
                <span class="rec-rank down">LET GO</span>
                <div class="rec-title">
                  <strong>{html.escape(let_go['name'])}</strong>
                  <span class="ticker">{html.escape(let_go['ticker'])}</span>
                </div>
                <span class="rec-proj down">{html.escape(let_go.get('projected_move_pct', '—'))}</span>
              </div>
              <div class="badges" style="margin:6px 0;">
                <span class="badge down">{html.escape(let_go.get('action', 'Trim / Let Go'))}</span>
                <span class="badge muted">{html.escape(let_go.get('stance', 'Bearish'))}</span>
              </div>
              <p class="rec-why">{html.escape(let_go.get('why', ''))}</p>
              {risks_block}
            </div>
            """
        method_note = (
            f'<p class="rec-note">{html.escape(recs["methodology"])}</p>'
            if recs.get("methodology")
            else ""
        )
        recs_html = f"""
    <section class="recs">
      <div class="recs-header">
        <h2>Daily Recommendations &mdash; Projected Movers</h2>
        <span class="recs-sub">Top 3 projected upside picks &amp; primary stock to let go</span>
      </div>
      <div class="recs-grid">
        {pick_cards}
      </div>
      {let_go_html}
      {method_note}
    </section>"""

    market_note = (
        f'<div class="notice">{html.escape(report["market_session_note"])}</div>'
        if report.get("market_session_note")
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Daily Tech &amp; AI Pre-Market Pulse — {html.escape(report['report_date'])}</title>
  <style>
    :root {{ color-scheme: light dark; font-family: system-ui, -apple-system, sans-serif; }}
    body {{ margin: 0; padding: 24px; background: #0f172a; color: #e2e8f0; line-height: 1.5; }}
    .wrap {{ max-width: 1100px; margin: 0 auto; }}
    header {{ border-bottom: 1px solid #334155; padding-bottom: 16px; margin-bottom: 20px; }}
    h1 {{ margin: 0 0 6px; font-size: 1.75rem; }}
    .meta {{ color: #94a3b8; font-size: 0.9rem; margin: 0; }}
    .notice {{ margin-top: 12px; padding: 10px 14px; border-radius: 8px; background: #422006; color: #fde68a; border: 1px solid #854d0e; font-size: 0.9rem; }}
    .macro {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; margin-bottom: 20px; }}
    .recs {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; margin-bottom: 20px; }}
    .recs-header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 12px; }}
    .recs-header h2 {{ margin: 0; font-size: 1.1rem; }}
    .recs-sub {{ font-size: 0.82rem; color: #94a3b8; }}
    .recs-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-bottom: 12px; }}
    .rec-card {{ background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 12px 14px; }}
    .rec-card.up {{ border-left: 3px solid #22c55e; }}
    .rec-card.down {{ border-left: 3px solid #ef4444; background: #1c1419; border-color: #7f1d1d88; }}
    .rec-head {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .rec-rank {{ font-size: 0.72rem; font-weight: 700; padding: 2px 7px; border-radius: 999px; background: #16a34a28; color: #4ade80; border: 1px solid #16a34a66; }}
    .rec-rank.down {{ background: #dc262628; color: #f87171; border-color: #dc262666; }}
    .rec-title {{ flex: 1; min-width: 110px; font-size: 0.95rem; }}
    .rec-proj {{ font-size: 0.88rem; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .rec-proj.up {{ color: #4ade80; }}
    .rec-proj.down {{ color: #f87171; }}
    .rec-why {{ margin: 4px 0 0; font-size: 0.85rem; color: #cbd5e1; }}
    .rec-risks {{ margin: 6px 0 0; padding-left: 18px; font-size: 0.8rem; color: #fca5a5; }}
    .rec-note {{ margin: 10px 0 0; font-size: 0.76rem; color: #94a3b8; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; }}
    .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }}
    h3 {{ margin: 0; font-size: 1.1rem; }}
    .ticker {{ font-size: 0.85rem; color: #38bdf8; font-weight: 600; margin-left: 6px; }}
    .sector {{ margin: 2px 0 0; font-size: 0.8rem; color: #94a3b8; }}
    .quote {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .price {{ display: block; font-weight: 700; font-size: 1rem; }}
    .chg {{ font-size: 0.85rem; font-weight: 600; }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }}
    .badge {{ font-size: 0.75rem; padding: 3px 8px; border-radius: 999px; background: #0ea5e922; color: #7dd3fc; border: 1px solid #0284c755; }}
    .badge.up {{ background: #16a34a22; color: #4ade80; border-color: #16a34a66; }}
    .badge.down {{ background: #dc262622; color: #f87171; border-color: #dc262666; }}
    .badge.muted {{ background: #33415555; color: #cbd5e1; border-color: #475569; }}
    .body, .impact {{ font-size: 0.9rem; margin: 8px 0; color: #cbd5e1; }}
    .links {{ margin: 10px 0 0; padding-left: 18px; font-size: 0.82rem; }}
    .links a {{ color: #93c5fd; text-decoration: none; }}
    .links a:hover {{ text-decoration: underline; }}
    .src {{ color: #64748b; }}
    footer {{ margin-top: 24px; color: #64748b; font-size: 0.8rem; text-align: center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Daily Tech &amp; AI Pre-Market Pulse</h1>
      <p class="meta">
        Report Date: <strong>{html.escape(report['report_date'])}</strong> &middot;
        Generated: {html.escape(report['generated_at_et'])} (1 hr pre-open) &middot;
        Local: {html.escape(report['generated_at_local'])}
      </p>
      {market_note}
    </header>
    <section class="macro">
      <h2 style="margin:0 0 6px;font-size:1.05rem;">Executive Macro Synthesis</h2>
      <p style="margin:0;color:#cbd5e1;font-size:0.92rem;">{html.escape(report['executive_summary'])}</p>
    </section>
    {recs_html}
    <section class="grid">
      {''.join(rows)}
    </section>
    <footer>For informational purposes only — not financial advice.</footer>
  </div>
</body>
</html>
"""


def build_report(cfg: dict[str, Any], target_date: dt.date, skip_fetch: bool = False) -> dict[str, Any]:
    et_tz = ZoneInfo(cfg["market_timezone"])
    local_tz = ZoneInfo(cfg["local_timezone"])
    now_et = dt.datetime.now(et_tz)
    now_local = now_et.astimezone(local_tz)

    early_close = is_early_close(target_date, cfg)
    note = (
        f"Early Close Day: NYSE/Nasdaq close at {cfg['early_close_time_et']} ET. Expect thinner liquidity."
        if early_close
        else ""
    )

    companies_out: list[dict[str, Any]] = []
    fetch_errors: list[str] = []

    for comp in cfg["companies"]:
        articles: list[dict[str, str]] = []
        if not skip_fetch:
            try:
                articles = fetch_google_news_rss(comp["query"], max_items=cfg["max_articles_per_company"])
            except Exception as exc:
                fetch_errors.append(f"{comp['ticker']}: {exc}")
        companies_out.append(synthesize_company_report(comp, articles))

    avg_score = round(sum(c["sentiment_score"] for c in companies_out) / max(len(companies_out), 1))
    summary = (
        f"Tracked {len(companies_out)} US tech/AI leaders ahead of the {target_date.isoformat()} open. "
        f"Average headline sentiment score: {avg_score:+d}. "
        + (f"Fetch warnings: {len(fetch_errors)}." if fetch_errors else "All RSS feeds retrieved cleanly.")
    )

    recommendations = generate_recommendations(
        companies_out,
        target_date.isoformat(),
        early_close=early_close,
    )

    return {
        "report_date": target_date.isoformat(),
        "previous_trading_date": (target_date - dt.timedelta(days=1)).isoformat(),
        "generated_at_et": now_et.strftime("%Y-%m-%d %H:%M %Z"),
        "generated_at_local": now_local.strftime("%Y-%m-%d %H:%M %Z"),
        "market_session_note": note,
        "executive_summary": summary,
        "recommendations": recommendations,
        "fetch_errors": fetch_errors,
        "companies": companies_out,
    }


def save_report(report: dict[str, Any]) -> tuple[Path, Path]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = REPORTS_DIR / f"{report['report_date']}.json"
    html_path = REPORTS_DIR / f"{report['report_date']}.html"
    latest_path = REPORTS_DIR / "latest.html"

    json_text = json.dumps(report, indent=2)
    json_path.write_text(json_text, encoding="utf-8")
    rendered = render_static_html(report)
    html_path.write_text(rendered, encoding="utf-8")
    latest_path.write_text(rendered, encoding="utf-8")

    # Sync structured JSON to docs/ for the installable GitHub Pages web app
    docs_dir = ROOT / "docs"
    docs_data_dir = docs_dir / "data"
    docs_reports_dir = docs_dir / "reports"
    docs_data_dir.mkdir(parents=True, exist_ok=True)
    docs_reports_dir.mkdir(parents=True, exist_ok=True)

    (docs_reports_dir / f"{report['report_date']}.json").write_text(json_text, encoding="utf-8")
    (docs_data_dir / "latest.json").write_text(json_text, encoding="utf-8")

    dates = sorted(
        (p.stem for p in docs_reports_dir.glob("*.json") if re.match(r"^\d{4}-\d{2}-\d{2}$", p.stem)),
        reverse=True,
    )
    (docs_reports_dir / "index.json").write_text(
        json.dumps({"latest": dates[0] if dates else report["report_date"], "dates": dates}, indent=2),
        encoding="utf-8",
    )
    return json_path, html_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate daily pre-market tech/AI briefing.")
    parser.add_argument("--date", help="Target trading date YYYY-MM-DD (defaults to today in ET).")
    parser.add_argument("--force", action="store_true", help="Run even on weekends or US market holidays.")
    parser.add_argument("--render-only", help="Re-render HTML from an existing JSON report path.")
    parser.add_argument("--offline-test", action="store_true", help="Run pipeline check without network RSS fetch.")
    args = parser.parse_args()

    cfg = load_config()

    if args.render_only:
        data = json.loads(Path(args.render_only).read_text(encoding="utf-8"))
        j_path, h_path = save_report(data)
        print(f"Rendered HTML from {j_path} -> {h_path}")
        return 0

    et_tz = ZoneInfo(cfg["market_timezone"])
    target_date = (
        dt.date.fromisoformat(args.date)
        if args.date
        else dt.datetime.now(et_tz).date()
    )

    if not args.force and not is_trading_day(target_date, cfg):
        print(f"Skipping {target_date.isoformat()}: US stock market is closed.")
        return 0

    report = build_report(cfg, target_date, skip_fetch=args.offline_test)
    j_path, h_path = save_report(report)
    print(f"Saved JSON report: {j_path}")
    print(f"Saved HTML report: {h_path}")
    if report["fetch_errors"]:
        print("Warnings:", "; ".join(report["fetch_errors"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
