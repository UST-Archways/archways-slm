"""Precompute the phone flow test's search results (cold Ollama queries).

Evidence, not pytest. For each test question in --questions (a local,
gitignored JSON list of {id, category, question, expected}):

1. The query call exactly as the phone sends it (assistant.py flow():
   query v1 filled with today's Manila date, render_qwen3, raw), cold
   (keep_alive 0), the probe's sampling options, num_predict 64 (assistant-ts
   N_PREDICT.query), CPU only, NO format: assistant-ts sends no grammar, so
   this is the reply the phone should reproduce. A second call WITH the
   arguments schema as format (what the probes ran) is recorded too, only
   to show whether the two differ.
2. parse_query_reply() (the phone's parser) on the no-format reply, then
   the on-device-equivalent search, feedindex.search_feed(), with the frozen
   FINAL_V3 configuration (archways_assistant.frozen: rank_v2 with the
   question, and_v6, the first-500 excerpt, no retry; the phone defaults
   since the 2026-12-12 v3 freeze) on the snapshot at the same instant. An
   invalid reply gets results null (the phone never searches then).
   The test app's askAssistant() then applies strip_nf_v1 and the v2
   rules (contradiction, echo, past_date, extract) by default.

--now ISO fixes the instant of both the query prompt's date and the search
window (an ISO 8601 date and time WITH an offset, e.g.
2026-11-20T09:00:00+08:00; converted to Manila). Without it the wall clock
is used, as before. The snapshot rows are dated 2026-11-06/07 and this
search has no window_v1, so a clock date after about 2026-12-07 finds
nothing: pass --now to keep the export comparable. The bundle records
now_source ("fixed" or "clock").

Writes one JSON file for the test app's fake search (--out, which must be
in a gitignored folder: it holds announcement text). Prints ids and
numbers only. Talks only to Ollama on localhost; reads the snapshot file,
never a database.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import httpx
from check_render import post
from probe_end_to_end import NUM_CTX, QUERY_PROMPT
from probe_tool_call import SAMPLING_OPTIONS, SCHEMA_PATH, git_commit, ollama_version

from archways_assistant.assistant import (
    MANILA,
    ContractError,
    fill_prompt,
    parse_query_reply,
)
from archways_assistant.feedindex import search_feed
from archways_assistant.frozen import FINAL_V3
from archways_assistant.render import render_qwen3
from archways_assistant.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SNAPSHOT = ROOT / "data" / "local" / "announcements_snapshot.json"
DEFAULT_QUESTIONS = ROOT / "data" / "local" / "flow_test_questions.json"
QUERY_N_PREDICT = 64  # assistant-ts N_PREDICT.query
if FINAL_V3.retry is not None:
    sys.exit("export_flow_test.py has no retry path")
OPTIONS = {
    **SAMPLING_OPTIONS,
    "num_ctx": NUM_CTX,
    "num_gpu": 0,
    "num_predict": QUERY_N_PREDICT,
}
QUESTION_KEYS = {"id", "category", "question", "expected"}


def parse_now(text: str) -> datetime:
    """--now: an ISO 8601 date and time with an offset, as a Manila instant."""
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "--now must be an ISO 8601 date and time, e.g. 2026-11-20T09:00:00+08:00"
        ) from None
    if value.tzinfo is None or "T" not in text:
        raise argparse.ArgumentTypeError(
            "--now needs a date, a time and an offset, e.g. 2026-11-20T09:00:00+08:00"
        )
    return value.astimezone(MANILA)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default="qwen3:0.6b")
    parser.add_argument(
        "--now",
        type=parse_now,
        default=None,
        help="fixed instant, ISO 8601 with offset (default: the wall clock)",
    )
    args = parser.parse_args()

    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    for item in questions:
        if set(item) != QUESTION_KEYS:
            sys.exit(
                f"question {item.get('id')!r}: keys must be {sorted(QUESTION_KEYS)}"
            )
    rows = load_snapshot(args.snapshot).rows
    contract = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    now = datetime.now(MANILA) if args.now is None else args.now
    system = fill_prompt(QUERY_PROMPT.read_text(encoding="utf-8"), now)

    with httpx.Client(timeout=300, trust_env=False) as client:

        def query(question: str, fmt=None) -> str:
            payload = {
                "model": args.model,
                "prompt": render_qwen3(
                    [
                        {"role": "system", "content": system},
                        {"role": "user", "content": question},
                    ]
                ),
                "raw": True,
                "stream": False,
                "options": OPTIONS,
                "keep_alive": 0,
            }
            if fmt is not None:
                payload["format"] = fmt
            return post(client, "/api/generate", payload)["response"]

        version = ollama_version(client)
        print(
            f"ollama {version}  commit {git_commit()}  model {args.model}  "
            f"config {FINAL_V3}  snapshot rows {len(rows)}  questions {len(questions)}  "
            f"now {now.isoformat()} ({'clock' if args.now is None else 'fixed'})"
        )
        cases = []
        for item in questions:
            reply = query(item["question"])
            reply_format = query(item["question"], contract["$defs"]["arguments"])
            try:
                arguments = parse_query_reply(reply)
            except ContractError:
                arguments = None
            results = (
                None
                if arguments is None
                else search_feed(
                    rows,
                    arguments,
                    now,
                    contract,
                    question=item["question"],
                    rank=FINAL_V3.rank,
                    matcher=FINAL_V3.matcher,
                    excerpt=FINAL_V3.excerpt,
                )
            )
            cases.append(
                {
                    **item,
                    "ollama_reply": reply,
                    "ollama_arguments": arguments,
                    "ollama_reply_with_format": reply_format,
                    "results": results,
                }
            )
            ids = None if results is None else [r["id"] for r in results]
            print(
                f"{item['id']}: valid {arguments is not None}, "
                f"same with format {reply.strip() == reply_format.strip()}, "
                f"results {ids}"
            )

    bundle = {
        "generated_at": now.isoformat(),
        "now_ms": int(now.timestamp() * 1000),
        "now_source": "clock" if args.now is None else "fixed",
        "ollama": version,
        "commit": git_commit(),
        "model": args.model,
        "matcher": FINAL_V3.matcher,
        "rank": FINAL_V3.rank,
        "excerpt": FINAL_V3.excerpt,
        "strip_nf": FINAL_V3.strip_nf,
        "rows": len(rows),
        "cases": cases,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(bundle, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(cases)} cases to {args.out}")


if __name__ == "__main__":
    main()
