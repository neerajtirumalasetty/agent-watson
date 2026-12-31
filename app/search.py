import os
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from app.scraper import USER_AGENT
from app.textutil import phrases, terms

HEADERS = {"User-Agent": USER_AGENT}

SOURCES = ("duckduckgo", "wikipedia", "brave", "tavily")


def _domain(url: str) -> str:
    return urlparse(url).netloc.lower()


def search_duckduckgo(query: str, limit: int = 5) -> list[dict]:
    response = httpx.get(
        "https://html.duckduckgo.com/html/",
        params={"q": query},
        headers=HEADERS,
        timeout=30.0,
        follow_redirects=True,
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    results = []
    for link in soup.select("a.result__a")[:limit]:
        href = link.get("href", "")
        parsed = urlparse(href)
        if parsed.query:
            target = parse_qs(parsed.query).get("uddg", [href])[0]
            href = unquote(target)
        snippet = ""
        body = link.find_parent(class_="result__body")
        if body:
            snippet_el = body.select_one(".result__snippet")
            if snippet_el:
                snippet = snippet_el.get_text(separator=" ", strip=True)
        results.append(
            {
                "url": href,
                "domain": _domain(href),
                "title": link.get_text(strip=True),
                "snippet": snippet,
                "publisher": _domain(href),
                "published": None,
                "search_source": "duckduckgo",
            }
        )
    return results


def search_wikipedia(query: str, limit: int = 5) -> list[dict]:
    response = httpx.get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": limit,
            "format": "json",
        },
        headers=HEADERS,
        timeout=30.0,
    )
    response.raise_for_status()
    pages = response.json().get("query", {}).get("search", [])
    results = []
    for page in pages:
        title = page.get("title", "")
        snippet = BeautifulSoup(page.get("snippet", ""), "html.parser").get_text(strip=True)
        url = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
        results.append(
            {
                "url": url,
                "domain": _domain(url),
                "title": title,
                "snippet": snippet,
                "publisher": _domain(url),
                "published": None,
                "search_source": "wikipedia",
            }
        )
    return results


def search_brave(query: str, limit: int = 5) -> list[dict]:
    key = os.getenv("BRAVE_API_KEY")
    if not key:
        return []
    response = httpx.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": limit},
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
        timeout=30.0,
    )
    response.raise_for_status()
    items = response.json().get("web", {}).get("results", [])[:limit]
    return [
        {
            "url": item.get("url", ""),
            "domain": _domain(item.get("url", "")),
            "title": item.get("title", ""),
            "snippet": item.get("description", ""),
            "publisher": _domain(item.get("url", "")),
            "published": None,
            "search_source": "brave",
        }
        for item in items
    ]


def search_tavily(query: str, limit: int = 5) -> list[dict]:
    key = os.getenv("TAVILY_API_KEY")
    if not key:
        return []
    response = httpx.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {key}"},
        json={"query": query, "max_results": limit},
        timeout=30.0,
    )
    response.raise_for_status()
    items = response.json().get("results", [])[:limit]
    return [
        {
            "url": item.get("url", ""),
            "domain": _domain(item.get("url", "")),
            "title": item.get("title", ""),
            "snippet": item.get("content", ""),
            "publisher": _domain(item.get("url", "")),
            "published": None,
            "search_source": "tavily",
        }
        for item in items
    ]


SEARCHERS = {
    "duckduckgo": search_duckduckgo,
    "wikipedia": search_wikipedia,
    "brave": search_brave,
    "tavily": search_tavily,
}


def available_engines() -> list[str]:
    """Engines that can actually run: always ddg/wiki; brave/tavily only with API keys."""
    engines = []
    for name in SOURCES:
        if name in ("duckduckgo", "wikipedia"):
            engines.append(name)
        elif name == "brave" and os.getenv("BRAVE_API_KEY"):
            engines.append(name)
        elif name == "tavily" and os.getenv("TAVILY_API_KEY"):
            engines.append(name)
    return engines


def search_one(engine: str, query: str, limit: int = 5) -> list[dict]:
    return SEARCHERS[engine](query, limit)


def collect_candidates(queries: list[str], per_query: int = 5) -> tuple[list[dict], dict]:
    """Run every query through every available search source; tolerate per-source failures."""
    candidates = []
    errors: dict[str, list[str]] = {}
    for name in available_engines():
        for query in queries:
            try:
                candidates.extend(SEARCHERS[name](query, per_query))
            except (httpx.HTTPError, ValueError) as exc:
                errors.setdefault(name, []).append(f"{query}: {exc}")
    return candidates, errors


MIN_RELEVANCE = 3


def select_sources(
    candidates: list[dict], question: str, scope: str | None, max_sources: int = 6
) -> tuple[list[dict], list[dict]]:
    """Deduplicate by URL and title, rank by relevance to the question/scope, return a bounded list.

    Returns (selected, rejected). Candidates scoring below MIN_RELEVANCE are dropped so irrelevant
    results never reach the report; `rejected` explains every exclusion for the live UI.
    """
    q_terms = terms(question) | (terms(scope) if scope else set())
    q_phrases = set(phrases(question)) | (set(phrases(scope)) if scope else set())
    seen_urls = set()
    seen_titles = set()
    scored = []
    rejected = []

    def meta(cand: dict, score: int | None = None) -> dict:
        return {"url": cand["url"], "title": cand["title"], "domain": cand["domain"], "score": score}

    for cand in candidates:
        url_key = cand["url"].rstrip("/").lower()
        title_key = cand["title"].strip().lower()
        if url_key in seen_urls:
            rejected.append({**meta(cand), "reason": "duplicate URL"})
            continue
        if title_key and title_key in seen_titles:
            rejected.append({**meta(cand), "reason": "duplicate title"})
            continue
        seen_urls.add(url_key)
        if title_key:
            seen_titles.add(title_key)
        title = cand["title"].lower()
        snippet = cand["snippet"].lower()
        relevance = (
            3 * sum(1 for term in q_terms if term in title)
            + sum(1 for term in q_terms if term in snippet)
            + 3 * sum(1 for phrase in q_phrases if phrase in title)
        )
        if q_terms and relevance < MIN_RELEVANCE:
            rejected.append({**meta(cand, relevance), "reason": f"relevance {relevance} < {MIN_RELEVANCE}"})
            continue
        scored.append((relevance, cand))

    scored.sort(key=lambda item: (-item[0], item[1]["url"]))
    domain_cap = max(2, (max_sources + 1) // 2)
    selected = []
    overflow = []
    domain_counts: dict[str, int] = {}
    for score, cand in scored:
        if len(selected) >= max_sources:
            rejected.append({**meta(cand, score), "reason": "beyond max sources limit"})
            continue
        domain = cand["domain"]
        if domain_counts.get(domain, 0) < domain_cap:
            selected.append({**cand, "relevance_score": score})
            domain_counts[domain] = domain_counts.get(domain, 0) + 1
        else:
            overflow.append((score, cand))
    for score, cand in overflow:
        if len(selected) >= max_sources:
            rejected.append({**meta(cand, score), "reason": "beyond max sources limit"})
            continue
        selected.append({**cand, "relevance_score": score})
    return selected, rejected


def search_all(query: str, limit: int = 5) -> dict:
    """Standalone multi-source search (kept for the /search endpoint)."""
    results = []
    errors = {}
    for name in available_engines():
        try:
            results.extend(SEARCHERS[name](query, limit))
        except (httpx.HTTPError, ValueError) as exc:
            errors[name] = str(exc)
    return {"query": query, "count": len(results), "results": results, "errors": errors}