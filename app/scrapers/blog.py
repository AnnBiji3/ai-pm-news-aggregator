"""
Blog scraper.

Reads a blog's RSS feed, keeps posts from the last N hours,
and turns each post's HTML into plain text.
Works for any blog that has an RSS feed (OpenAI, Substack newsletters, etc.).
"""

from datetime import datetime, timedelta, timezone

import feedparser
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}


def html_to_text(html: str) -> str:
    """Remove HTML tags and return clean, readable text."""
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)


def get_recent_posts(feed_url: str, hours: int = 24) -> list[dict]:
    """Read the blog's RSS feed and keep only posts from the last `hours` hours."""
    response = requests.get(feed_url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    feed = feedparser.parse(response.content)

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    posts = []

    for entry in feed.entries:
        date = entry.get("published_parsed") or entry.get("updated_parsed")
        if not date:
            continue  # no date, so we can't tell if it's new

        published = datetime(*date[:6], tzinfo=timezone.utc)
        if published < cutoff:
            continue

        # Full text if the feed has it, otherwise the short description
        if entry.get("content"):
            html = entry.content[0].value
        else:
            html = entry.get("summary", "")

        posts.append(
            {
                "external_id": entry.get("id", entry.link),
                "title": entry.title,
                "url": entry.link,
                "published_at": published,
                "content": html_to_text(html) or None,
            }
        )
    return posts


if __name__ == "__main__":
    # Quick test: last 7 days of OpenAI news
    for post in get_recent_posts("https://openai.com/news/rss.xml", hours=168):
        print(f"\n{post['title']}")
        print(f"  Posted: {post['published_at']:%Y-%m-%d %H:%M} UTC")
        print(f"  Link:   {post['url']}")
        text = post["content"] or ""
        print(f"  Text ({len(text)} characters): {text[:150]}...")