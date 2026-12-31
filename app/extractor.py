import io
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.scraper import USER_AGENT, extract_text

PASSAGE_MIN = 40
PASSAGE_MAX = 600
MAX_PASSAGES = 40

META_DATE_PROPS = [
    "article:published_time",
    "og:article:published_time",
    "citation_publication_date",
    "citation_date",
    "date",
    "parsely-pub-date",
]


def _find_title(soup: BeautifulSoup) -> str:
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        return og["content"].strip()
    return ""


def _find_published(soup: BeautifulSoup) -> str | None:
    for prop in META_DATE_PROPS:
        for attrs in ({"property": prop}, {"name": prop}):
            tag = soup.find("meta", attrs=attrs)
            if tag and tag.get("content") and re.search(r"\d{4}", tag["content"]):
                return tag["content"].strip()
    time_tag = soup.find("time")
    if time_tag:
        value = (time_tag.get("datetime") or time_tag.get_text(strip=True)).strip()
        if value:
            return value
    return None


def _pdf_text(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    pages = [page.extract_text() or "" for page in reader.pages[:30]]
    return "\n".join(pages)


def _clean_text(text: str) -> str:
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def extract_passages(text: str, terms: set[str] | None = None) -> list[str]:
    """Split text into candidate passages; if terms given, keep the most relevant ones in order."""
    passages = []
    for s in re.split(r"(?<=[.!?])\s+", text):
        s = re.sub(r"\s+", " ", s).strip()
        if PASSAGE_MIN <= len(s) <= PASSAGE_MAX:
            passages.append(s)
    if terms and len(passages) > MAX_PASSAGES:
        def score(passage: str) -> int:
            lowered = passage.lower()
            return sum(1 for term in terms if term in lowered)

        ranked = sorted(passages, key=score, reverse=True)[:MAX_PASSAGES]
        ranked_set = set(ranked)
        passages = [p for p in passages if p in ranked_set]
    return passages[:MAX_PASSAGES]


def extract_source(url: str, terms: set[str] | None = None) -> dict:
    """Fetch one URL and return metadata plus cleaned text and passages. Raises on failure."""
    response = httpx.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30.0)
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").lower()

    if "application/pdf" in content_type or url.lower().endswith(".pdf"):
        text = _clean_text(_pdf_text(response.content))
        title = ""
        soup = None
    elif content_type.startswith("text/") and "html" not in content_type:
        text = _clean_text(response.text)
        title = ""
        soup = None
    else:
        soup = BeautifulSoup(response.text, "html.parser")
        title = _find_title(soup)
        text = extract_text(response.text)

    return {
        "url": url,
        "title": title or urlparse(url).netloc,
        "domain": urlparse(url).netloc.lower(),
        "publisher": urlparse(url).netloc.lower(),
        "published": _find_published(soup) if soup is not None else None,
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "content_type": content_type or "text/html",
        "text": text,
        "passages": extract_passages(text, terms),
    }