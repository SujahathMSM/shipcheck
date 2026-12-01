<div align="center">

# 🚦 ShipCheck

**Multi-agent release-readiness checker on LangGraph**

Point it at a git repo. Parallel specialist agents review the latest changes, a tool-calling critic verifies their findings against the code, and a human approves the ship / no-ship verdict.

[![CI](https://github.com/SujahathMSM/shipcheck/actions/workflows/ci.yml/badge.svg)](https://github.com/SujahathMSM/shipcheck/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12+-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C?logo=langchain&logoColor=white)
![Mistral](https://img.shields.io/badge/LLM-Mistral-FA520F)
![LangSmith](https://img.shields.io/badge/tracing-LangSmith-1C3C3C)
![Tests](https://img.shields.io/badge/tests-19%20passing-brightgreen)

<img src="docs/demo.gif" alt="ShipCheck demo: a run on a repo with a committed key and a failing test" width="900">

<sub>Condensed replay of a real run with Mistral models: the critic makes 11 tool calls, challenges two findings, and the human gate confirms <b>no-ship</b>.</sub>

</div>

---

## ✨ Highlights

| | |
|---|---|
| 🧩 **Multi-agent graph** | Security, tests and breaking-change agents run **in parallel** (`Send` fan-out inside a subgraph) on shared state with concat reducers. |
| 🔍 **Tool-calling critic** | Plans its own checks and calls read-only tools (`read_file`, `file_diff`, `list_changed_files`, `search_repo`, `commit_log`) to verify or challenge each finding, citing file and line. |
| 🛡️ **Guardrails in code** | Tools are bound to the repo under review, block path escapes and `.git` access, truncate output; unknown tools are refused; the critic loop is capped and forced to conclude. |
| ⚖️ **Rule-based verdicts** | Any critical/high finding → `no-ship`. LLMs write the narrative but never decide the verdict, so runs are reproducible and testable offline. |
| 🙋 **Human in the loop** | `interrupt()` pauses at an approval gate; the human can override either way. Checkpointed state (Postgres in Docker) survives restarts. |
| 🧾 **Audit trail** | Every agent message, critic tool call, report and decision is stored on the thread. |
| 🔀 **Model routing** | Small model for the specialists, larger model for the critic, configurable per role. |
| 📈 **Observability & evals** | LangSmith tracing, 19 tests (incl. checkpoint/resume), a fixture-based verdict eval, CI on every push. |

## 🗺️ How it works

```mermaid
flowchart LR
    START((start)) --> ingest["📥 ingest<br/>git diff · log · pytest · secret scan · breaking-change heuristics"]
    ingest --> fanout{{fan-out}}
    subgraph specialists ["specialists (parallel)"]
        security["🔐 security"]
        tests["🧪 tests"]
        breaking["💥 breaking"]
    end
    fanout --> security & tests & breaking
    security & tests & breaking --> critic["🔍 critic<br/>tool-calling, max 6 steps"]
    critic -. tools .-> repo[("📂 repo under review<br/>read-only")]
    critic --> report["📝 report<br/>rule-based recommendation"]
    report --> gate{"🙋 human gate<br/>interrupt()"}
    gate -->|ship / no-ship| END((end))
```

<details>
<summary><b>Step by step</b></summary>

1. The client starts a run on a thread with `{"repo_path": ..., "base_ref": "HEAD~1"}`.
2. **ingest** shells out to git and pytest and collects structured evidence (`tools/repo_tools.py`).
3. **specialists** turn their slice of the evidence into findings with a severity, plus a short LLM narrative.
4. **critic** reviews the findings with its tools and writes notes. It can add notes but cannot change the verdict.
5. **report** renders markdown and the rule-based recommendation.
6. **human_gate** interrupts; resume with `{"decision": "ship" | "no-ship"}`. The final verdict is stored on the thread.

</details>

<details>
<summary><b>Critic guardrails in detail</b></summary>

| Guardrail | Where |
|---|---|
| Tools are created per run and bound to that repo; the model never chooses the repo | `tools/critic_tools.py` → `make_critic_tools` |
| Paths are resolved and rejected if they leave the repo or touch `.git` | `_safe_path` |
| Tools are read-only; output truncated to 4,000 chars | `critic_tools.py` |
| Unknown tool names are refused; tool errors don't crash the run | `agents/critic.py` → `_run_tool_loop` |
| Max 6 model turns, then a forced final answer with tool calling switched off | `MAX_CRITIC_STEPS`, `FINALIZE_PROMPT` |
| Hidden reasoning blocks (e.g. Mistral "thinking") are stripped from the report | `llm.text_of` |
| Every tool call (name, args, clipped result) is logged in `critic_tool_calls` | `state.py` |

</details>

## 🔎 What the critic found in a real run

On the `repo-dirty` fixture (a committed key and an edited test), the critic called its tools and pushed back on the specialists:

> **Security finding over-rated:** `AKIAIOSFODNN7EXAMPLE` (`config.py:1`) is AWS's public documentation example key, not a live secret, and nothing imports `AWS_KEY`.
>
> **Tests finding confirmed, wrong direction:** `test_app.py:3` now asserts `add(1, 2) == 4` while `app.py:1-2` is unchanged and returns 3. Fix the test, not the app.

In an earlier run it also caught a **false positive in ShipCheck's own breaking-change heuristic** (a commit message that merely mentioned "BREAKING CHANGE"). That led to the stricter Conventional Commits rule now in `repo_tools.py`.

<details>
<summary><b>Sample report</b></summary>

```markdown
# ShipCheck release-readiness report

- **Repo:** `fixtures/repo-dirty`
- **Base ref:** `HEAD~1`
- **Recommendation:** **NO-SHIP**

## Findings

| Severity | Agent | Title | Evidence |
|---|---|---|---|
| high | security | Possible exposed secret: AWS access key ID | +AWS_KEY = "AKIAIOSFODNN7EXAMPLE" |
| high | tests | 1 test(s) failing | FAILED test_app.py::test_add - assert 3 == 4 |
| info | breaking | No breaking changes detected |  |

## Critic notes

Security finding over-rated: ... Tests finding confirmed, wrong direction: ...

_Critic verified with 11 tool call(s)._
```

</details>

## 📈 Observability

Traces go to LangSmith when `LANGSMITH_TRACING=true`. Model routing and the critic's tool use, from the LangSmith project overview:

<img src="docs/langsmith-models-tools.png" alt="LangSmith: spend by model and critic tool calls" width="900">

## 🚀 Quickstart

```bash
uv sync --group dev
uv run python scripts/make_fixture_repos.py   # demo repos: repo-clean and repo-dirty
uv run pytest -q                              # 19 tests, offline (fake model)
uv run python evals/eval_shipcheck.py         # verdict eval over the fixtures
```

<details>
<summary><b>Run with a real model (server + client)</b></summary>

```bash
cp .env.example .env              # set MISTRAL_API_KEY (or SHIPCHECK_FAKE_MODEL=1 for offline)
uv run langgraph dev --no-reload  # API on http://127.0.0.1:2024, opens LangGraph Studio
```

In a second terminal:

```bash
uv run python client/run_check.py --repo fixtures/repo-dirty --approve no-ship
uv run python client/run_check.py --repo fixtures/repo-clean --approve ship
```

The client streams every agent step, prints the report when the gate interrupts, then resumes with your decision.

`--no-reload` avoids dev-server restarts when files in the project (including `fixtures/`) change.

</details>

<details>
<summary><b>Configuration</b></summary>

| Variable | Default | Purpose |
|---|---|---|
| `MISTRAL_API_KEY` | – | Enables real model calls |
| `SHIPCHECK_MODEL_SPECIALIST` | `mistral-small-latest` | Model for the three specialists |
| `SHIPCHECK_MODEL_CRITIC` | `mistral-large-latest` | Model for the tool-calling critic |
| `SHIPCHECK_FAKE_MODEL` | `0` | `1` = deterministic offline model |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` | `false` / – | LangSmith tracing |

</details>

<details>
<summary><b>Deployment</b></summary>

**Self-hosted (Docker):** `docker compose up --build` starts the LangGraph API, Postgres (checkpointer) and Redis. This path needs a LangGraph Platform licence key in `.env` (`LANGSMITH_LICENSE_KEY`). Postgres persistence is what makes the human-gate interrupt resumable across restarts.

**LangGraph Cloud:** `uv run langgraph deploy` builds from `langgraph.json` and the `Dockerfile`.

</details>

## 🧪 Testing

- **Unit tests:** secret scanner, test-failure parser, breaking-change rules, critic tools and guardrails, model routing.
- **End-to-end:** full graph runs through the human gate, human override, checkpoint and resume, clear error on missing input.
- **Critic loop:** scripted models check tool-call recording, the step cap, the forced final answer and unknown-tool refusal.
- **Eval:** `evals/eval_shipcheck.py` checks the verdict on both fixtures. CI runs tests and eval on every push.

## 📁 Project structure

```
src/shipcheck/
  graph.py              # topology + exported `graph`
  state.py              # shared state, reducers, audit fields
  llm.py                # model routing + fake model + reasoning-block stripping
  agents/               # ingest, specialists, critic, report, gate
  tools/repo_tools.py   # git, pytest, secret scan, breaking-change heuristics
  tools/critic_tools.py # read-only, repo-scoped tools for the critic
client/run_check.py     # LangGraph SDK client: stream a run, answer the gate
evals/                  # fixture-based verdict eval
tests/                  # unit + e2e incl. checkpoint/resume
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for design notes.

---

<div align="center"><sub>Built by <a href="https://github.com/SujahathMSM">Sujahath</a> · Python · LangGraph · LangChain · Mistral · LangSmith</sub></div>
