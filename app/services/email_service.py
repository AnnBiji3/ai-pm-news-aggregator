"""
Email service.

Sends the daily digest to your inbox using Resend's HTTPS API.
(Render's free plan blocks normal SMTP email ports, so we use an HTTPS email API instead.)

The email is built as real HTML with inline styles (Gmail ignores most other styling),
plus a plain-text version for email apps that don't show HTML.
"""

import os
from html import escape

import resend
from dotenv import load_dotenv

from app.agent.digest import format_text

load_dotenv()  # reads RESEND_API_KEY and DIGEST_TO_EMAIL from .env

resend.api_key = os.getenv("RESEND_API_KEY")
TO_EMAIL = os.getenv("DIGEST_TO_EMAIL")
FROM_EMAIL = "AI & PM Digest <onboarding@resend.dev>"  # Resend's test sender, fine for your own inbox

# Colours and fonts in one place, so the look is easy to change
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
INK, MUTED, LINK, LINE, TINT = "#1a1a1a", "#6b6b6b", "#1a56db", "#e5e5e5", "#f4f6fa"


def render_item(number: int, item: dict) -> str:
    """One digest item: bold linked title, source, snippet, why-it-matters box, related links."""
    parts = [
        f'<p style="margin:0 0 4px;font-size:16px;font-weight:600;line-height:1.4;">'
        f'{number}. <a href="{escape(item["url"])}" style="color:{LINK};text-decoration:none;">'
        f'{escape(item["title"])}</a></p>',
        f'<p style="margin:0 0 8px;font-size:13px;color:{MUTED};">{escape(item["source"])}</p>',
        f'<p style="margin:0 0 10px;font-size:15px;line-height:1.55;color:{INK};">{escape(item["snippet"])}</p>',
    ]
    if item["why"]:
        parts.append(
            f'<p style="margin:0 0 10px;padding:10px 12px;background:{TINT};border-radius:6px;'
            f'font-size:14px;line-height:1.5;color:{INK};">'
            f'<strong>💡 Why it matters:</strong> {escape(item["why"])}</p>'
        )
    for other in item["related"]:
        parts.append(
            f'<p style="margin:0 0 6px;font-size:13px;color:{MUTED};">📎 Also read: '
            f'<a href="{escape(other["url"])}" style="color:{LINK};">{escape(other["title"])}</a> '
            f'({escape(other["source"])})</p>'
        )
    return f'<div style="margin:0 0 26px;">{"".join(parts)}</div>'


def render_section(title: str, items: list[dict]) -> str:
    """A section heading with its items, or a short note when the section is empty."""
    heading = (
        f'<h2 style="margin:32px 0 18px;padding-bottom:8px;border-bottom:2px solid {LINE};'
        f'font-size:19px;color:{INK};">{title}</h2>'
    )
    if not items:
        return heading + f'<p style="color:{MUTED};">Nothing new in this section today.</p>'
    return heading + "".join(render_item(n, item) for n, item in enumerate(items, start=1))


def render_health(issues: list[str]) -> str:
    """A small warning box listing today's source problems. Nothing at all when everything worked."""
    if not issues:
        return ""
    items = "".join(f'<li style="margin:0 0 4px;">{escape(issue)}</li>' for issue in issues)
    return (
        f'<div style="margin:28px 0 0;padding:12px 14px;border:1px solid #f0c36d;background:#fff8e6;'
        f'border-radius:6px;font-size:13px;line-height:1.5;color:{INK};">'
        f'<strong>⚠️ Source health</strong>'
        f'<ul style="margin:6px 0 0;padding-left:18px;">{items}</ul></div>'
    )


def render_html(data: dict) -> str:
    """The whole email as HTML."""
    body = [
        f'<h1 style="margin:0 0 6px;font-size:22px;color:{INK};">📰 Your AI &amp; PM Daily Digest</h1>',
        f'<p style="margin:0 0 16px;font-size:14px;color:{MUTED};">{escape(data["date"])}</p>',
    ]
    if data["intro"]:
        body.append(f'<p style="margin:0;font-size:15px;line-height:1.55;color:{INK};">{escape(data["intro"])}</p>')

    if data["ai"] or data["pm"]:
        body.append(render_section("🤖 AI News", data["ai"]))
        body.append(render_section("🧭 PM Insights", data["pm"]))
    else:
        body.append(f'<p style="color:{MUTED};">No new articles since your last digest.</p>')

    if data.get("agent_read"):
        count = len(data["agent_read"])
        body.append(
            f'<p style="margin:28px 0 0;font-size:13px;color:{MUTED};">'
            f"🔎 The research agent read {count} full article{'s' if count != 1 else ''} for this digest.</p>"
        )
    body.append(render_health(data.get("health") or []))
    body.append(
        f'<p style="margin:32px 0 0;padding-top:12px;border-top:1px solid {LINE};font-size:12px;color:{MUTED};">'
        "Picked and summarized by your AI &amp; PM News Aggregator.</p>"
    )
    return (
        f'<div style="background:#ffffff;padding:24px 16px;">'
        f'<div style="max-width:640px;margin:0 auto;font-family:{FONT};">{"".join(body)}</div></div>'
    )


def send_digest(data: dict) -> str:
    """Email the digest. Returns Resend's email id so you can find it in the Resend dashboard."""
    if not resend.api_key or not TO_EMAIL:
        raise RuntimeError("RESEND_API_KEY or DIGEST_TO_EMAIL is missing from .env")

    result = resend.Emails.send(
        {
            "from": FROM_EMAIL,
            "to": [TO_EMAIL],
            "subject": f"Your AI & PM Daily Digest: {data['date']}",
            "text": format_text(data),
            "html": render_html(data),
        }
    )
    return result["id"]


if __name__ == "__main__":
    # Test: build a digest (1 Gemini request) and email it
    from app.agent.digest import build_digest_data

    digest = build_digest_data()  # a test email: articles are NOT marked as sent
    email_id = send_digest(digest)
    print(f"Digest emailed to {TO_EMAIL} (Resend id: {email_id})")