"""
email_alerts.py
---------------
Sends you an email when a HIGH-importance news item shows up.

The important function is `run_alert_check()`. It:
  1. Fetches and rates all watchlist news (reusing app/news.py).
  2. Keeps only HIGH-importance items we have NOT already emailed about
     (we track this in the `alerted_news` table so you don't get duplicates).
  3. Sends one summary email via Resend.
  4. Marks those items as alerted.

You can trigger it three ways:
  * As a script (great for a scheduler / cron):   python -m app.email_alerts
  * From the API:                                  POST /api/run-alerts
  * By importing run_alert_check() somewhere else.
"""

import asyncio

import httpx

from app import database, news
from app.config import (
    ALERT_EMAIL_FROM,
    ALERT_EMAIL_TO,
    RESEND_API_KEY,
)

RESEND_ENDPOINT = "https://api.resend.com/emails"


async def send_email(subject: str, html_body: str) -> None:
    """Send one email through Resend's HTTP API."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            RESEND_ENDPOINT,
            headers={"Authorization": f"Bearer {RESEND_API_KEY}"},
            json={
                "from": ALERT_EMAIL_FROM,
                "to": [ALERT_EMAIL_TO],
                "subject": subject,
                "html": html_body,
            },
        )
        response.raise_for_status()


def _build_html(high_items: list[dict]) -> str:
    """Turn the list of HIGH items into a simple HTML email body."""
    rows = []
    for item in high_items:
        rows.append(
            f"""
            <li style="margin-bottom:14px">
              <strong>{item['ticker']}</strong> —
              <a href="{item['url']}">{item['headline']}</a><br/>
              <span style="color:#555">{item['reason']}</span><br/>
              <span style="color:#999;font-size:12px">{item['source']}</span>
            </li>
            """
        )
    return (
        "<h2>🚨 High-importance stock news</h2>"
        f"<p>{len(high_items)} new item(s) flagged HIGH:</p>"
        f"<ul>{''.join(rows)}</ul>"
    )


async def send_test_email() -> dict:
    """
    Send one sample email right now, so you can confirm Resend is wired up
    without waiting for real HIGH-importance news to appear.
    Returns a small status dict the API/CLI can show.
    """
    missing = []
    if not RESEND_API_KEY:
        missing.append("RESEND_API_KEY")
    if not ALERT_EMAIL_TO:
        missing.append("ALERT_EMAIL_TO")
    if missing:
        return {"status": "not_configured", "missing": missing}

    try:
        await send_email(
            subject="✅ Stock Monitor test email",
            html_body=(
                "<h2>It works!</h2>"
                "<p>Your Stock Monitor email alerts are configured correctly. "
                "Real alerts will arrive here when a HIGH-importance headline "
                "appears.</p>"
            ),
        )
    except Exception as exc:  # noqa: BLE001 — return the reason so you can fix it
        return {"status": "error", "detail": str(exc)}

    return {"status": "sent", "to": ALERT_EMAIL_TO}


async def run_alert_check() -> dict:
    """
    The schedulable function. Returns a small summary dict describing what it did,
    e.g. {"status": "sent", "count": 2} or {"status": "no_new_high"}.
    """
    # Guard: make sure email is configured before doing any work.
    missing = []
    if not RESEND_API_KEY:
        missing.append("RESEND_API_KEY")
    if not ALERT_EMAIL_TO:
        missing.append("ALERT_EMAIL_TO")
    if missing:
        return {"status": "not_configured", "missing": missing}

    # Reuse the same fetch+rate pipeline the website uses.
    result = await news.get_rated_news()

    # Keep only HIGH items we haven't already emailed about.
    new_high = [
        item
        for item in result["items"]
        if item["importance"] == "HIGH" and not database.was_alerted(item["news_id"])
    ]

    if not new_high:
        return {"status": "no_new_high", "errors": result["errors"]}

    # Send a single digest email.
    await send_email(
        subject=f"📈 {len(new_high)} high-importance stock alert(s)",
        html_body=_build_html(new_high),
    )

    # Mark them so the next run won't email them again.
    for item in new_high:
        database.mark_alerted(item["news_id"])

    return {"status": "sent", "count": len(new_high), "errors": result["errors"]}


# --- Allow running directly as a script: `python -m app.email_alerts` ------
if __name__ == "__main__":
    # init_db() makes sure tables exist if this runs before the web server has.
    database.init_db()
    summary = asyncio.run(run_alert_check())
    print("Alert check result:", summary)
