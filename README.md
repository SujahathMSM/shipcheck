# ShipCheck — multi-agent release readiness on LangGraph

ShipCheck is a production-shaped **multi-agent system**: it ingests a git repo's
latest changes, fans out to parallel specialist agents (security, tests,
breaking changes), runs an adversarial critic, renders a release-readiness
report, and pauses at a **human approval gate** before returning a ship /
no-ship verdict. Same graph runs in local dev, self-hosted Docker, and
LangGraph Cloud.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the graph diagram and design notes.

## Quickstart

```bash
uv sync --group dev
uv run python scripts/make_fixture_repos.py   # demo target repos (clean + dirty)
uv run pytest -q                                # unit + e2e graph tests (offline fake model)
uv run python evals/eval_shipcheck.py           # verdict eval over fixtures
```

## Run the server + client (local dev)

```bash
cp .env.example .env          # set MISTRAL_API_KEY, or SHIPCHECK_FAKE_MODEL=1 for offline
uv run langgraph dev          # API on http://localhost:2024 (in-memory checkpointer)

uv run python client/run_check.py --repo fixtures/repo-dirty --approve no-ship
uv run python client/run_check.py --repo fixtures/repo-clean  --approve ship
```

The client streams every agent step, prints the report when the human gate
interrupts, then resumes with your decision. Final verdict is stored on the
thread (audit trail).

## Production — self-hosted (Docker)

```bash
docker compose up --build     # langgraph-api + Postgres (checkpointer) + Redis
# API on http://localhost:2024 ; client: --url http://<host>:2024
```

Enterprise self-hosted needs a LangGraph Platform license key in `.env`
(`LANGSMITH_LICENSE_KEY`). Postgres persistence is what makes the human-gate
interrupt resumable across restarts.

## Production — LangGraph Cloud

```bash
uv run langgraph deploy       # uses langgraph.json + Dockerfile; needs LANGCHAIN_API_KEY
```

CI (`.github/workflows/ci.yml`) runs pytest + the eval on every push.

## How a run works

1. Client starts a run on thread with `input={"repo_path", "base_ref"}`.
2. `ingest` collects diff, commit log, pytest output, secret-scan hits,
   breaking-change candidates (deterministic tools in `tools/repo_tools.py`).
3. `specialists` subgraph runs security / tests / breaking in parallel (`Send`).
4. `critic` red-teams the findings; `report` renders markdown + a rule-based
   recommendation (any critical/high finding → `no-ship`).
5. `human_gate` interrupts; resume with `{"decision": "ship" | "no-ship"}` —
   the human can override the recommendation either way.

LLM calls (Mistral via `langchain-mistralai`) only write narrative prose;
verdicts are rule-based over tool evidence, so tests run offline with
`SHIPCHECK_FAKE_MODEL=1`.
