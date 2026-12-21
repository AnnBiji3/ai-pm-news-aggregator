"""
YouTube service.

Connects the YouTube scraper to the database:
1. Makes sure each channel exists in the `sources` table
2. Fetches recent videos from each channel's RSS feed
3. Skips Shorts and videos that are already saved
4. Saves new videos (with transcripts) into the `articles` table
5. Retries transcripts for saved videos that didn't get one last time
"""

import time

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Article, Source
from app.scrapers.youtube import RSS_URL, get_channel_id, get_recent_videos, get_transcript

# The channels to follow. Add more here, labelled "ai" or "pm".
YOUTUBE_CHANNELS = [
    {"handle": "@OpenAI", "name": "OpenAI", "category": "ai"},
    {"handle": "@LennysPodcast", "name": "Lenny's Podcast", "category": "pm"},
]


def get_or_create_source(session, channel: dict, channel_id: str) -> Source:
    """Find the channel in the sources table, or add it if it's not there yet."""
    url = f"https://www.youtube.com/{channel['handle']}"
    source = session.scalar(select(Source).where(Source.url == url))

    if source is None:
        source = Source(
            name=channel["name"],
            kind="youtube",
            category=channel["category"],
            url=url,
            feed_url=RSS_URL.format(channel_id=channel_id),
        )
        session.add(source)
        session.flush()  # gives the new source its id right away
        print(f"  Added new source: {source.name}")

    return source


def save_youtube_videos(hours: int = 24) -> None:
    """Fetch recent videos from every channel and save the new ones."""
    saved, already_saved, shorts_skipped, transcripts_added = 0, 0, 0, 0

    with SessionLocal() as session:
        for channel in YOUTUBE_CHANNELS:
            print(f"Checking {channel['handle']}...")
            channel_id = get_channel_id(channel["handle"])
            if not channel_id:
                continue

            source = get_or_create_source(session, channel, channel_id)

            for video in get_recent_videos(channel_id, hours=hours):
                # Skip Shorts: too short to be useful in a digest
                if "/shorts/" in video["url"]:
                    shorts_skipped += 1
                    continue

                # Already saved? Don't add it again, but retry the transcript if it's missing
                existing = session.scalar(
                    select(Article).where(Article.external_id == video["video_id"])
                )
                if existing:
                    already_saved += 1
                    if existing.content is None:
                        existing.content = get_transcript(video["video_id"])
                        time.sleep(2)  # pause so YouTube doesn't block us
                        if existing.content:
                            transcripts_added += 1
                    continue

                session.add(
                    Article(
                        source_id=source.id,
                        title=video["title"][:500],
                        url=video["url"],
                        external_id=video["video_id"],
                        published_at=video["published_at"],
                        content=get_transcript(video["video_id"]),
                    )
                )
                saved += 1
                time.sleep(2)  # pause so YouTube doesn't block us

        session.commit()
        total = session.scalar(select(func.count(Article.id)))

    print("\n===== SUMMARY =====")
    print(f"New videos saved:      {saved}")
    print(f"Already in database:   {already_saved}")
    print(f"Transcripts added now: {transcripts_added}")
    print(f"Shorts skipped:        {shorts_skipped}")
    print(f"Total articles stored: {total}")


if __name__ == "__main__":
    # 168 hours = 7 days for testing. The daily run will use 24.
    save_youtube_videos(hours=168)