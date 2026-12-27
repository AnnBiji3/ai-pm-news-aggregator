"""
Blog service.

Connects the blog scraper to the database:
1. Makes sure each blog exists in the `sources` table
2. Fetches recent posts from each blog (RSS feed, or the Anthropic scraper)
3. Skips posts that are already saved
4. Saves new posts into the `articles` table
"""

from sqlalchemy import func, select
from app import health
from app.database import SessionLocal
from app.models import Article, Source
from app.scrapers import anthropic
from app.scrapers.blog import get_recent_posts

# The blogs to follow. Add more here, labelled "ai" or "pm".
BLOGS = [
    {
        "name": "OpenAI News",
        "url": "https://openai.com/news",
        "feed_url": "https://openai.com/news/rss.xml",
        "category": "ai",
    },
    {
        "name": "Lenny's Newsletter",
        "url": "https://www.lennysnewsletter.com",
        "feed_url": "https://www.lennysnewsletter.com/feed",
        "category": "pm",
    },
        {
        "name": "Product Growth (Aakash Gupta)",
        "url": "https://www.news.aakashg.com",
        "feed_url": "https://www.news.aakashg.com/feed",
        "category": "pm",
    },
    {
        "name": "The Product Compass",
        "url": "https://www.productcompass.pm",
        "feed_url": "https://www.productcompass.pm/feed",
        "category": "pm",
    },
    {
        "name": "Department of Product",
        "url": "https://departmentofproduct.substack.com",
        "feed_url": "https://departmentofproduct.substack.com/feed",
        "category": "pm",
    },
    {
        # No RSS feed, so this one uses the special Anthropic scraper
        "name": "Anthropic News",
        "url": "https://www.anthropic.com/news",
        "feed_url": None,
        "category": "ai",
    },
]


def get_or_create_source(session, blog: dict) -> Source:
    """Find the blog in the sources table, or add it if it's not there yet."""
    source = session.scalar(select(Source).where(Source.url == blog["url"]))

    if source is None:
        source = Source(
            name=blog["name"],
            kind="blog",
            category=blog["category"],
            url=blog["url"],
            feed_url=blog["feed_url"],
        )
        session.add(source)
        session.flush()  # gives the new source its id right away
        print(f"  Added new source: {source.name}")

    return source


def save_blog_posts(hours: int = 24) -> None:
    """Fetch recent posts from every blog and save the new ones."""
    saved, already_saved = 0, 0

    with SessionLocal() as session:
        for blog in BLOGS:
            print(f"Checking {blog['name']}...")
            source = get_or_create_source(session, blog)

            try:
                if blog["feed_url"]:
                    posts = get_recent_posts(blog["feed_url"], hours=hours)
                else:
                    posts = anthropic.get_recent_posts(hours=hours)
            
            except Exception as error:
                print(f"  Could not read feed: {type(error).__name__}: {error}")
                health.report(f"{blog['name']} couldn't be read ({health.describe_error(error)}).")
                continue

            print(f"  Found {len(posts)} recent post(s)")

            for post in posts:
                exists = session.scalar(select(Article.id).where(Article.url == post["url"]))
                if exists:
                    already_saved += 1
                    continue

                session.add(
                    Article(
                        source_id=source.id,
                        title=post["title"][:500],
                        url=post["url"],
                        external_id=post["external_id"][:255],
                        published_at=post["published_at"],
                        content=post["content"],
                    )
                )
                saved += 1

        session.commit()
        total = session.scalar(select(func.count(Article.id)))

    print("\n===== SUMMARY =====")
    print(f"New posts saved:       {saved}")
    print(f"Already in database:   {already_saved}")
    print(f"Total articles stored: {total}")


if __name__ == "__main__":
    # 720 hours = 30 days for testing. The daily run will use 24.
    save_blog_posts(hours=720)