# AI & PM News Aggregator

A daily email digest of AI and product management news, curated by an LLM for one reader: an aspiring AI product manager.

Every morning it collects new posts from 8 sources, lets an AI editor pick the most useful items, and emails a short digest with a "why it matters" line for each item. It runs automatically on GitHub Actions at no cost.

<p> <img src="docs/digest-example.png" alt="AI News section of a daily digest" width="420"> <img src="docs/digest-pm.png" alt="PM Insights section of a daily digest" width="420"> </p>

## The problem

AI and PM news is spread across blogs, newsletters and YouTube channels, and it moves fast. Reading everything takes hours; skimming misses what matters. I wanted a 5-minute daily read that picks the few items worth knowing for an AI PM role and explains why each one matters.

## What it does

- **Collects** new posts from 8 sources: 2 YouTube channels, 5 RSS blogs and newsletters, and Anthropic's news page (which has no RSS feed, so it's read directly)
- **Stores** everything in Postgres, skipping duplicates and YouTube Shorts
- **Researches** thin items: an agent decides which one-line posts are worth reading in full, and fetches them within a budget
- **Curates** with one Gemini request: up to 5 items each for **AI News** and **PM Insights**, one slot per story, with related coverage under "Also read"
- **Emails** a clean HTML digest, and marks those articles as sent so they never repeat
- **Reports** problems in the email itself: any source that failed shows up in a "Source health" box

## How it works

```mermaid
flowchart TD
    A[YouTube channels] --> D[Save new articles]
    B[RSS blogs and newsletters] --> D
    C[Anthropic news page] --> D
    D --> E[(Postgres on Neon)]
    E --> F[Research agent: reads thin articles in full]
    F --> G[Digest editor: Gemini picks unsent items]
    G --> H[HTML email via Resend]
    H --> I[Mark articles as sent]

```

A GitHub Actions workflow runs the whole pipeline once a day (`app/main.py`).

## Key product decisions

| Decision                                     | Why                                                                                                                                                                      |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| One batched AI request per digest            | The first design made one call per article and used up the free tier's 20 daily requests in one run. Batching cut AI calls by about 95%.                                 |
| The AI picks article IDs, not links          | Titles and links always come from the database, so the digest can't contain a made-up source.                                                                            |
| One slot per story, with "Also read" links   | A single big launch once took 3 of 10 slots. Every slot has an opportunity cost, so related coverage is grouped.                                                         |
| PM content always stays in PM Insights       | Enforced in code using each source's category, not just in the prompt.                                                                                                   |
| Pick from unsent articles of the last 3 days | A strict 24-hour window produced near-empty emails on holidays and lost articles when a run started late.                                                                |
| An agent only where it adds value            | The pipeline is a predictable workflow; the agent step is limited to reading thin articles, with a budget of 2 requests and 5 pages, an allow-list of URLs, and logging. |
| $0 stack                                     | A daily job with a small database doesn't need paid hosting: GitHub Actions, Neon's free Postgres, Resend and Gemini's free tier.                                        |

## Reliability

- **Three layers of fallback for the AI:** retry with longer waits, switch to a backup model, then send a headlines-only email. The email always arrives.
- **Source health warnings:** a source that fails (for example a 403 from a site that blocks cloud servers) is named in the email instead of failing silently.
- **YouTube transcripts are blocked on cloud servers,** so the video description from the RSS feed is used instead.
- **Failure alerts:** GitHub emails me if a scheduled run fails.
- **Articles are marked as sent only after the email goes out,** so a failed send loses nothing.

## Tech stack

Python · uv · SQLAlchemy · PostgreSQL (Neon) · feedparser · BeautifulSoup · youtube-transcript-api · Google Gemini (function calling) · Resend · GitHub Actions

## Run it locally

1. Copy `.env.example` to `.env` and fill in your keys.
2. Start a local database (or point `DATABASE_URL` at Neon):
   ```
   docker compose -f docker/docker-compose.yml up -d

   ```
3. Install and run:
   ```
   uv sync
   uv run python -m app.main

   ```

To preview a digest without sending an email or marking anything as sent:

```
uv run python -m app.agent.digest

```

### Settings

| Variable                | Purpose                                                      |
| ----------------------- | ------------------------------------------------------------ |
| `DATABASE_URL`          | Postgres connection string                                   |
| `GEMINI_API_KEY`        | Gemini API key                                               |
| `GEMINI_FALLBACK_MODEL` | Backup model when the main one is busy or out of quota       |
| `RESEND_API_KEY`        | Resend API key for sending email                             |
| `DIGEST_TO_EMAIL`       | Where the digest is sent                                     |
| `DIGEST_TIMEZONE`       | Reader's time zone for the date (default `America/New_York`) |
| `DIGEST_LOOKBACK_DAYS`  | How many days back to look for unsent articles (default 3)   |

In the cloud, these are stored as encrypted GitHub Actions secrets.

## Project structure

```
app/
  scrapers/    youtube.py, blog.py, anthropic.py: read each kind of source
  services/    save articles to the database, and send the email
  agent/       researcher.py (agent), digest.py (AI editor), summarizer.py
  health.py    collects source problems for the email
  main.py      the daily pipeline
.github/workflows/daily-digest.yml   the daily schedule

```

## What I'd build next

- Track clicks per item, so curation quality has a number
- A small evaluation set to score snippet quality before and after prompt changes
- Get a few other PM students reading it and collect feedback
- Move reader interests out of the code, the first step toward multiple users

## About

Built by Ann Biji Abraham, a graduate student in Engineering Management at Northeastern University, as a hands-on AI product project.
