# ShipCheck architecture

Multi-agent release-readiness system on LangGraph. One graph, three deployment
targets (`langgraph dev`, self-hosted Docker, LangGraph Cloud) — all driven by
`langgraph.json` → `src/shipcheck/graph.py:graph`.

```mermaid
flowchart LR
    START((START)) --> ingest
    ingest[ingest<br/>git diff/log · pytest · secret scan · breaking-change heuristics] --> spec
    subgraph specialists [specialists subgraph — parallel Send fan-out]
        direction LR
        security[security agent]:::par
        tests[tests agent]:::par
        breaking[breaking agent]:::par
    end
    spec --> critic[critic agent<br/>tool-calling verification of findings]
    critic --> report[report agent<br/>markdown report + rule-based recommendation]
    report --> gate{human_gate<br/>interrupt: ship?}
    gate -->|resume: decision| END((END))
    classDef par fill:#e8f0fe,stroke:#4285f4
```

## Why it's shaped this way

- **Shared state, concat reducers** (`state.py`): the three specialists run in
  parallel via `Send` and each appends `findings` without clobbering the others.
- **Subgraph for specialists**: nested compiled graph added as one node — the
  same pattern you'd use to swap in a whole team of agents behind one interface.
- **Rule-based verdicts, LLM narrative** (`llm.py`, `report.py`): verdicts are
  deterministic functions of tool evidence (any critical/high finding →
  `no-ship`), so behavior is reproducible and testable; the LLM only writes
  prose. `SHIPCHECK_FAKE_MODEL=1` runs everything offline.
- **Tool-calling critic with guardrails** (`agents/critic.py`,
  `tools/critic_tools.py`): the critic decides which tools to call to verify
  findings. Tools are bound to the repo under review, reject path escapes and
  `.git` access, truncate output, and the loop is capped at 6 model turns.
  Unknown tools are refused. Every call is recorded in `critic_tool_calls`.
  The critic can add notes but cannot change the rule-based verdict.
- **Model routing** (`llm.py`): small model for specialists, larger model for
  the critic, overridable per role via env vars.
- **Human-in-the-loop** (`agents/gate.py`): `interrupt()` pauses the run at the
  gate; the checkpoint (in-memory in dev, Postgres in the Docker/Cloud stack)
  makes the resume survive restarts. The human can override the recommendation.
- **Checkpointing**: `build_graph(checkpointer)` in tests; the platform
  attaches its own in production, which is what `docker-compose.yml` Postgres
  is for.

## Request lifecycle

1. Client creates a thread and starts a run:
   `input = {"repo_path": ..., "base_ref": "HEAD~1"}`.
2. `ingest` shells out to git/pytest and fills structured evidence.
3. Specialists fan out, each producing `Finding`s.
4. `critic` reviews, `report` renders markdown + recommendation.
5. `human_gate` interrupts; client resumes with
   `command={"resume": {"decision": "ship" | "no-ship"}}`.
6. Final state (report, verdict, full message history) is readable from the
   thread — the audit trail.

## Files

```
src/shipcheck/
  graph.py            # topology + exported `graph`
  state.py            # ShipCheckState (TypedDict + reducers)
  llm.py              # model factory (Mistral / fake)
  agents/             # ingest, specialists, critic, report, gate
  tools/repo_tools.py # git, pytest, secret scanner, breaking-change heuristics
client/run_check.py   # SDK client: stream run + answer the gate
evals/                # fixture-based verdict eval
tests/                # unit + full e2e incl. checkpoint/resume
langgraph.json        # graph registry for dev server / Cloud
Dockerfile            # LangGraph Platform image
docker-compose.yml    # api + postgres + redis (self-hosted prod)
```
