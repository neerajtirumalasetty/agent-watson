import httpx

from app.citations import validate_report
from app.extractor import extract_source
from app.llm import get_llm_config
from app.matchup import build_matchup, detect_comparison
from app.planner import plan_queries
from app.search import available_engines, search_one, select_sources
from app.synthesis import synthesize
from app.textutil import terms


def run_research_stream(question: str, scope: str | None = None, max_sources: int = 6):
    """Execute the full Version A workflow, yielding progress events as it goes.

    Event types: plan, search, search_error, select, extract, status, synthesize,
    matchup, validate, done, error. The final "done" event carries the complete report.
    """
    llm_errors: list[str] = []
    try:
        queries = plan_queries(question, scope, llm_errors)
        if any("planner" in err for err in llm_errors):
            planner_source = "fallback"
        else:
            planner_source = "llm" if get_llm_config() is not None else "fallback"
        yield {"type": "plan", "source": planner_source, "queries": queries}

        candidates = []
        search_errors: dict[str, list[str]] = {}
        for query in queries:
            for engine in available_engines():
                try:
                    results = search_one(engine, query, 5)
                    candidates.extend(results)
                    yield {"type": "search", "query": query, "engine": engine, "count": len(results)}
                except (httpx.HTTPError, ValueError) as exc:
                    search_errors.setdefault(engine, []).append(f"{query}: {exc}")
                    yield {"type": "search_error", "query": query, "engine": engine, "error": str(exc)}

        selected, rejected = select_sources(candidates, question, scope, max_sources)
        yield {
            "type": "select",
            "candidates": len(candidates),
            "selected": [
                {"url": c["url"], "title": c["title"], "domain": c["domain"], "score": c.get("relevance_score", 0)}
                for c in selected
            ],
            "rejected": rejected[:15],
            "rejected_total": len(rejected),
        }

        terms_set = terms(question) | (terms(scope) if scope else set())
        sources = []
        failed_sources = []
        for cand in selected:
            try:
                source = extract_source(cand["url"], terms_set)
                source["id"] = len(sources) + 1
                source["snippet"] = cand["snippet"]
                sources.append(source)
                yield {
                    "type": "extract",
                    "url": source["url"],
                    "title": source["title"],
                    "status": "ok",
                    "passages": len(source["passages"]),
                    "chars": len(source["text"]),
                }
            except (httpx.HTTPError, ValueError) as exc:
                failed_sources.append({"url": cand["url"], "error": str(exc)})
                yield {
                    "type": "extract",
                    "url": cand["url"],
                    "title": cand.get("title", ""),
                    "status": "failed",
                    "error": str(exc),
                }

        if not selected:
            yield {
                "type": "status",
                "message": "No search result passed the relevance filter — the report will say so honestly.",
            }
            report = {
                "synthesis_source": "fallback",
                "overview": (
                    "No search result closely matched the question, so nothing was extracted or synthesized. "
                    "This usually means the question is too conversational for keyword search without an LLM "
                    "to plan better queries, or the available search sources did not return relevant pages."
                ),
                "findings": [],
                "agreements": [],
                "disagreements": [],
                "dates_and_context": [],
                "gaps": ["No relevant sources were retrieved for this question."],
                "limitations": [
                    "Try rephrasing with concrete keywords (e.g. specific company or product names).",
                    "Configure an LLM key (OPENAI_API_KEY / GROQ_API_KEY) for proper query planning and synthesis.",
                    "Configure a search API key (BRAVE_API_KEY / TAVILY_API_KEY) for more reliable search results.",
                ],
            }
        else:
            yield {"type": "status", "message": f"Synthesizing report from {len(sources)} source(s)…"}
            report = synthesize(question, scope, sources, queries, llm_errors)
            yield {"type": "synthesize", "mode": report.get("synthesis_source", "fallback")}

        if detect_comparison(question):
            if sources and get_llm_config() is not None:
                yield {"type": "status", "message": "Comparison question detected — building the head-to-head card…"}
                matchup = build_matchup(question, report, sources, llm_errors)
                report["matchup"] = matchup
                yield {"type": "matchup", "status": "done" if matchup else "failed"}
            else:
                report["matchup"] = None
                yield {"type": "matchup", "status": "skipped"}
        else:
            report["matchup"] = None

        report["question"] = question
        report["scope"] = scope
        report["queries"] = queries
        report["sources"] = sources
        report["failed_sources"] = failed_sources
        report["search_errors"] = search_errors
        report["llm_errors"] = llm_errors

        validation = validate_report(report, sources)
        report["validation"] = validation
        yield {"type": "validate", "summary": validation["summary"]}

        limitations = list(report.get("limitations", []))
        if failed_sources:
            limitations.append(f"{len(failed_sources)} selected source(s) could not be retrieved and are excluded.")
        if not sources:
            limitations.append("No sources could be retrieved; the report is based on search metadata only.")
        limitations.append("Citation presence does not guarantee correctness; verify passages and source quality independently.")
        report["limitations"] = limitations

        yield {"type": "done", "report": report}
    except Exception as exc:  # noqa: BLE001 — surfaced to the client as an error event
        yield {"type": "error", "message": str(exc)}


def run_research(question: str, scope: str | None = None, max_sources: int = 6) -> dict:
    """Execute the full workflow and return the final report (non-streaming API)."""
    report = None
    for event in run_research_stream(question, scope, max_sources):
        if event["type"] == "done":
            report = event["report"]
        elif event["type"] == "error":
            raise RuntimeError(event["message"])
    if report is None:
        raise RuntimeError("research pipeline ended without a report")
    return report