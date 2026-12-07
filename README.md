I'm building an AI and PM news aggregator in Python. Full vision:
- Sources: a list of YouTube channels (latest videos via YouTube RSS feeds) and blog URLs to scrape (e.g. OpenAI and Anthropic blogs)
- Store everything in PostgreSQL, with tables for sources and articles
- Run a daily digest: take all articles from the last 24 hours, summarise them with an LLM, guided by user insights in an agent system prompt, and produce short snippets with links to the original source
- Email the digest to my personal inbox
- Later: deploy to Render and schedule it to run every 24 hours

Tech: Python backend, PostgreSQL, SQLAlchemy for models and table creation, uv for packages.
Structure: an app/ folder for all app logic (replace the existing src/ folder), and a docker/ folder.

For now, ONLY do Phase 1:
1. Create a minimal docker-compose setup in docker/ for PostgreSQL
2. Create SQLAlchemy models for sources and articles in app/
3. Add a script to create the tables
4. Keep the structure easy to extend and deploy to Render later
First show me a plan of the folder structure and files before writing any code. Explain things in simple English, as I'm a beginner.
