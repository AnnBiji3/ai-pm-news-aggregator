"""
Daily pipeline: the one command the scheduler runs every morning.

1. Make sure the database tables exist (needed the first time on a new database)
2. Collect new YouTube videos and blog posts from the last 48 hours
   (a wide window, so a late run never misses anything; duplicates are skipped)
3. Build the digest with Gemini (one request) from articles not emailed yet
4. Email it, then mark those articles as sent

If one source fails (for example YouTube blocking transcripts), the rest still runs
and the digest is still sent. If the digest or email fails, the run ends with an error,
so GitHub marks it as failed and you get notified.
"""

import sys

from sqlalchemy import text

from app import health
from app import models  # noqa: F401  (loads the table definitions so create_all can see them)
from app.agent.digest import build_digest_data, mark_as_sent
from app.database import Base, engine
from app.services.blog_service import save_blog_posts
from app.services.email_service import send_digest
from app.services.youtube_service import save_youtube_videos

COLLECT_HOURS = 48  # how far back the scrapers look for new posts


def run_step(name: str, step) -> bool:
    """Run one collection step. A failure is printed but doesn't stop the pipeline."""
    print(f"\n=== {name} ===")
    try:
        step()
        return True
    except Exception as error:
        print(f"!! {name} failed: {type(error).__name__}: {error}")
        health.report(f"The {name} step failed ({health.describe_error(error)}).")
        return False


def main() -> int:
    print("=== Preparing database ===")
    Base.metadata.create_all(engine)  # creates missing tables, leaves existing ones alone
    with engine.begin() as connection:
        # create_all doesn't add new columns to a table that already exists, so add sent_at here.
        # "IF NOT EXISTS" makes this safe to run every day.
        connection.execute(
            text("ALTER TABLE articles ADD COLUMN IF NOT EXISTS sent_at TIMESTAMP WITH TIME ZONE")
        )

    run_step("YouTube", lambda: save_youtube_videos(hours=COLLECT_HOURS))
    run_step("Blogs", lambda: save_blog_posts(hours=COLLECT_HOURS))

    print("\n=== Digest and email ===")
    try:
        digest = build_digest_data()
        digest["health"] = health.issues  # problems found today, shown at the bottom of the email
        email_id = send_digest(digest)
    except Exception as error:
        print(f"!! Digest or email failed: {type(error).__name__}: {error}")
        return 1  # non-zero = failed run

    # Only after the email went out: if sending had failed, these articles stay "unsent" for tomorrow
    mark_as_sent(digest["article_ids"])
    print(f"Marked {len(digest['article_ids'])} article(s) as sent.")

    print(f"Done. Digest emailed (Resend id: {email_id})")
    return 0


if __name__ == "__main__":
    sys.exit(main())