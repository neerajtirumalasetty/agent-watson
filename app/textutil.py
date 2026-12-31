import json
import re

STOPWORDS = {
    "the", "and", "that", "this", "with", "from", "have", "been", "were", "they",
    "their", "which", "about", "would", "there", "could", "into", "than", "then",
    "them", "these", "those", "when", "what", "where", "who", "whom", "because",
    "while", "after", "before", "over", "under", "between", "against", "during",
    "are", "is", "am", "be", "do", "does", "did", "can", "will", "should", "may",
    "might", "must", "shall", "get", "got", "tell", "explain", "show", "give",
    "want", "need", "know", "think", "believe", "describe", "mean", "list",
    "name", "make", "made", "please", "also", "much", "many", "own", "same",
    "such", "very", "just", "now", "here", "why", "how",
    "whats", "what's", "whys", "why's", "hows", "how's", "wheres", "where's",
    "whens", "when's", "whos", "who's",
}


def terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 3 and w not in STOPWORDS}


def phrases(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOPWORDS]
    return [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]


# LLMs routinely copy text with typographic characters (non-breaking hyphens,
# narrow spaces, curly quotes). Normalise both sides before substring checks
# so passage verification does not fail on cosmetic differences.
_DASHES = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015]")
_SPACES = re.compile(r"[\u00a0\u2007\u2009\u200a\u202f\u205f]")
_QUOTES = {'\u201c': '"', '\u201d': '"', '\u201e': '"', '\u201f': '"',
           '\u2018': "'", '\u2019': "'", '\u2032': "'", '\u2035': "'"}


def normalize_for_match(text: str) -> str:
    """Collapse whitespace and map typographic unicode to ASCII equivalents."""
    text = _DASHES.sub("-", text)
    text = _SPACES.sub(" ", text)
    text = text.translate(_QUOTES)
    return re.sub(r"\s+", " ", text).strip().lower()


def complete_truncated_json(text: str) -> str:
    """Best-effort repair of truncated JSON: close an open string, drop a dangling
    key, and balance unclosed brackets — enough to salvage a cut-off LLM response."""
    in_string = False
    escaped = False
    stack: list[str] = []
    for ch in text:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_string:
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if stack:
                stack.pop()
    out = text
    if in_string:
        out += '"'
    out = re.sub(r",?\s*\"[^\"]*\"\s*:\s*$", "", out)
    out = re.sub(r",\s*$", "", out)
    for ch in reversed(stack):
        out += "}" if ch == "{" else "]"
    return out


def loads_lenient(text: str):
    """Parse JSON from an LLM response: strip code fences, slice the outermost
    object/array, and salvage truncated output. Raises ValueError if unrecoverable."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        parts = cleaned.split("```")
        if len(parts) > 1:
            cleaned = parts[1]
            if cleaned.startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = cleaned.find(open_ch)
        end = cleaned.rfind(close_ch)
        if start != -1 and end > start:
            candidate = cleaned[start : end + 1]
            try:
                return json.loads(candidate)
            except ValueError:
                try:
                    return json.loads(complete_truncated_json(candidate))
                except ValueError:
                    pass
    raise ValueError("no valid JSON in LLM response")