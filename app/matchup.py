import re

import httpx

from app.llm import chat, get_llm_config
from app.textutil import loads_lenient, normalize_for_match

MAX_SOURCE_CHARS = 1200
MAX_STATS = 6
MAX_EVIDENCE = 4

COMPARISON_RE = re.compile(
    r"\bvs\.?\b|\bversus\b|\bgreater\b|\bbetter\b|\bbest\b|\bcompare\b|\bcomparison\b|"
    r"\bdifference between\b|\bwhich (one|is|are)\b|\bsuperior\b|\brank(ing|ed)?\b|\btop\b|\bwinner\b",
    re.IGNORECASE,
)

SYSTEM_PROMPT = (
    "You are a comparison analyst. Given a research question, the findings of a research report, "
    "and numbered sources [S1], [S2], ... with their text, produce a head-to-head comparison card "
    "as ONLY valid JSON with exactly these keys:\n"
    "- winner: \"a\" or \"b\"\n"
    "- subject_a: {name: string, tagline: string (max 8 words), summary: string (max 2 sentences), "
    "stats: array of {label: string, value: string, bar: integer 0-100, edge: boolean}}\n"
    "- subject_b: same structure as subject_a\n"
    "- verdict: string, one line naming the winner and the single strongest reason\n"
    "- reasoning: string, 2-3 sentences explaining the verdict\n"
    "- evidence: array of {source_id: integer, passage: string}, where passage is an EXACT verbatim "
    "quote copied from that source; include the 2-4 passages that best support the verdict\n"
    "Rules: bars measure relative strength on each stat (0-100); for a given stat label, both "
    "subjects' bars must be on the same comparable scale. edge=true means that subject wins the stat. "
    "At most 6 stats per subject. Only use facts present in the sources; never invent numbers. "
    "If the sources do not really support a head-to-head comparison, still pick the two closest "
    "subjects, set edge=false on all stats, and say so honestly in reasoning."
)


def detect_comparison(question: str) -> bool:
    """True when the question asks for a head-to-head / ranking style answer."""
    return bool(COMPARISON_RE.search(question or ""))


def _build_context(sources: list[dict]) -> str:
    blocks = []
    for source in sources:
        blocks.append(f"[S{source['id']}] {source['title']} ({source['url']})\n{source['text'][:MAX_SOURCE_CHARS]}")
    return "\n\n---\n\n".join(blocks)


def _normalize_subject(subject) -> dict | None:
    if not isinstance(subject, dict) or not str(subject.get("name", "")).strip():
        return None
    stats = []
    for item in subject.get("stats", [])[:MAX_STATS]:
        if not isinstance(item, dict) or not str(item.get("label", "")).strip():
            continue
        try:
            bar = max(0, min(100, int(item.get("bar", 50))))
        except (TypeError, ValueError):
            bar = 50
        stats.append(
            {
                "label": str(item["label"])[:40],
                "value": str(item.get("value", ""))[:60],
                "bar": bar,
                "edge": bool(item.get("edge", False)),
            }
        )
    return {
        "name": str(subject["name"])[:60],
        "tagline": str(subject.get("tagline", ""))[:100],
        "summary": str(subject.get("summary", ""))[:400],
        "stats": stats,
    }


def _normalize(data, sources_by_id: dict[int, dict]) -> dict | None:
    if not isinstance(data, dict):
        return None
    subject_a = _normalize_subject(data.get("subject_a"))
    subject_b = _normalize_subject(data.get("subject_b"))
    if subject_a is None or subject_b is None:
        return None
    evidence = []
    for item in data.get("evidence", [])[:MAX_EVIDENCE]:
        if not isinstance(item, dict):
            continue
        try:
            source_id = int(item.get("source_id"))
        except (TypeError, ValueError):
            continue
        passage = str(item.get("passage", "")).strip()
        if not passage:
            continue
        source = sources_by_id.get(source_id)
        verified = bool(source) and _norm(passage) in _norm(source.get("text", ""))
        evidence.append({"source_id": source_id, "passage": passage[:400], "verified": verified})
    winner = data.get("winner")
    return {
        "winner": winner if winner in ("a", "b") else None,
        "subject_a": subject_a,
        "subject_b": subject_b,
        "verdict": str(data.get("verdict", ""))[:300],
        "reasoning": str(data.get("reasoning", ""))[:600],
        "evidence": evidence,
    }


def _norm(text: str) -> str:
    return normalize_for_match(text)


def build_matchup(question: str, report: dict, sources: list[dict], errors: list[str] | None = None) -> dict | None:
    """Ask the LLM for a structured VS card grounded in the report's sources.

    Returns None when no LLM is configured or the response cannot be parsed; failures are
    recorded in `errors` so the report stays honest about what happened.
    """
    if get_llm_config() is None or not sources:
        return None
    findings_text = "\n".join(
        f"- ({f.get('support', 'direct')}) {f.get('claim', '')}" for f in report.get("findings", [])
    )
    user_prompt = (
        f"Research question: {question}\n\n"
        f"Report overview: {report.get('overview', '')}\n\n"
        f"Report findings:\n{findings_text or '(none)'}\n\n"
        f"Sources:\n{_build_context(sources)}"
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    try:
        data = None
        for attempt in range(2):
            raw = chat(messages, max_tokens=4096, reasoning_effort="low")
            if not raw:
                continue
            try:
                data = loads_lenient(raw)
                break
            except ValueError:
                if attempt == 1:
                    raise
        if data is None:
            raise ValueError("LLM returned an empty or unparseable response")
        sources_by_id = {s["id"]: s for s in sources}
        result = _normalize(data, sources_by_id)
        if result is None and errors is not None:
            errors.append("matchup LLM response was not a usable comparison structure")
        return result
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        if errors is not None:
            errors.append(f"matchup LLM failed: {exc}")
        return None