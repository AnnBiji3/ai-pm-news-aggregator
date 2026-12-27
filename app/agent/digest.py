"""
Digest agent (the "editor").

Takes recent articles from the database, asks Gemini to pick the most useful ones
for the reader (based on USER_INSIGHTS), and builds a daily digest with two sections:
AI News and PM Insights. Every item links back to the original source.

It uses ONE Gemini request per digest: all articles go in a single list, using a saved
summary if there is one, or the start of the article text if not. This keeps us well
inside the free tier's daily request limit.
"""

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from google.genai import errors, types
from sqlalchemy import select

from app.agent.summarizer import MODEL, client
from app.database import SessionLocal
from app.models import Article, Source

ITEMS_PER_SECTION = 5
# Backup model, used when the main model is too busy. Set GEMINI_FALLBACK_MODEL in .env to change it.
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-4-neon")
MAX_ARTICLES_IN_PROMPT = 60
# The reader's time zone, so the date in the email matches their calendar.
# GitHub's computers run on UTC, which is already "tomorrow" in the evening in Boston.
READER_TIMEZONE = ZoneInfo(os.getenv("DIGEST_TIMEZONE", "America/New_York"))
TEXT_PER_ARTICLE = 1500  # characters of article text sent when there's no saved summary

# Who the digest is for. Edit this to change what the editor picks.
USER_INSIGHTS = """The reader is a graduate student in Engineering Management at Northeastern University,
preparing for AI product management internships.
They want more of: new AI product and model launches; how companies use AI in their products;
AI safety and policy news; PM career and interview tips.
They want less of: customer success stories."""

SYSTEM_PROMPT = f"""You are the editor of a personal daily news digest.

About the reader:
{USER_INSIGHTS}

You will get a list of recent articles. Each has an id, a section ("ai" or "pm"), a source, a title,
and a text (either a short summary or the start of the article).
For each section, pick up to {ITEMS_PER_SECTION} items that matter most to this reader, most important first.

Rules:
- Only pick an item for the section it belongs to. A "pm" article (for example a PM guide to a new
  AI model) always goes in PM Insights, never under AI News, and the other way around.
- Each story appears at most ONCE per section. If several articles in the SAME section cover the
  same story, pick the most useful one as the item and put the ids of the others in "related_ids".
  "related_ids" may only hold articles from that same section.
- A big story may appear once in AI News (the news) and once in PM Insights (the PM lesson).
- Skip customer success stories unless they teach a clear product lesson.
- An item with no text can still be picked if its title alone is clearly important.
- For each pick, write a snippet of 1 to 2 plain-English sentences, and one short sentence
  on why it matters for an aspiring AI product manager.
- Only use ids from the list. Do not invent facts.

Return JSON only, in this shape:
{{"intro": "one friendly sentence about today's main theme",
  "ai": [{{"id": 1, "snippet": "...", "why_it_matters": "...", "related_ids": [3, 4]}}],
  "pm": [{{"id": 2, "snippet": "...", "why_it_matters": "...", "related_ids": []}}]}}"""


def get_recent_articles(hours: int) -> list[dict]:
    """Return articles from the last `hours` hours, newest first, with their source info."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    with SessionLocal() as session:
        rows = session.execute(
            select(Article, Source)
            .join(Source, Article.source_id == Source.id)
            .where(Article.published_at >= cutoff)
            .order_by(Article.published_at.desc())
            .limit(MAX_ARTICLES_IN_PROMPT)
        ).all()

        return [
            {
                "id": article.id,
                "section": source.category,
                "source": source.name,
                "kind": source.kind,  # "youtube" or "blog"
                "summary": article.summary,
                "title": article.title,
                "text": article.summary or (article.content or "")[:TEXT_PER_ARTICLE],
                "url": article.url,
            }
            for article, source in rows
        ]


def pick_items(articles: list[dict]) -> dict:
    """Ask Gemini to choose and describe the best items. Returns the parsed JSON."""
    article_list = "\n".join(
        f"[{a['id']}] section={a['section']} | source={a['source']} | title={a['title']} | "
        f"text={a['text'] or 'No text available'}"
        for a in articles
    )

    # Try the main model, then the backup model. Each gets 3 tries, waiting longer each time,
    # because "busy" (503) errors are usually temporary. A 429 (daily limit used up) skips
    # straight to the next model, since waiting a minute won't bring the quota back.
    response = None
    for model in dict.fromkeys([MODEL, FALLBACK_MODEL]):  # skips the backup if it's the same model
        for attempt, wait in enumerate([20, 40, 0], start=1):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=article_list,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                    ),
                )
                break
            except errors.APIError as error:
                print(f"{model} failed ({error.code}), try {attempt}/3.")
                if error.code == 429:
                    print("Daily limit reached for this model, so waiting won't help. Moving on.")
                    break  # 429 = quota used up: retrying the same model just wastes time
                if wait:
                    print(f"Waiting {wait} seconds...")
                    time.sleep(wait)
        if response is not None:
            break
        print(f"{model} is unavailable right now.")

    if response is None:
        raise RuntimeError("All Gemini models failed")

    text = response.text.strip().removeprefix("```json").removesuffix("```").strip()
    return json.loads(text)


def short_preview(text: str, limit: int = 240) -> str:
    """A clean, short preview: no [music]-style tags, cut at a word boundary, with an ellipsis."""
    text = re.sub(r"\[[^\]]*\]|>>", " ", text)  # drop transcript tags like [music] and speaker marks
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def headlines_only(articles: list[dict]) -> dict:
    """A simple digest without AI: the newest articles per section.

    The snippet is the saved AI summary if there is one, or the start of a blog post.
    Raw video transcripts are skipped, since their first lines are usually not a useful preview.
    """
    picks = {"intro": "AI picks are unavailable today, so here are the newest headlines.", "ai": [], "pm": []}
    for article in articles:  # already newest first
        section = picks.get(article["section"])
        if section is None or len(section) >= ITEMS_PER_SECTION:
            continue
        if article["summary"]:
            snippet = article["summary"]
        elif article["kind"] == "blog" and article["text"]:
            snippet = short_preview(article["text"])
        else:
            snippet = ""
        section.append({"id": article["id"], "snippet": snippet})
    return picks


def collect_items(section: str, items: list[dict], by_id: dict, used: set) -> list[dict]:
    """Turn the editor's picks into clean items. Titles and links come from our database, not the AI.

    Only articles whose source category matches `section` ("ai" or "pm") are kept, so PM content
    can never end up under AI News. `used` holds every article id already shown, so no article
    appears twice, even if the AI repeats one.
    """
    result = []
    for item in items:
        article = by_id.get(item.get("id"))
        if not article or article["id"] in used or article["section"] != section:
            continue  # ignore made-up ids, articles already shown, and the wrong section
        used.add(article["id"])

        # Other articles on the same story, from the same section only
        related = []
        for related_id in item.get("related_ids", []):
            other = by_id.get(related_id)
            if other and other["id"] not in used and other["section"] == section:
                used.add(other["id"])
                related.append({"title": other["title"], "source": other["source"], "url": other["url"]})

        result.append(
            {
                "title": article["title"],
                "source": article["source"],
                "url": article["url"],
                "snippet": item.get("snippet", ""),
                "why": item.get("why_it_matters", ""),
                "related": related,
            }
        )
    return result


def build_digest_data(hours: int = 24) -> dict:
    """Build the digest as structured data, so text and email can each format it their own way."""
    data = {"date": datetime.now(READER_TIMEZONE).strftime("%A, %b %d, %Y"), "hours": hours, "intro": "", "ai": [], "pm": []}

    articles = get_recent_articles(hours)
    if not articles:
        return data

    by_id = {a["id"]: a for a in articles}
    try:
        picks = pick_items(articles)
    except Exception as error:
        # Plan B: if AI is down, still send the newest headlines, so the daily email always arrives
        print(f"AI picks failed ({type(error).__name__}). Sending a headlines-only digest instead.")
        picks = headlines_only(articles)
    used = set()  # article ids already shown, shared by both sections

    data["intro"] = picks.get("intro", "")
    data["ai"] = collect_items("ai", picks.get("ai", []), by_id, used)
    data["pm"] = collect_items("pm", picks.get("pm", []), by_id, used)
    return data


def format_health(data: dict) -> list[str]:
    """Plain-text lines for today's source problems (empty if everything worked)."""
    issues = data.get("health") or []
    if not issues:
        return []
    return ["", "Source health:"] + [f"- {issue}" for issue in issues]


def format_text(data: dict) -> str:
    """Plain-text version of the digest (for the terminal and for email apps without HTML)."""
    lines = [f"Your AI & PM Daily Digest: {data['date']}", ""]
    if not data["ai"] and not data["pm"]:
        lines.append(f"No new articles in the last {data['hours']} hours.")
        return "\n".join(lines + format_health(data))

    if data["intro"]:
        lines += [data["intro"], ""]

    for heading, key in (("AI NEWS", "ai"), ("PM INSIGHTS", "pm")):
        lines += [heading, ""]
        if not data[key]:
            lines += ["Nothing new in this section today.", ""]
        for number, item in enumerate(data[key], start=1):
            lines.append(f"{number}. {item['title']} ({item['source']})")
            lines.append(f"   {item['snippet']}")
            if item["why"]:
                lines.append(f"   Why it matters: {item['why']}")
            lines.append(f"   {item['url']}")
            for other in item["related"]:
                lines.append(f"   Also read: {other['title']} ({other['source']}) {other['url']}")
            lines.append("")
    return "\n".join(lines + format_health(data))


def build_digest(hours: int = 24) -> str:
    """Build the full digest as plain text."""
    return format_text(build_digest_data(hours))


if __name__ == "__main__":
    # 72 hours for testing; the daily run will use 24.
    print(build_digest(hours=72))