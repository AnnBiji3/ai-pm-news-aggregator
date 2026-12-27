"""
Anthropic news scraper.

Anthropic's website has no RSS feed, so this reads the news page directly:
1. Finds article links and their dates on https://www.anthropic.com/news
2. Keeps articles from the last N hours
3. Opens each recent article and grabs its title and text
"""

import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from app import health
from app.scrapers.blog import HEADERS

NEWS_URL = "https://www.anthropic.com/news"
# Any link to a page on Anthropic's own site (e.g. /news/some-title, /conjectures).
# Which one is the article is decided later: it's the link with the most text (the title).
ARTICLE_LINK = re.compile(r"^(?:https://(?:www\.)?(?:anthropic|claude)\.com)?/[\w-][^#?]*$")
DATE_PATTERN = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2}), (\d{4})"
)


def find_date(text: str) -> datetime | None:
    """Find a date like 'Dec 5, 2026' in a piece of text."""
    match = DATE_PATTERN.search(text)
    if not match:
        return None
    month, day, year = match.groups()
    return datetime.strptime(f"{month} {day} {year}", "%b %d %Y").replace(tzinfo=timezone.utc)


def parse_time_tag(time_tag) -> datetime | None:
    """Read the date from a <time> tag, e.g. 'Dec 5, 2026' or datetime='2026-12-05'."""
    date = find_date(time_tag.get_text(" "))
    if date:
        return date
    value = time_tag.get("datetime")
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def article_url(link) -> str:
    """Turn a link's href into a full, clean URL."""
    return urljoin(NEWS_URL, link["href"]).rstrip("/")


def find_article_for(time_tag) -> str | None:
    """Find the article that a date belongs to.

    Step out of the date one box at a time, as long as the box holds only this one date.
    The biggest such box is the article's card (or list row). Inside it, the article's
    main link is the title, which is the link with the most text.
    """
    card = None
    for parent in list(time_tag.parents)[:8]:
        # The date might be inside the article link itself
        if parent.name == "a" and ARTICLE_LINK.match(parent.get("href", "")):
            return article_url(parent)

        if len(parent.find_all("time")) > 1:
            break  # we've stepped out past this article into a box with other articles
        card = parent

    if card is None:
        return None

    links = card.find_all("a", href=ARTICLE_LINK)
    if not links:
        return None

    main_link = max(links, key=lambda a: len(a.get_text(strip=True)))
    return article_url(main_link)


def get_article_links() -> dict[str, datetime]:
    """Read the news page and return {article link: date} for every dated article."""
    response = requests.get(NEWS_URL, headers=HEADERS, timeout=15)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    # Each article's date sits in a <time> tag, so start from the dates
    articles = {}
    for time_tag in soup.find_all("time"):
        date = parse_time_tag(time_tag)
        if not date:
            continue
        url = find_article_for(time_tag)
        if url and url not in articles:
            articles[url] = date

    return articles


def get_article_text(url: str) -> tuple[str, str | None]:
    """Open one article and return its title and main text."""
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        title = og_title["content"]
    elif soup.title:
        title = soup.title.get_text(strip=True)
    else:
        title = url
    title = re.sub(r"\s*[\\|]\s*Anthropic$", "", title)  # drop the " \ Anthropic" ending

    body = soup.find("article") or soup.find("main") or soup.body
    paragraphs = [p.get_text(" ", strip=True) for p in body.find_all("p")] if body else []
    text = "\n".join(p for p in paragraphs if p)

    if not text:  # fall back to the short description
        description = soup.find("meta", property="og:description")
        text = description["content"] if description and description.get("content") else ""

    return title, text or None


def get_recent_posts(hours: int = 24) -> list[dict]:
    """Return Anthropic articles from the last `hours` hours, in the same shape as the blog scraper."""
    # The news page only shows the day, not the time, so we compare by date
    cutoff_date = (datetime.now(timezone.utc) - timedelta(hours=hours)).date()

    links = get_article_links()
    if not links:
        # The page loaded but no dated articles were found: the site's layout probably changed
        health.report("Anthropic News: no articles found on the news page (its layout may have changed).")

    posts = []
    for url, date in links.items():
        if date.date() < cutoff_date:
            continue
        try:
            title, text = get_article_text(url)
        except Exception as error:
            print(f"  Could not read {url}: {type(error).__name__}")
            continue

        posts.append(
            {
                "external_id": url,
                "title": title,
                "url": url,
                "published_at": date,
                "content": text,
            }
        )
        time.sleep(1)  # be polite to the website
    return posts


if __name__ == "__main__":
    links = get_article_links()
    print(f"Found {len(links)} dated article link(s) on the news page:")
    for url, date in links.items():
        print(f"  {date:%b %d, %Y}  {url}")

    # 720 hours = 30 days for testing, since Anthropic posts less often than OpenAI
    for post in get_recent_posts(hours=720):
        print(f"\n{post['title']}")
        print(f"  Posted: {post['published_at']:%Y-%m-%d}")
        print(f"  Link:   {post['url']}")
        text = post["content"] or ""
        print(f"  Text ({len(text)} characters): {text[:150]}...")