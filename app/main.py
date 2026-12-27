"""
Daily pipeline: the one command the scheduler runs every morning.

1. Make sure the database tables exist (needed the first time on a new database)
2. Collect new YouTube videos and blog posts from the last 24 hours
3. Build the digest with Gemini (one request)
4. Email it

If one source fails (for example YouTube blocking transcripts), the rest still runs
and the digest is still sent. If the digest or email fails, the run ends with an error,
so GitHub marks it as failed and you get notified.
"""

import sys

from app import health
from app import models  # noqa: F401  (loads the table definitions so create_all can see them)
from app.agent.digest import build_digest_data
from app.database import Base, engine
from app.services.blog_service import save_blog_posts
from app.services.email_service import send_digest
from app.services.youtube_service import save_youtube_videos

HOURS = 24  # how far back each daily run looks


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

    run_step("YouTube", lambda: save_youtube_videos(hours=HOURS))
    run_step("Blogs", lambda: save_blog_posts(hours=HOURS))

    print("\n=== Digest and email ===")
    try:
        digest = build_digest_data(hours=HOURS)
        digest["health"] = health.issues  # problems found today, shown at the bottom of the email
        email_id = send_digest(digest)
    except Exception as error:
        print(f"!! Digest or email failed: {type(error).__name__}: {error}")
        return 1  # non-zero = failed run

    print(f"Done. Digest emailed (Resend id: {email_id})")
    return 0


if __name__ == "__main__":
    sys.exit(main())