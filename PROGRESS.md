# Agent Watson — Resume Note

Small state file so we can pick up instantly without re-searching old sessions.
If the session is ever lost, just tell the assistant: **"read PROGRESS.md"**.

## Where we are
- Project: **Agent Watson (Version A per the three-project guide)** — AI research agent, NOT just a backend. Named "Agent Watson" (Sherlock's analyst + IBM Watson nod) on Dec 31, 2026; tagline: "AI research agent — it follows the evidence". Folder name is still `research-agent`.
- Folder: `C:\Users\Smile plz\projects\research-agent`
- Current milestone: **Full guide workflow + live "research theater" streaming UI + head-to-head VS card + detective case-file theme on a full-screen app layout** ✅ (Dec 31, 2026)

## What it does (guide workflow → code)
1. Accept question + optional scope → `POST /research` or `GET /research/stream` (SSE) (`app/main.py`)
2. Generate search queries/angles → `app/planner.py` (LLM or heuristic fallback)
3. Search via permitted interfaces → `app/search.py` (DuckDuckGo HTML + Wikipedia API keyless; Brave/Tavily APIs if `BRAVE_API_KEY`/`TAVILY_API_KEY` set)
4. Select bounded relevant sources → `select_sources()` in `app/search.py` (dedupe by URL/title, rank by question-term + phrase relevance, per-domain cap, max 3–10 sources; returns `(selected, rejected)` with human-readable reject reasons for the theater UI)
5. Retrieve content + metadata → `app/extractor.py` (HTML/PDF/text; title, publisher/domain, published date from meta tags, retrieval date)
6. Extract passages, dedupe → `extract_passages()` (sentence chunks, relevance-ranked, boilerplate/artifact stripping in `app/scraper.py`)
7. Compare sources → `app/synthesis.py` (LLM JSON synthesis with verbatim quoted passages; difflib repair snaps drifted quotes back to real source text and marks `repaired: true`; deterministic extractive fallback)
8. Claim-level citations → every finding carries `{source_id, url, passage}`
9. Validate citations → `app/citations.py` (URL reachability via HEAD/GET, unicode-tolerant passage-actually-in-source check, weak-support flagging for `direct` claims only)
10. Head-to-head VS card → `app/matchup.py` (comparison questions detected by regex; LLM builds winner/stats/verdict/evidence JSON; evidence passages checked verbatim like citations)
11. Structured report + export → guide's report structure; `app/export.py` (Markdown/JSON, incl. `## Head-to-head` section); persisted in SQLite via `app/storage.py`

### Research theater (streaming UI)
- `run_research_stream()` in `app/pipeline.py` is a generator yielding events: `plan, search, search_error, select, extract, status, synthesize, matchup, validate, done, error`
- `GET /research/stream?question=...&run_id=...` serves them as SSE; `run_id` gives idempotent replay from `RUN_CACHE` (last 100 runs) so a client reconnect never re-runs research
- Frontend (`app/static/index.html`) animates each step live: search chips, kept/rejected source lists with reasons, extract progress, then renders the report + VS card (stat bars animate, ⚡ marks stat winners)
- Client must close the EventSource on `done`/`error` (reconnect-without-close would replay; with `run_id` it replays from cache, cheaply)

### Detective case-file theme + full-screen layout (frontend)
- **Layout**: `body` is a 100vh flex column (no page scroll); slim header with theme toggle; Research view = fixed 340px sidebar (question/scope/max/run) + scrollable main column; reports & search views render results in `repeat(auto-fill, minmax(320px,1fr))` grids. Reports render into a `.cf-report` CSS grid (`minmax(330px,1fr)`, `.cf-wide` = full-span) so findings/dossiers tile across the screen instead of one narrow paper column. Collapses to one column ≤900px.
- **Case-file theme** (default ON, `#cf-toggle` button, persisted in `localStorage` key `ra_casefile`, re-renders the open report on toggle): manila-paper `.casefile` sheet (ruled-line gradient, Courier New), folder-tab header (`CASE FILE #id`), ink stamps (CONFIDENTIAL / AI-ANALYZED vs FIELD NOTES / VERDICT REACHED vs INVESTIGATION OPEN), push pins (`.cf-pin` red/blue/green/amber) + tape (`.cf-tape`) on cards, slight per-card rotation.
- **Detective highlighting** (`cfMark`/`cfTerms` in index.html): one-pass regex over escaped text — yellow marker (`mark.cf-hl`) on years, currency (₹/$/€/£ + crore/million/…), percentages, 4+ digit numbers; red hand-drawn-style circles (`mark.cf-kw`) on question keywords (stopword-filtered, ≤2 circles per term). Applied to overview, findings, and all list sections. Escapes per-segment, XSS-safe (verified).
- **Evidence board**: `.cf-board` card with two pinned node columns (EXHIBIT A… ↔ S1…); `drawBoard()` measures nodes and draws sagging red-thread SVG béziers + pin dots between each finding and its cited sources (deterministic per-thread sag), redraws on window resize; clicking a finding node scrolls to its exhibit card with a flash animation.
- **Detective section labels** (clean label kept as `.cf-sub` hint): Preliminary assessment, Final showdown (matchup; winner gets a green "Winner" stamp), Evidence board, Exhibit A–Z (findings), Consistent/Conflicting testimony, Timeline & context, Open leads, Dossier S# cards (case-file) or sources table (clean), Forensic analysis (validation + weak support + failed sources + `llm_errors`), Investigator's notes (limitations).
- One renderer (`renderReport`) serves both themes; `.casefile` class on the mount switches all styling. Clean theme = previous dark look, now on the wide grid.

## Files
- `app/main.py` — FastAPI app + endpoints (incl. SSE `/research/stream` with `RUN_CACHE` idempotency)
- `app/pipeline.py` — orchestrates the whole workflow as an event generator (+ non-streaming wrapper)
- `app/planner.py`, `app/search.py`, `app/extractor.py`, `app/synthesis.py`, `app/citations.py`, `app/matchup.py`
- `app/scraper.py` — fetch + text extraction (Wikipedia-safe User-Agent with contact email; artifact stripping)
- `app/llm.py` — OpenAI-compatible chat wrapper (model fallback chain, rate-limit-aware retry, empty-content retry) + extractive fallback summarizer
- `app/textutil.py` — shared term/phrase extraction, `normalize_for_match` (unicode-tolerant comparison), `loads_lenient`/`complete_truncated_json` (salvage truncated/fenced/prose-wrapped LLM JSON)
- `app/storage.py` — SQLite (`data/reports.db`), `app/export.py` — Markdown report renderer
- `app/static/index.html` — web UI (vanilla JS): full-screen layout, case-file theme toggle, New research (live theater + sidebar) / Reports / Search tabs; exhibit cards with S# citation chips + excerpt slips; evidence board with red threads; VS card; validation + llm_errors; export buttons

## How to run
```
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```
UI: http://127.0.0.1:8000 · API docs: http://127.0.0.1:8000/docs

## Env config
- `.env` exists with `GROQ_API_KEY` (LLM active; `/health` reports "configured") — git-ignored via `.gitignore`
- Optional extras: `OPENAI_API_KEY`, or `LLM_API_KEY` + `LLM_BASE_URL` + `LLM_MODEL` for any OpenAI-compatible provider; `BRAVE_API_KEY` / `TAVILY_API_KEY` for reliable search
- Report badge shows `llm`, `llm-partial`, or `fallback`; failed LLM calls are recorded in `report.llm_errors` (no more silent fallbacks)

## Gotchas learned
- Groq retired `llama-3.3-70b-versatile` (Dec 2026) — default model is now `openai/gpt-oss-120b`, with `openai/gpt-oss-20b` as automatic fallback (`fallback_models` in `llm.py`). Check https://api.groq.com/openai/v1/models if LLM calls start 404-ing.
- **Groq gpt-oss models are reasoning models**: on long prompts they can burn the whole output budget on hidden reasoning tokens and return HTTP 200 with `content: null`. Fix: pass `reasoning_effort="low"` + generous `max_tokens` on ALL big LLM calls — planner (1024), synthesis (8192), matchup (4096) all do now; `chat()` treats empty content as a soft failure, retries, and falls through to the backup model. Verified: reasoning drops ~2000→~500 tokens, content always present. This silently broke synthesis for report #11 before the fix.
- **Never fail silently**: every `return None` path in planner/synthesis/matchup must append to `llm_errors` — report #11 said "see llm_errors" while the list was empty, which is gaslighting, not engineering.
- Fallback extractive mode requires ≥2 question-term hits per passage; if nothing qualifies it now relaxes to ≥1 hit and labels the overview "weak matches — treat as leads". Conversational questions ("whats the reason") often only hit 1 term per passage.
- STOPWORDS now includes conversational contractions ("whats", "what's", "hows", "wheres", …) — "whats" in a question was scoring the WhatsApp Wikipedia article as relevant.
- Groq free tier throttles per-minute tokens: a big synthesis call can 429 the very next call. `chat()` now honours `retry-after`/`x-ratelimit-reset-tokens` headers (capped 1–15s) and falls through to the backup model (separate rate-limit pool).
- LLM JSON comes back truncated, fenced, or wrapped in prose — never `json.loads` raw. Use `textutil.loads_lenient()` everywhere (planner, synthesis, matchup).
- Passage validation must normalize unicode first (`normalize_for_match`): model quotes use curly quotes/exotic dashes/spaces that don't byte-match source text (was flagging ~50% of valid quotes as unverified).
- Windows console is cp1252 — any script printing report text needs `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`.
- Wikipedia 403s User-Agents without an email-style contact → UA in `scraper.py` has one (example.org placeholder). Keep it descriptive.
- DuckDuckGo HTML endpoint soft-blocks after repeated automated queries (returns 200 with zero results, no error). Pipeline degrades gracefully; set BRAVE_API_KEY/TAVILY_API_KEY for reliable search in heavy use.
- Relevance scoring must use the QUESTION terms, not the generated query angles, or boilerplate angle words ("overview", "risks") pollute rankings. Sources below `MIN_RELEVANCE` are dropped; if nothing passes, the report honestly says "no relevant sources found".
- Conversational questions need the LLM planner — fallback keyword queries work but can't do comparison/ranking.
- Weak-support check only applies to `direct` claims; `interpretation` claims are paraphrases by design.
- EventSource only works with GET; a sync generator in Starlette `StreamingResponse` runs in the threadpool (safe for blocking httpx). Client must close the stream on `done`/`error`.
- CSS: `.a .b > .c` does NOT match when `.a` and `.b` are on the SAME element — use the compound `.a.b > .c` (this silently killed the case-file card rotation at first).
- Never resolve `passage-i-j` / `ex-i` element IDs with `document.getElementById` when two reports can be mounted at once (research view + reports view) — scope lookups to the mount (`mount.querySelector`) or ids collide across renders.
- PowerShell 5.1 `Set-Content`/`Get-Content` round-trips mangle UTF-8 (₹ → â‚¹) when re-saving files — don't rewrite UTF-8 source files through PS pipelines; edit files with the editor tools and use `\uXXXX` escapes in test scripts.
- JS regex has no `(?s)` inline flag (that's .NET/Python) — use the `/s` flag or `[\s\S]`.
- Node one-liner trick for frontend testing: extract the `<script>` block from index.html, `eval` the needed functions with a `document.createElement` stub for `esc()`, and run them against live `/research/{id}` JSON (see cfMark: mark-balance + text-drift + XSS assertions).

## Resume / deployment status (Dec 31, 2026)
- Renamed to **Agent Watson** ("AI research agent — it follows the evidence"; Sherlock's-analyst + IBM Watson nod). Renamed in: index.html title/h1 (+`.tagline` CSS), main.py FastAPI title, `__init__.py`, scraper UA, README. Folder still `research-agent`.
- GitHub: **https://github.com/neerajtirumalasetty/agent-watson** (public) — pushed via saved Windows credential (`git:https://github.com`, works for API too). Commits: `8df37e0` initial, `a51810c` Render button, `00faa5d` HF Spaces metadata. No secrets committed (verified remote tree).
- Dockerfile + `.dockerignore` + `render.yaml` (Render blueprint: docker runtime, free plan, healthCheckPath /health, GROQ_API_KEY sync:false) ready in repo.
- **HF Spaces dead end**: creating a Docker space returns 402 — "hosting Gradio and Docker Spaces on free cpu-basic requires a PRO subscription" (only Static Spaces are free now). Account: neerajj06. User's pasted token should be revoked.
- Next deploy step: Render free tier via the button in README (https://render.com/deploy?repo=https://github.com/neerajtirumalasetty/agent-watson) — sign in with GitHub, paste GROQ_API_KEY in dashboard. No card needed.

## Version A boundaries respected
No login/account access, no unlimited crawling (bounded: ≤10 sources, single fetch each), no multi-agent, no knowledge graph, citations explicitly flagged as not-guaranteeing-correctness in every report's limitations.

## Homework for user
Read `app/pipeline.py` (the whole flow as an event generator), then `app/synthesis.py` (how findings + citations are built) and `app/matchup.py` (how the VS card is grounded in sources).

## Future ideas (Version B+)
Source-quality scoring, publication-date filters, more search providers, PostgreSQL, eval harness for the guide's Evaluation section, difflib repair for matchup evidence passages (same trick synthesis already uses).