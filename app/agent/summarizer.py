"""
Summarizer (the "reporter").

Finds articles that have text but no summary yet, asks Gemini to write a short
summary of each one, and saves it in the `summary` column of the `articles` table.
"""

import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Article

load_dotenv()  # reads GEMINI_API_KEY (and GEMINI_MODEL, if set) from .env

MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
MAX_INPUT_CHARS = 20_000  # long podcast transcripts get trimmed to keep requests small

SYSTEM_PROMPT = """You summarize articles and videos for a daily AI and product management news digest.
Write 2 to 3 sentences in plain, simple English.
Say what is new and why it matters. Do not add hype, opinions, or an introduction.
If the text is only a short description, summarize what it says and do not invent details."""

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))


def summarize(title: str, content: str) -> str:
    """Ask Gemini for a short summary of one article."""
    response = client.models.generate_content(
        model=MODEL,
        contents=f"Title: {title}\n\nText:\n{content[:MAX_INPUT_CHARS]}",
        config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT),
    )
    return response.text.strip()


def summarize_pending(limit: int = 10) -> None:
    """Summarize up to `limit` articles that have text but no summary yet, newest first."""
    done, failed = 0, 0

    with SessionLocal() as session:
        articles = session.scalars(
            select(Article)
            .where(Article.summary.is_(None), Article.content.is_not(None))
            .order_by(Article.published_at.desc())
            .limit(limit)
        ).all()

        print(f"Found {len(articles)} article(s) to summarize\n")

        for article in articles:
            try:
                article.summary = summarize(article.title, article.content)
                session.commit()  # save each one right away, so progress isn't lost
                done += 1
                print(f"✓ {article.title}")
                print(f"  {article.summary}\n")
            except Exception as error:
                session.rollback()
                failed += 1
                print(f"✗ {article.title}: {type(error).__name__}: {error}\n")
                if "429" in str(error) or "RESOURCE_EXHAUSTED" in str(error):
                    print("Hit the free-tier limit. Stopping for now; run again later.")
                    break

            time.sleep(4)  # stay under the free tier's requests-per-minute limit

    print("===== SUMMARY =====")
    print(f"Summarized: {done}")
    print(f"Failed:     {failed}")


if __name__ == "__main__":
    # Start small to test, and to protect the free-tier quota
    summarize_pending(limit=5)
    