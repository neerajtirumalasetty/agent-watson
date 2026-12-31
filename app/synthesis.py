import difflib

import httpx

from app.llm import chat, get_llm_config
from app.textutil import loads_lenient, normalize_for_match
from app.textutil import terms as _terms

MAX_SOURCE_CHARS = 6000
MAX_FALLBACK_FINDINGS = 8


def _build_context(sources: list[dict]) -> str:
    blocks = []
    for source in sources:
        published = source.get("published") or "unknown date"
        blocks.append(
            f"[S{source['id']}] {source['title']}\n"
            f"URL: {source['url']}\n"
            f"Publisher: {source['publisher']} | Published: {published}\n"
            f"Content:\n{source['text'][:MAX_SOURCE_CHARS]}"
        )
    return "\n\n---\n\n".join(blocks)


def _fallback_synthesize(question: str, scope: str | None, sources: list[dict], queries: list[str]) -> dict:
    query_terms = _terms(question) | (_terms(scope) if scope else set())

    scored_passages = []
    for source in sources:
        for passage in source["passages"]:
            hits = len(_terms(passage) & query_terms)
            scored_passages.append((hits, source, passage))
    scored_passages.sort(key=lambda item: (-item[0], item[1]["id"]))

    qualified = [item for item in scored_passages if item[0] >= 2]
    weak_matches = False
    if not qualified:
        qualified = [item for item in scored_passages if item[0] >= 1]
        weak_matches = True

    findings = []
    for hits, source, passage in qualified[:MAX_FALLBACK_FINDINGS]:
        findings.append(
            {
                "claim": passage[:300] + ("…" if len(passage) > 300 else ""),
                "support": "extractive",
                "citations": [{"source_id": source["id"], "url": source["url"], "passage": passage}],
            }
        )

    if findings and weak_matches:
        overview = (
            f"{len(sources)} source(s) were retrieved for \"{question}\", but no passage matched two or more "
            "question terms. The closest single-term matches are quoted below — treat them as leads rather "
            "than conclusions."
        )
    elif findings:
        overview = (
            f"This report covers {len(sources)} source(s) retrieved for the question: \"{question}\". "
            f"The most relevant passages found are quoted below as findings. "
            "This synthesis was produced by the deterministic extractive fallback, "
            "so claims are direct excerpts rather than interpreted conclusions."
        )
    else:
        overview = (
            f"{len(sources)} source(s) were retrieved for \"{question}\", but no passage was sufficiently "
            "relevant to report as a finding. Configure an LLM key for proper synthesis, or rephrase "
            "the question with concrete keywords."
        )

    top_terms: dict[int, set[str]] = {}
    for source in sources:
        freq: dict[str, int] = {}
        for passage in source["passages"]:
            for term in _terms(passage):
                freq[term] = freq.get(term, 0) + 1
        top_terms[source["id"]] = {t for t, _ in sorted(freq.items(), key=lambda kv: -kv[1])[:15]}

    agreements = []
    ids = [s["id"] for s in sources]
    domain_by_id = {s["id"]: s["domain"] for s in sources}
    for i, id_a in enumerate(ids):
        for id_b in ids[i + 1:]:
            shared = sorted(top_terms.get(id_a, set()) & top_terms.get(id_b, set()))
            if len(shared) >= 3:
                agreements.append(
                    f"S{id_a} ({domain_by_id[id_a]}) and S{id_b} ({domain_by_id[id_b]}) both discuss: {', '.join(shared[:5])}"
                )
    agreements = agreements[:4]

    dates_and_context = []
    for source in sources:
        if source.get("published"):
            dates_and_context.append(f"S{source['id']} ({source['domain']}): published {source['published']}")
    if not dates_and_context:
        dates_and_context.append("Publication dates were not available from any retrieved source.")

    gaps = [f"No extractable content from {s['url']}" for s in sources if not s["passages"]]
    gaps.append("Automatic disagreement and gap analysis requires LLM mode; currently running in fallback mode.")

    return {
        "synthesis_source": "fallback",
        "overview": overview,
        "findings": findings,
        "agreements": agreements,
        "disagreements": [],
        "dates_and_context": dates_and_context,
        "gaps": gaps,
        "limitations": [
            "Fallback mode: claims are extractive excerpts, not LLM-synthesised conclusions.",
            "No automatic conflict detection between sources in fallback mode.",
            "The presence of a citation does not make a claim correct; inspect the quoted passages.",
        ],
    }


def _llm_synthesize(question: str, scope: str | None, sources: list[dict], queries: list[str], errors: list[str] | None = None) -> dict | None:
    system_prompt = (
        "You are a research synthesis engine. You will receive a research question and numbered sources [S1], [S2], ... "
        "with their text. Produce a structured report as ONLY valid JSON with exactly these keys:\n"
        "- overview: string, executive summary of what the sources collectively say\n"
        "- findings: array of {claim: string, support: \"direct\" or \"interpretation\", source_ids: array of ints, passage: string} "
        "where passage must be copied CHARACTER-FOR-CHARACTER from the source text as one contiguous excerpt — "
        "never paraphrase, never fix grammar, never reformat numbers or currency symbols\n"
        "- agreements: array of strings describing points sources agree on\n"
        "- disagreements: array of strings describing conflicting statements between sources\n"
        "- dates_and_context: array of strings with important dates, definitions and context\n"
        "- gaps: array of strings describing evidence gaps and unanswered questions\n"
        "- limitations: array of strings with confidence caveats\n"
        "Every finding must cite at least one source_id and include a verbatim passage. "
        "Do not invent facts not present in the sources."
    )
    user_prompt = f"Research question: {question}"
    if scope:
        user_prompt += f"\nScope: {scope}"
    user_prompt += f"\n\nSources:\n{_build_context(sources)}"
    try:
        raw = chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=8192,
            reasoning_effort="low",
        )
        if not raw:
            if errors is not None:
                errors.append("synthesis LLM returned an empty response after retries and model fallback")
            return None
        data = loads_lenient(raw)
        if not isinstance(data, dict):
            if errors is not None:
                errors.append("synthesis LLM response was not a JSON object")
            return None
        return {
            "synthesis_source": "llm",
            "overview": str(data.get("overview", "")),
            "findings": data.get("findings", []),
            "agreements": data.get("agreements", []),
            "disagreements": data.get("disagreements", []),
            "dates_and_context": data.get("dates_and_context", []),
            "gaps": data.get("gaps", []),
            "limitations": data.get("limitations", []),
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        if errors is not None:
            errors.append(f"synthesis LLM failed: {exc}")
        return None


REPAIR_RATIO = 0.8


def _repair_passage(passage: str, source: dict) -> str | None:
    """Snap a drifted 'verbatim' quote to the closest real passage in the source, if nearly identical."""
    target = normalize_for_match(passage)
    if not target:
        return None
    best = None
    best_ratio = 0.0
    for candidate in source.get("passages", []):
        norm = normalize_for_match(candidate)
        ratio = difflib.SequenceMatcher(None, target, norm).ratio()
        if ratio > best_ratio:
            best, best_ratio = candidate, ratio
    if best is not None and best_ratio >= REPAIR_RATIO:
        return best
    return None


def _attach_citations(findings: list, sources_by_id: dict[int, dict]) -> list[dict]:
    """Normalise LLM findings: map source_ids to citations carrying the exact passage.

    When the model's 'verbatim' quote drifted from the source text, the citation is
    snapped to the closest real passage (marked repaired=true) so the report quotes
    what the source actually says instead of a paraphrase.
    """
    normalised = []
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        claim = str(finding.get("claim", "")).strip()
        if not claim:
            continue
        passage = str(finding.get("passage", "")).strip()
        citations = []
        for source_id in finding.get("source_ids", []):
            try:
                sid = int(source_id)
            except (TypeError, ValueError):
                continue
            source = sources_by_id.get(sid)
            if not source:
                continue
            citation_passage = passage
            repaired = False
            source_norm = normalize_for_match(source.get("text", ""))
            if normalize_for_match(passage) not in source_norm:
                fixed = _repair_passage(passage, source)
                if fixed is not None and normalize_for_match(fixed) in source_norm:
                    citation_passage = fixed
                    repaired = True
            citations.append(
                {"source_id": sid, "url": source["url"], "passage": citation_passage, "repaired": repaired}
            )
        normalised.append(
            {
                "claim": claim,
                "support": finding.get("support", "direct"),
                "citations": citations,
            }
        )
    return [f for f in normalised if f["citations"]]


def synthesize(question: str, scope: str | None, sources: list[dict], queries: list[str], errors: list[str] | None = None) -> dict:
    """Compare findings across sources and produce the structured report sections."""
    sources_by_id = {s["id"]: s for s in sources}
    report = None
    if get_llm_config() is not None and sources:
        report = _llm_synthesize(question, scope, sources, queries, errors)
        if report is not None:
            report["findings"] = _attach_citations(report["findings"], sources_by_id)
    if report is None or not report.get("findings"):
        fallback = _fallback_synthesize(question, scope, sources, queries)
        if report is not None:
            for key in ("overview", "agreements", "disagreements", "dates_and_context", "gaps", "limitations"):
                if not report.get(key):
                    report[key] = fallback[key]
            report["synthesis_source"] = "llm-partial"
            return report
        if get_llm_config() is not None:
            fallback["limitations"].insert(
                0, "An LLM is configured but synthesis did not complete successfully; see llm_errors in the report data."
            )
        return fallback
    return report