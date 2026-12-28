"""
Research agent.

Some feeds only give a one-line description (OpenAI News does this), so the digest has
too little to work with. This agent looks at those thin articles and DECIDES which ones are
worth reading in full. It asks for a tool, `read_full_articles`, the code runs the tool,
the agent sees what came back, and it can ask again until it has enough or the budget ends.

The agent loop: decide -> act (tool) -> check the result -> repeat (within a budget).

Guardrails:
- Budget: at most MAX_STEPS AI requests and MAX_ARTICLES pages per day (free tier: 20 requests/day)
- Allow-list: it can only open articles already in the list it was given, never any other URL
- Every action is logged, and any failure falls back to the normal digest
"""

from google.genai import types
from sqlalchemy import update

from app import health
from app.agent.summarizer import MODEL, client
from app.database import SessionLocal
from app.models import Article
from app.scrapers.anthropic import get_article_text  # a general "open a page, get its main text" helper

THIN_TEXT_CHARS = 300  # an article with less text than this counts as thin
MAX_ARTICLES = 5  # most full pages the agent may read in one run
MAX_STEPS = 2  # most AI requests the agent may make in one run
TEXT_FOR_DIGEST = 1500  # how much of a full article is passed on to the digest

SYSTEM_PROMPT = f"""You are a research assistant for a daily AI and product management news digest.
The reader is a graduate student preparing for AI product management internships.

You will get articles whose text is too short to summarize well (often just one line).
Decide which ones are important enough to read in full, using the read_full_articles tool.
- Only request articles that look genuinely important for this reader, such as launches,
  research, policy or PM lessons. Skip marketing and customer stories.
- Request at most {MAX_ARTICLES} articles in total. You may request several in one call.
- After you see the results, request more only if something important is still missing.
- When you have enough, reply with the single word DONE."""

READ_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="read_full_articles",
            description="Open articles from the list by their id and return their full text.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "article_ids": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.INTEGER),
                        description="ids of the articles to read, taken from the list",
                    )
                },
                required=["article_ids"],
            ),
        )
    ]
)


def is_thin(article: dict) -> bool:
    """A blog post with no saved summary and very little text."""
    return article["kind"] == "blog" and not article["summary"] and len(article["text"] or "") < THIN_TEXT_CHARS


def read_full_articles(article_ids: list, allowed: dict, budget: dict) -> list[dict]:
    """The tool: open each allowed article, save its full text, and report back what happened."""
    results = []
    for article_id in article_ids:
        article = allowed.get(article_id)
        if article is None:
            results.append({"id": article_id, "status": "not allowed (not in the list)"})
            continue
        if budget["articles_left"] <= 0:
            results.append({"id": article_id, "status": "skipped (daily budget used up)"})
            continue
        budget["articles_left"] -= 1

        try:
            _, full_text = get_article_text(article["url"])
        except Exception as error:
            health.report(f"Research agent couldn't open '{article['title']}' ({health.describe_error(error)}).")
            results.append({"id": article_id, "status": "could not open the page"})
            continue
        if not full_text or len(full_text) <= len(article["text"] or ""):
            results.append({"id": article_id, "status": "page had no more text than the feed"})
            continue

        # Save it, so tomorrow's run doesn't need to read it again
        with SessionLocal() as session:
            session.execute(update(Article).where(Article.id == article_id).values(content=full_text))
            session.commit()
        article["text"] = full_text[:TEXT_FOR_DIGEST]  # the digest now sees the full text
        budget["read"].append(article["title"])
        results.append({"id": article_id, "status": "ok", "characters": len(full_text), "preview": full_text[:300]})
    return results


def research_thin_items(articles: list[dict]) -> list[str]:
    """Let the agent read thin articles in full. Updates `articles` in place.

    Returns the titles it read (for the log and the email). Any failure just skips the
    research, so the normal digest still goes out.
    """
    thin = {a["id"]: a for a in articles if is_thin(a)}
    if not thin:
        print("Research agent: no thin articles today, nothing to read.")
        return []

    article_list = "\n".join(
        f"[{a['id']}] {a['source']} | {a['title']} | text: {a['text'] or '(none)'}" for a in thin.values()
    )
    contents = [types.Content(role="user", parts=[types.Part.from_text(text=article_list)])]
    config = types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT, tools=[READ_TOOL])
    budget = {"articles_left": MAX_ARTICLES, "read": []}

    try:
        for step in range(1, MAX_STEPS + 1):
            response = client.models.generate_content(model=MODEL, contents=contents, config=config)
            calls = response.function_calls or []
            if not calls:
                break  # the agent decided it has enough

            # Show the agent's request, then the tool's results, so it can check them next step
            contents.append(response.candidates[0].content)
            result_parts = []
            for call in calls:
                ids = [int(i) for i in (call.args or {}).get("article_ids", [])]
                print(f"Research agent, step {step}: asked to read articles {ids}")
                results = read_full_articles(ids, thin, budget)
                result_parts.append(
                    types.Part.from_function_response(name=call.name, response={"results": results})
                )
            contents.append(types.Content(role="user", parts=result_parts))

            if budget["articles_left"] <= 0:
                break
    except Exception as error:
        print(f"Research agent stopped ({type(error).__name__}: {error}). Using the feed text instead.")
        health.report(f"Research agent was skipped today ({health.describe_error(error)}).")

    print(f"Research agent read {len(budget['read'])} full article(s): {budget['read']}")
    return budget["read"]