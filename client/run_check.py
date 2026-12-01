"""ShipCheck client: start a run on a LangGraph server, stream it, answer the
ship-approval interrupt.

Examples:
  uv run python client/run_check.py --repo fixtures/repo-dirty --approve no-ship
  uv run python client/run_check.py --repo fixtures/repo-clean --approve ship --url http://localhost:2024
"""
from __future__ import annotations

import argparse
import json
import sys

from langgraph_sdk import get_sync_client


def _s(text: object) -> str:
    """Console-safe text (Windows cp1252 can't encode arrows etc.)."""
    return str(text).encode("ascii", "replace").decode("ascii")


def _content(m: object) -> str:
    if isinstance(m, dict):
        return str(m.get("content", ""))
    return str(getattr(m, "content", m))


def _stream(client, thread_id: str, seen: set | None = None, **kwargs) -> str:
    """Stream a run; returns 'interrupted' if the human gate fires."""
    seen = seen if seen is not None else set()
    for chunk in client.runs.stream(
        thread_id, "shipcheck", stream_mode=["updates", "messages-tuple"], **kwargs
    ):
        event, data = chunk.event, chunk.data
        if event == "error":
            print(f"\n=== SERVER ERROR ===\n{_s(data)}", file=sys.stderr)
            return "error"
        if event == "updates":
            if isinstance(data, dict) and "__interrupt__" in data:
                payload = data["__interrupt__"][0]["value"]
                print("\n=== HUMAN APPROVAL REQUIRED ===")
                print(f"recommendation: {payload['recommendation']}")
                print(f"findings: {len(payload['findings'])}")
                print(payload["report"])
                return "interrupted"
            for node, update in (data or {}).items():
                msgs = update.get("messages", []) if isinstance(update, dict) else []
                for m in msgs:
                    mid = m.get("id") if isinstance(m, dict) else getattr(m, "id", None)
                    if mid and mid in seen:
                        continue
                    if mid:
                        seen.add(mid)
                    print(f"  {_s(_content(m))}")
        elif event == "messages-tuple":
            msg, meta = data
            content = _content(msg)
            if content and meta.get("langgraph_node"):
                print(f"  token[{meta['langgraph_node']}]: {_s(content[:120])}")
    return "done"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:2024")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--base", default="HEAD~1")
    ap.add_argument("--approve", choices=["ship", "no-ship"], help="decision sent to the gate")
    ap.add_argument("--yes", action="store_true", help="skip interactive prompt")
    args = ap.parse_args()

    client = get_sync_client(url=args.url)
    thread = client.threads.create()
    tid = thread["thread_id"]
    print(f"thread: {tid}")

    seen: set = set()
    status = _stream(
        client, tid, seen, input={"repo_path": args.repo, "base_ref": args.base}
    )
    if status == "interrupted":
        decision = args.approve
        if decision is None:
            if args.yes:
                print("--yes given without --approve; aborting", file=sys.stderr)
                return 2
            decision = input("approve ship? [ship/no-ship]: ").strip()
        print(f"\nresuming with decision={decision}")
        status = _stream(client, tid, seen, command={"resume": {"decision": decision}})

    if status == "error":
        print("run failed on the server; see the error above and the server terminal", file=sys.stderr)
        return 1

    state = client.threads.get_state(tid)
    verdict = state.get("values", {}).get("verdict")
    print(f"\nfinal verdict: {verdict}")
    print(json.dumps({"verdict": verdict, "thread_id": tid}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
