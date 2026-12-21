"""Email / Telegram delivery hooks. No-op (logged) when credentials are unset."""
from __future__ import annotations

import logging
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

import requests

log = logging.getLogger("engine.alerts")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _email_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("ALERT_EMAIL_TO"))


def _telegram_configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def send_email(subject: str, body: str) -> str:
    if not _email_configured():
        log.info("email alert skipped: SMTP_HOST / ALERT_EMAIL_TO unset")
        return "skipped"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("ALERT_EMAIL_FROM") or os.environ.get("SMTP_USER") or "reports@localhost"
    msg["To"] = os.environ["ALERT_EMAIL_TO"]
    msg.set_content(body)
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        smtp.starttls()
        user, password = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
        if user and password:
            smtp.login(user, password)
        smtp.send_message(msg)
    return "sent"


def send_telegram(text: str) -> str:
    if not _telegram_configured():
        log.info("telegram alert skipped: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID unset")
        return "skipped"
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = os.environ["TELEGRAM_CHAT_ID"]
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat, "text": text[:3500]},
        timeout=30,
    )
    r.raise_for_status()
    return "sent"


def notify_run(store, product: str, run_date: str, summary: dict[str, Any], failed: bool = False) -> list[dict]:
    """Send at most one success/failure alert per product/date/channel."""
    kind = "failure" if failed else "success"
    alert_key = f"{kind}:{product}:{run_date}"
    subject = f"[{product}] {kind} {run_date}"
    body = (
        f"Product: {product}\nDate: {run_date}\nStatus: {kind}\n"
        f"Signals: {summary.get('signal_counts')}\n"
        f"Sources: {list((summary.get('sources') or {}).keys())}\n"
    )
    results = []
    for channel, sender in (("email", lambda: send_email(subject, body)), ("telegram", lambda: send_telegram(subject + "\n" + body))):
        if store.alert_exists(product, run_date, alert_key, channel):
            results.append({"channel": channel, "status": "duplicate"})
            continue
        try:
            status = sender()
        except Exception as exc:  # noqa: BLE001
            status = f"error:{exc}"
            log.warning("alert %s failed: %s", channel, exc)
        store.record_alert(product, run_date, alert_key, channel, body, _now(), status)
        results.append({"channel": channel, "status": status})
    return results


def notify_failure(store, product: str, run_date: str, error: str) -> list[dict]:
    return notify_run(store, product, run_date, {"error": error}, failed=True)
