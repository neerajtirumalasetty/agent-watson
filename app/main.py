import json
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.export import report_to_markdown
from app.llm import get_llm_config
from app.pipeline import run_research, run_research_stream
from app.scraper import extract_text, fetch_html
from app.search import search_all
from app.storage import get_report, list_reports, save_report

load_dotenv()

STATIC_DIR = Path(__file__).resolve().parent / "static"

SSE_HEADERS = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}

# Idempotency cache: maps client run_id -> finished result, so a reconnecting
# EventSource replays the saved report instead of re-running the pipeline.
RUN_CACHE: dict[str, dict] = {}
RUN_CACHE_LIMIT = 100

app = FastAPI(
    title="Agent Watson API",
    description="AI research agent: bounded multi-source research with claim-level citations",
    version="1.0.0",
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ResearchRequest(BaseModel):
    question: str = Field(..., min_length=5, description="Research question")
    scope: str | None = Field(None, description="Optional scope: time window, domains, source types")
    max_sources: int = Field(6, ge=3, le=10, description="Maximum number of sources to use")


class SearchRequest(BaseModel):
    query: str = Field(..., description="Search query")
    limit: int = Field(5, ge=1, le=20, description="Max results per source")


@app.get("/health")
def health():
    """Health check endpoint"""
    return {"status": "ok", "llm": "configured" if get_llm_config() else "fallback"}


@app.get("/", include_in_schema=False)
def root():
    """Serve the web UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/research")
def research(request: ResearchRequest):
    """Run the full research workflow and save the report."""
    try:
        report = run_research(request.question, request.scope, request.max_sources)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Research pipeline failed: {exc}")
    saved = save_report(request.question, request.scope, report)
    return {"report_id": saved["id"], "report": saved}


@app.get("/research")
def research_list(limit: int = Query(50, ge=1, le=200)):
    """List saved reports, newest first."""
    return {"count": len(list_reports(limit)), "reports": list_reports(limit)}


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@app.get("/research/stream")
def research_stream(
    question: str = Query(..., min_length=5, description="Research question"),
    scope: str | None = Query(None, description="Optional scope"),
    max_sources: int = Query(6, ge=3, le=10),
    run_id: str = Query(..., min_length=8, max_length=64, description="Client-generated idempotency key"),
):
    """Stream the research process as Server-Sent Events.

    Emits plan/search/select/extract/synthesize/matchup/validate events as they happen;
    the final "done" event carries the saved report. Reconnecting with the same run_id
    replays the saved result instead of re-running the pipeline.
    """
    cached = RUN_CACHE.get(run_id)
    if cached is not None and cached.get("done"):

        def replay():
            yield _sse({"type": "done", "report_id": cached["report_id"], "report": cached["report"]})

        return StreamingResponse(replay(), media_type="text/event-stream", headers=SSE_HEADERS)

    def generate():
        try:
            for event in run_research_stream(question, scope, max_sources):
                if event["type"] == "done":
                    saved = save_report(question, scope, event["report"])
                    RUN_CACHE[run_id] = {"done": True, "report_id": saved["id"], "report": saved}
                    if len(RUN_CACHE) > RUN_CACHE_LIMIT:
                        for stale_key in list(RUN_CACHE)[: len(RUN_CACHE) - RUN_CACHE_LIMIT]:
                            RUN_CACHE.pop(stale_key, None)
                    event = {"type": "done", "report_id": saved["id"], "report": saved}
                yield _sse(event)
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "message": f"Research pipeline failed: {exc}"})

    return StreamingResponse(generate(), media_type="text/event-stream", headers=SSE_HEADERS)


@app.get("/research/{report_id:int}")
def research_get(report_id: int):
    """Retrieve a full report by id."""
    report = get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@app.get("/research/{report_id:int}/export")
def research_export(report_id: int, format: str = Query("markdown", pattern="^(markdown|json)$")):
    """Export a report as Markdown or JSON."""
    report = get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    filename = f"research-report-{report_id}"
    if format == "json":
        return Response(
            content=json.dumps(report, indent=2, ensure_ascii=False),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
        )
    return PlainTextResponse(
        report_to_markdown(report),
        headers={"Content-Disposition": f'attachment; filename="{filename}.md"'},
    )


@app.get("/scrape")
def scrape(url: str = Query(..., description="Webpage URL to fetch and extract readable text from")):
    """Fetch a webpage and return its readable text content."""
    try:
        html = fetch_html(url)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise HTTPException(status_code=400, detail=f"Failed to fetch URL: {exc}")
    text = extract_text(html)
    return {
        "url": url,
        "length": len(text),
        "text": text
    }


@app.post("/search")
def search(request: SearchRequest):
    """Search across multiple sources (DuckDuckGo, Wikipedia)."""
    return search_all(request.query, request.limit)