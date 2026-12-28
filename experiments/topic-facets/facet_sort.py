"""Sort posts into facets with Jev, many posts per call. Runs in a lab container.

Stdin: `topics`, each with `key`, `subject`, `matter`, `facets` (`name`, `description`) and `posts` (`id`, `text`). Stdout: one JSON line per call.
"""

import concurrent.futures as cf
import json
import sys

from trend_processor.config import Settings
from trend_processor.processing.llm_common import LazyClient, ask, clip_text

BATCH, POST_CHARS = 20, 300
OTHER, OFF = "OTHER", "OFF_TOPIC"
SETTINGS = Settings.from_env()
CLIENT = LazyClient(SETTINGS.llm, None)
CLIENT.get()


def sort(work):
    """Return the likeliest part and its probability for every post of one batch."""

    topic, posts = work
    parts = {f"PART_{n}": facet for n, facet in enumerate(topic["facets"], 1)}
    text = "\n".join([f"Topic subject: {topic['subject']}", f"Topic matter: {topic['matter']}", "Parts of the topic:",
                      *(f"{value}. {facet['name']}: {facet['description']}" for value, facet in parts.items()), "Posts:",
                      *(f"{n}. {clip_text(post['text'], POST_CHARS)}" for n, post in enumerate(posts, 1))])
    choices = [*({"value": value, "description": facet["name"]} for value, facet in parts.items()),
               {"value": OTHER, "description": "About the topic, but about none of these parts."},
               {"value": OFF, "description": "Not about the topic."}]
    questions = [{"type": "choice", "name": f"post_{n}", "instructions": f"Which part of the topic is post {n} mainly about?", "choices": choices}
                 for n in range(1, len(posts) + 1)]
    try:
        answers, usage = ask(CLIENT.get(), SETTINGS.llm, text, questions)
    except Exception as error:
        return {"key": topic["key"], "error": repr(error)[:300], "ids": [post["id"] for post in posts]}
    rows = {}
    for n, post in enumerate(posts, 1):
        chances = {choice["value"]: answers[f"post_{n}"].of(choice["value"]) for choice in choices}
        best = max(chances, key=chances.get)
        rows[post["id"]] = [best, round(chances[best], 3)]
    return {"key": topic["key"], "rows": rows, "tokens": usage["input_tokens"]}


work = [(topic, topic["posts"][start:start + BATCH]) for topic in json.load(sys.stdin)["topics"] for start in range(0, len(topic["posts"]), BATCH)]
with cf.ThreadPoolExecutor(12) as pool:
    for line in pool.map(sort, work):
        print(json.dumps(line, ensure_ascii=False), flush=True)
