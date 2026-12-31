import re

import httpx

from app.llm import chat, get_llm_config
from app.textutil import STOPWORDS, loads_lenient

MAX_QUERIES = 5


def _content_words(text: str, limit: int = 6) -> str:
    words = [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) >= 3 and w not in STOPWORDS]
    return " ".join(list(dict.fromkeys(words))[:limit])


def plan_queries(question: str, scope: str | None = None, errors: list[str] | None = None) -> list[str]:
    """Generate a small, bounded set of search queries/angles for the research question."""
    if get_llm_config() is not None:
        system_prompt = (
            "You are a research query planner. Given a research question and optional scope, "
            "generate 3 to 5 diverse web search queries that would find useful, credible sources. "
            'Respond ONLY with a JSON array of strings, e.g. ["query one", "query two"].'
        )
        user_prompt = f"Question: {question}"
        if scope:
            user_prompt += f"\nScope: {scope}"
        try:
            raw = chat(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=1024,
                reasoning_effort="low",
            )
            if not raw:
                if errors is not None:
                    errors.append("query planner LLM returned an empty response; using keyword fallback queries")
            else:
                queries = loads_lenient(raw)
                if isinstance(queries, list) and queries:
                    return [str(q).strip() for q in queries if str(q).strip()][:MAX_QUERIES]
                if errors is not None:
                    errors.append("query planner LLM response was not a list; using keyword fallback queries")
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            if errors is not None:
                errors.append(f"query planner LLM failed: {exc}")
    key = _content_words(question)
    if scope:
        key = f"{key} {_content_words(scope, 3)}".strip()
    if not key:
        return [question][:MAX_QUERIES]
    queries = [
        key,
        key if key.startswith("top ") else f"top {key}",
        f"{key} overview",
        f"{key} comparison",
        f"{key} recent news",
    ]
    return queries[:MAX_QUERIES]