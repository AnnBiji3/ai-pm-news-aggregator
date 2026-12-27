"""
YouTube scraper.

Takes a list of YouTube channels, finds videos posted in the last N hours
using each channel's RSS feed, and fetches the transcript for each video.
Each video also keeps its description from the feed, as a backup when the
transcript can't be fetched.
Saving to the database comes later; this file only tests the core logic.
"""

import re
from datetime import datetime, timedelta, timezone

import feedparser
import requests
from youtube_transcript_api import YouTubeTranscriptApi

RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def get_channel_id(handle: str) -> str | None:
    """Turn a handle like '@OpenAI' into its channel ID (always starts with 'UC')."""
    if handle.startswith("UC"):
        return handle  # already a channel ID

    if not handle.startswith("@"):
        handle = f"@{handle}"

    response = requests.get(f"https://www.youtube.com/{handle}", headers=HEADERS, timeout=10)
    response.raise_for_status()

    # Look for the channel ID in the page, most reliable pattern first
    patterns = [
        r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"',
        r'"externalId":"(UC[\w-]{22})"',
        r'"channelId":"(UC[\w-]{22})"',
    ]
    for pattern in patterns:
        match = re.search(pattern, response.text)
        if match:
            return match.group(1)

    print(f"Could not find a channel ID for {handle}")
    return None


def get_recent_videos(channel_id: str, hours: int = 24) -> list[dict]:
    """Read the channel's RSS feed and keep only videos from the last `hours` hours."""
    response = requests.get(RSS_URL.format(channel_id=channel_id), headers=HEADERS, timeout=10)
    response.raise_for_status()
    feed = feedparser.parse(response.content)

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    channel_name = feed.feed.get("title", channel_id)

    videos = []
    for entry in feed.entries:
        published = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
        if published >= cutoff:
            # The text the channel wrote under the video. It comes with the RSS feed,
            # so it still works when YouTube blocks transcripts (for example on cloud servers).
            description = (entry.get("media_description") or entry.get("summary") or "").strip()
            videos.append(
                {
                    "video_id": entry.yt_videoid,
                    "title": entry.title,
                    "url": entry.link,
                    "channel": channel_name,
                    "published_at": published,
                    "description": description,
                }
            )
    return videos


def get_transcript(video_id: str) -> str | None:
    """Fetch the video's transcript as one block of text. Returns None if there isn't one."""
    try:
        fetched = YouTubeTranscriptApi().fetch(video_id)
        return " ".join(snippet.text for snippet in fetched)
    except Exception as error:
        print(f"  No transcript for {video_id}: {type(error).__name__}")
        return None


def scrape_channels(handles: list[str], hours: int = 24) -> list[dict]:
    """Run the full flow for every channel: ID -> recent videos -> transcripts."""
    all_videos = []
    for handle in handles:
        print(f"Checking {handle}...")
        channel_id = get_channel_id(handle)
        if not channel_id:
            continue

        videos = get_recent_videos(channel_id, hours=hours)
        print(f"  Found {len(videos)} new video(s)")

        for video in videos:
            video["transcript"] = get_transcript(video["video_id"])
            all_videos.append(video)
    return all_videos


if __name__ == "__main__":
    # Test list: one AI channel and one PM channel
    CHANNELS = ["@OpenAI", "@LennysPodcast"]

    # 168 hours = 7 days, so the test finds something even on a quiet day.
    # The daily digest will use 24.
    results = scrape_channels(CHANNELS, hours=168)

    print("\n===== RESULTS =====")
    for video in results:
        print(f"\n{video['title']}")
        print(f"  Channel:   {video['channel']}")
        print(f"  Posted:    {video['published_at']:%Y-%m-%d %H:%M} UTC")
        print(f"  Link:      {video['url']}")
        if video["transcript"]:
            print(f"  Transcript ({len(video['transcript'])} characters): {video['transcript'][:150]}...")
        else:
            print("  Transcript: not available")