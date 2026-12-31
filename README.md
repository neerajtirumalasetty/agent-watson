---
title: Agent Watson
emoji: 🕵️
colorFrom: red
colorTo: indigo
sdk: docker
app_port: 8000
pinned: false
license: mit
short_description: AI research agent that follows the evidence
---

# Agent Watson

**AI research agent — it follows the evidence.**

Agent Watson takes a research question, plans search angles, retrieves a bounded set of
real web sources, extracts passages, and produces a structured report where **every
claim carries claim-level citations** that are verified against the actual source
text. It renders the whole investigation live as a "research theater", and presents
finished reports in a detective case-file UI with an evidence board that connects
findings to their sources with red threads.

Built as a from-scratch agent pipeline in Python — no agent frameworks, no
vector databases, no multi-agent orchestration. Plain, auditable engineering.

## What it does

```
question ──▶ planner ──▶ search ──▶ select ──▶ extract ──▶ synthesis ──▶ validation ──▶ report
              (angles)    (bounded)   (ranked,    (passages,   (claims +      (citations
                                            deduped)  quoted)     citations)     re-checked)
```

1. **Planning** — an LLM decomposes the question into search angles (deterministic
   keyword heuristic if no API key is configured).
2. **Bounded search** — DuckDuckGo HTML + Wikipedia API out of the box; Brave/Tavily
   if API keys are set. Hard cap of 5–10 sources per run, single fetch each.
3. **Source selection** — dedupe by URL/title, rank by question-term and phrase
   relevance, per-domain caps, honest reject reasons for anything dropped.
4. **Extraction** — HTML/PDF/text fetching with boilerplate stripping; passages are
   sentence chunks with metadata (publisher, published date, retrieval date).
5. **Synthesis** — the LLM produces findings as JSON: `{claim, support, citations}`
   with **verbatim quoted passages**. Quote drift is repaired with `difflib` against
   the real source text and flagged. With no LLM key, a deterministic extractive
   fallback still produces a citable report.
6. **Validation** — every cited URL is re-fetched (HEAD/GET) and every quoted passage
   is checked against the source with unicode-normalized matching; weak support is flagged.
7. **Head-to-head mode** — comparison questions ("X vs Y") automatically trigger a
   matchup card: winner, per-stat bars, verdict, and grounded evidence passages.
8. **Reports** — persisted in SQLite, exportable as Markdown or JSON.

## The UI

Single-page vanilla JS (no build step, no framework), served by FastAPI:

- **Research theater** — live SSE stream of the pipeline: search chips, kept/rejected
  sources with reasons, extraction progress, then the report assembles itself.
  Reconnects replay from an idempotency cache instead of re-running.
- **Detective case-file theme** (default) — manila paper, typewriter type, ink
  stamps, push pins; findings become "Exhibits", sources become "Dossier" cards.
  Automatic highlighting: yellow marker on numbers/currency/percentages/years,
  red-pen circles on question keywords.
- **Evidence board** — each finding is pinned next to its cited sources with sagging
  red SVG threads; click a node to jump to its exhibit.
- **Full-screen app layout** — sidebar + wide tiling grids, internal scrolling per pane.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | status + whether an LLM is configured |
| POST | `/research` | run the full pipeline (JSON body: `question`, `scope?`, `max_sources?`) |
| GET | `/research/stream` | SSE event stream (`plan, search, select, extract, synthesize, matchup, validate, done`), `run_id` for idempotent replay |
| GET | `/research` | list saved reports |
| GET | `/research/{id}` | full report JSON |
| GET | `/research/{id}/export?format=md\|json` | download report |
| GET | `/search?q=...&limit=...` | raw bounded search |

Interactive docs at `/docs`.

## Tech stack

Python 3.14 · FastAPI · httpx · BeautifulSoup4 · pypdf · SQLite · vanilla JS/SSE.
LLM via any OpenAI-compatible API (Groq `openai/gpt-oss-120b` by default, with
automatic fallback model and rate-limit-aware retries).

## Running locally

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt   # Windows (use ./venv/bin/pip on Linux)
copy .env.example .env                           # add GROQ_API_KEY (optional but recommended)
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000.

### Configuration (`.env`)

| Variable | Required | Notes |
|---|---|---|
| `GROQ_API_KEY` | recommended | enables LLM planning/synthesis/matchup; falls back to deterministic mode without it |
| `OPENAI_API_KEY` | optional | alternative LLM provider |
| `LLM_API_KEY` + `LLM_BASE_URL` + `LLM_MODEL` | optional | any OpenAI-compatible endpoint |
| `BRAVE_API_KEY` / `TAVILY_API_KEY` | optional | more reliable search than the keyless providers |

## Project layout

```
app/
  main.py        FastAPI app, REST + SSE endpoints, idempotent run cache
  pipeline.py    orchestrates the whole workflow as an event generator
  planner.py     question -> search angles (LLM + heuristic fallback)
  search.py      keyless + API search providers, bounded source selection
  extractor.py   HTML/PDF fetch, passage extraction, metadata
  scraper.py     fetching + boilerplate stripping (polite User-Agent)
  synthesis.py   LLM findings/citations + difflib quote repair + fallback
  citations.py   post-hoc validation of URLs and quoted passages
  matchup.py     head-to-head comparison cards
  llm.py         OpenAI-compatible chat wrapper (fallback chain, retries)
  textutil.py    term extraction, unicode-tolerant matching, lenient JSON
  storage.py     SQLite persistence
  export.py      Markdown/JSON report export
  static/index.html   the entire UI (vanilla JS, no build step)
Dockerfile       container build (uvicorn, port 8000)
render.yaml      one-click Render blueprint (set GROQ_API_KEY in dashboard)
```

## Deployment

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/neerajtirumalasetty/agent-watson)

The app is a single FastAPI process with a Dockerfile and a Render blueprint.
On any host: set `GROQ_API_KEY` (optional but recommended), run
`uvicorn app.main:app --host 0.0.0.0 --port $PORT`.

Note: reports live in a local SQLite file — on platforms with ephemeral disks
(e.g. Render's free tier) saved reports reset on restart/redeploy. Attach a
persistent volume or swap `storage.py` to Postgres for durable storage.
The free tier also sleeps after ~15 min idle — the first request after a
quiet period takes ~30-60s to wake the service.

## Design boundaries

Deliberately bounded: no logins or account access, no unlimited crawling
(max 10 sources, single fetch each), no multi-agent orchestration, no knowledge
graph. Every report states that citation presence does not guarantee correctness —
passages are verified verbatim, but interpretation remains the reader's.

## License

MIT