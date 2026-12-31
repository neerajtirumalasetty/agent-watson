import re

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "agent-watson/0.1 (AI research agent; contact: local-user@example.org)"

BOILERPLATE_LINE = re.compile(
    r"^(jump to content|from wikipedia, the free encyclopedia|main article:.*|see also|"
    r"references|external links|retrieved from.*|this table of contents is incomplete.*|"
    r"\[\d+\]|\[edit(?: \| edit source)?\]|[\[\]]|edit|\d{1,4})$",
    re.IGNORECASE,
)
INLINE_ARTIFACTS = re.compile(r"\[\d+\]|\[edit \| edit source\]|\[edit\]")


def fetch_html(url: str) -> str:
    response = httpx.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30.0)
    response.raise_for_status()
    return response.text


def extract_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = []
    for line in text.splitlines():
        line = INLINE_ARTIFACTS.sub("", line).strip()
        if line and not BOILERPLATE_LINE.match(line):
            lines.append(line)
    return "\n".join(lines)