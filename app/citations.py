import re

import httpx

from app.scraper import USER_AGENT
from app.textutil import normalize_for_match

WEAK_SUPPORT_RATIO = 0.4


def _normalize(text: str) -> str:
    return normalize_for_match(text)


def _terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 3}


def _check_url(url: str) -> dict:
    try:
        response = httpx.head(url, headers={"User-Agent": USER_AGENT}, timeout=10.0, follow_redirects=True)
        status = response.status_code
        if status >= 400:
            response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=10.0, follow_redirects=True)
            status = response.status_code
        return {"url": url, "reachable": status < 400, "status": status}
    except httpx.HTTPError as exc:
        return {"url": url, "reachable": False, "status": None, "error": str(exc)}


def validate_report(report: dict, sources: list[dict]) -> dict:
    """Check cited URLs exist, passages really appear in the source text, and claims are supported."""
    sources_by_id = {s["id"]: s for s in sources}
    cited_ids = set()
    for finding in report.get("findings", []):
        for citation in finding.get("citations", []):
            cited_ids.add(citation["source_id"])

    url_checks = []
    for source_id in sorted(cited_ids):
        source = sources_by_id.get(source_id)
        if source is None:
            url_checks.append({"source_id": source_id, "url": "unknown", "reachable": False, "status": None})
            continue
        check = _check_url(source["url"])
        check["source_id"] = source_id
        url_checks.append(check)

    passage_checks = []
    weak_support = []
    for finding in report.get("findings", []):
        claim_terms = _terms(finding["claim"])
        check_overlap = finding.get("support") == "direct"
        for citation in finding.get("citations", []):
            source = sources_by_id.get(citation["source_id"])
            found = False
            if source:
                found = _normalize(citation["passage"]) in _normalize(source["text"])
            passage_checks.append(
                {
                    "source_id": citation["source_id"],
                    "url": citation["url"],
                    "passage_found_in_source": found,
                }
            )
            if check_overlap and claim_terms and citation["passage"]:
                overlap = len(claim_terms & _terms(citation["passage"])) / len(claim_terms)
                if overlap < WEAK_SUPPORT_RATIO:
                    weak_support.append(
                        {"claim": finding["claim"][:120], "source_id": citation["source_id"], "overlap": round(overlap, 2)}
                    )

    reachable = sum(1 for c in url_checks if c["reachable"])
    passages_found = sum(1 for c in passage_checks if c["passage_found_in_source"])
    summary = (
        f"{reachable}/{len(url_checks)} cited URLs reachable; "
        f"{passages_found}/{len(passage_checks)} cited passages verified in source text; "
        f"{len(weak_support)} claim(s) with weak passage support."
    )
    return {
        "url_checks": url_checks,
        "passage_checks": passage_checks,
        "weak_support": weak_support,
        "summary": summary,
    }