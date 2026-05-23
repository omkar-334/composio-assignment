# Devlog: Tool Dependency Graph Builder

## Goal

Given a Composio tool (e.g. `GMAIL_REPLY_TO_THREAD`), find its precursor tools — the actions that must run first to provide required inputs like `thread_id`.

Build this for the **Google Super** and **GitHub** toolkits (1046 tools total), then visualize as an interactive graph.

---

## Iteration 1: LLM-based matching

**Approach:** Send tool summaries (name, description, required inputs) to Gemini Flash via OpenRouter in batches. Ask the LLM to identify which tools depend on which.

**Result:** 253 nodes, 217 edges. Worked but:

- Slow (~2 min for all batches)
- Non-deterministic
- Hard to validate — some edges looked plausible but were wrong
- Costs money per run

**Decision:** Can we do this without an LLM?

## Iteration 2: Code-based name matching

**Approach:** For each tool's required input param (e.g. `thread_id`), extract the entity (`thread`) and find producer tools with matching names (`LIST_THREADS`, `GET_THREAD`, etc.).

**Result:** 601 nodes, 5278 edges. Way too many — the entity extraction was too aggressive, returning individual words like "comment" which matched dozens of tools.

**Fix:** Only use full compound entity names (`issue_comment` not just `comment`), scope matches to same toolkit, filter out user-provided params like `owner`/`repo`.

**Result after fix:** 363 nodes, 800 edges. Much better. Key examples like `REPLY_TO_THREAD <- LIST_THREADS` checked out.

## Iteration 3: Adding output schema matching

**Key discovery:** The Composio Python SDK returns opaque output schemas (`{type: object, additionalProperties: true}`) with no field names. But the **REST API** (`/api/v3/tools`) returns richer schemas with actual typed properties for many tools.

Stats:

- Google Super: 186/223 tools have typed output schemas
- GitHub: only 5/823 have typed outputs (rest are opaque or description-only)

**Approach:** Fetch via REST API instead of SDK. Three matching strategies in priority order:

1. **Schema match** — Tool A's output schema has field `spreadsheetId`, Tool B requires `spreadsheetId` as input. Direct structural match.
2. **Name match** — Param `release_id` -> entity `release` -> match `LIST_RELEASES`. Fallback when no schema match exists.
3. **Description match** — Param description says "obtained by listing invitations" -> regex-match to `LIST_*INVITATION*` tools. Highest confidence but rare (only 17 edges).

**Filtering:** Only index producer tools (LIST/GET/CREATE/SEARCH/FETCH/FIND verbs). Exclude generic output keys (`id`, `status`, `name`, `url`, etc.) that would create false matches.

**Final result:** 392 nodes, 888 edges (228 schema, 643 name, 17 desc).

## Why not AST parsing?

These aren't source code functions — they're REST API definitions returned as JSON. There's no code to parse. The "AST equivalent" is the JSON schema itself, which is what we parse. The fundamental challenge is that output schemas are inconsistently defined across toolkits.

## Setup & Run

```bash
# 1. Create venv and install deps
python3 -m venv .venv
uv pip install -r requirements.txt --python .venv/bin/python
# or: .venv/bin/pip install -r requirements.txt

# 2. Set your Composio API key in .env
#    COMPOSIO_API_KEY=your_key_here
#    (OPENROUTER_API_KEY is optional — not used in final version)

# 3. Run
.venv/bin/python src/main.py

# 4. Open the output
open output/dep_graph.html
```

First run fetches tools from the Composio API and caches them in `data/`. Subsequent runs use the cache.
To re-fetch, delete the JSON files in `data/`.

## Tech stack

- Python 3.12, uv for package management
- `requests` — Composio REST API calls
- `networkx` — directed graph construction
- `pyvis` — interactive HTML visualization

## Files

- `src/config.py` — shared paths and env loading
- `src/fetch_tools.py` — fetch + cache tool schemas from Composio REST API
- `src/build_graph.py` — dependency analysis (schema/name/description matching)
- `src/visualize.py` — interactive HTML graph with pyvis
- `src/main.py` — entrypoint
- `requirements.txt` — Python dependencies
- `data/` — cached tool JSON from Composio API
- `output/` — generated graph HTML
