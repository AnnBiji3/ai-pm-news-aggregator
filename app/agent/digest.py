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
import time
from datetime import datetime, timedelta, timezone

from google.genai import errors, types
from sqlalchemy import select

from app.agent.summarizer import MODEL, client
from app.database import SessionLocal
from app.models import Article, Source

ITEMS_PER_SECTION = 5
MAX_ARTICLES_IN_PROMPT = 60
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

    # Retry a few times if Gemini is busy (503), since that's usually temporary
    for attempt in range(1, 4):
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=article_list,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                ),
            )
            break
        except errors.ServerError as error:
            if attempt == 3:
                raise
            print(f"Gemini is busy ({error.code}). Waiting 30 seconds, then trying again ({attempt}/3)...")
            time.sleep(30)

    text = response.text.strip().removeprefix("```json").removesuffix("```").strip()
    return json.loads(text)


def format_section(
    heading: str, section: str, items: list[dict], by_id: dict, used: set
) -> list[str]:
    """Turn the editor's picks into readable lines. Links come from our database, not the AI.

    Only articles whose source category matches `section` ("ai" or "pm") are shown, so PM content
    can never end up under AI News. `used` holds every article id already shown, so no article
    appears twice, even if the AI repeats one.
    """
    lines = [heading, ""]
    number = 1
    for item in items:
        article = by_id.get(item.get("id"))
        if not article or article["id"] in used or article["section"] != section:
            continue  # ignore made-up ids, articles already shown, and the wrong section
        used.add(article["id"])

        lines.append(f"{number}. {article['title']} ({article['source']})")
        lines.append(f"   {item.get('snippet', '')}")
        if item.get("why_it_matters"):
            lines.append(f"   💡 Why it matters: {item['why_it_matters']}")
        lines.append(f"   🔗 {article['url']}")

        # Other articles on the same story: one slot, but the extra angles stay one click away
        for related_id in item.get("related_ids", []):
            related = by_id.get(related_id)
            if related and related["id"] not in used and related["section"] == section:
                used.add(related["id"])
                lines.append(f"   📎 Also read: {related['title']} ({related['source']})")
                lines.append(f"      {related['url']}")

        lines.append("")
        number += 1

    if number == 1:
        lines.append("Nothing new in this section today.")
        lines.append("")
    return lines


def build_digest(hours: int = 24) -> str:
    """Build the full digest text for the last `hours` hours."""
    articles = get_recent_articles(hours)
    today = datetime.now().strftime("%A, %b %d, %Y")

    if not articles:
        return f"📰 Your AI & PM Daily Digest: {today}\n\nNo new articles in the last {hours} hours."

    picks = pick_items(articles)
    by_id = {a["id"]: a for a in articles}

    lines = [f"📰 Your AI & PM Daily Digest: {today}", ""]
    if picks.get("intro"):
        lines += [picks["intro"], ""]
    used = set()  # article ids already shown, shared by both sections
    lines += format_section("🤖 AI NEWS", "ai", picks.get("ai", []), by_id, used)
    lines += format_section("🧭 PM INSIGHTS", "pm", picks.get("pm", []), by_id, used)
    return "\n".join(lines)


if __name__ == "__main__":
    # 72 hours for testing; the daily run will use 24.
    print(build_digest(hours=72))