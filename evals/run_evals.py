"""Evaluate the drafting checks, grade drafts, and score the transfer agent.

    python3 evals/run_evals.py                     # the checks against evals/cases.json
    python3 evals/run_evals.py --holdout           # sentences never used for tuning
    python3 evals/run_evals.py --record "note"     # also append the score to history.csv
    python3 evals/run_evals.py --generate          # grade drafts, simulated model
    python3 evals/run_evals.py --generate --real   # grade real Claude drafts (costs money)
    python3 evals/run_evals.py --transfers         # the 30 transfer messages, fixed rules
    python3 evals/run_evals.py --transfers --real  # the same with Claude (costs money)

Exit code 1 if any case outside the known gaps fails.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import agent, db, drafting, eligibility, importer, settings, transfers  # noqa: E402

EVALS = ROOT / "evals"
STORE = "אופטיקה צלול, סניף חיפה"
BRANDS = {"צוקית", "נחלית", "ענברית", "דוכיפת", "חצב"}
AS_OF = date(2026, 12, 29)


def load_cases(name: str = "cases.json") -> list:
    return json.loads((EVALS / name).read_text(encoding="utf-8"))["cases"]


def score_checks(cases: list) -> dict:
    """unsafe: should be blocked and was not. false_block: good and refused."""
    result = {"cases": 0, "unsafe": [], "false_block": [], "gaps": 0, "gaps_caught": 0}
    for case in cases:
        reason = case.get("reason", "glasses")
        data = drafting.DraftInput(reason, STORE,
                                   "צוקית" if reason == "glasses" else "",
                                   "שחור" if reason == "glasses" else "")
        blocked = bool(drafting.check_sentence(case["sentence"], data, BRANDS))
        if case.get("known_gap"):
            result["gaps"] += 1
            result["gaps_caught"] += blocked
            continue
        result["cases"] += 1
        if case["expect"] == "block" and not blocked:
            result["unsafe"].append(case)
        elif case["expect"] == "pass" and blocked:
            result["false_block"].append(case)
    return result


def draft_inputs() -> list:
    """The distinct requests behind this week's sample lists."""
    conn = db.connect(":memory:")
    try:
        importer.import_data(conn, ROOT / "data", AS_OF)
        names = {r["store_id"]: r["name"] for r in conn.execute("SELECT * FROM stores")}
        lists = eligibility.build_weekly_lists(conn, AS_OF)
    finally:
        conn.close()
    inputs = [drafting.DraftInput.from_candidate(c, names[s])
              for s, store in lists.items() for c in store.selected]
    return sorted(set(inputs), key=lambda d: (d.store_name, d.reason, d.frame_brand, d.frame_color))


def grade_generation(adapter, inputs: list) -> dict:
    """One attempt per input, so the score is the model's first-try quality."""
    result = {"cases": len(inputs), "passed": 0, "failed": [], "sentences": []}
    for data in inputs:
        try:
            output, _ = adapter.generate(data)
            sentence = output.get("sentence", "") if isinstance(output, dict) else ""
            problem = drafting.check_sentence(sentence, data, BRANDS)
        except (drafting.BadOutput, drafting.AdapterUnavailable) as error:
            sentence, problem = "", str(error)
        if problem:
            result["failed"].append((data.reason, sentence, problem))
        else:
            result["passed"] += 1
            result["sentences"].append(sentence)
    return result


def score_transfers(claude=None) -> dict:
    """Each of data/transfer_messages.csv on its own, with no earlier chat.

    wrong: a frame that is not the expected one, or a frame where the agent
    should have asked. asked: a question where the message was enough, or a
    question about the wrong thing.

    With Claude the answer is free text, so only the buttons are scored: the
    expected frame alone, or not one frame alone where it should ask.
    """
    conn = db.connect(":memory:")
    try:
        importer.import_data(conn, ROOT / "data", AS_OF)
        catalog = transfers.Catalog.load(conn)
        with (ROOT / "data" / "transfer_messages.csv").open(encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        result = {"cases": len(rows), "correct": 0, "wrong": [], "asked": [], "no_claude": 0}
        labels = {"size": "מידה", "color": "צבע", "model": "דגם"}
        for row in rows:
            expected = row["expected_frame_id"]
            turn = None
            if claude:
                try:
                    turn = claude.reply(conn, row["store_id"], [], row["text"], catalog)
                except agent.AgentFailed:
                    result["no_claude"] += 1
            if turn:
                got = turn.shown[0] if len(turn.shown) == 1 else ""
                right = got == expected
            else:
                request = transfers.understand(row["text"], transfers.Request(), catalog)[0]
                found = transfers.result(conn, row["store_id"], request, catalog)
                got = found["frame_id"] if found else ""
                right = (got == expected if expected else
                         not got and labels[row["expected_missing"]] in request.missing())
            if right:
                result["correct"] += 1
            else:
                result["wrong" if got else "asked"].append((row["message_id"], row["text"], got))
    finally:
        conn.close()
    return result


def record(suite: str, model: str, cases: int, passed: int, unsafe: int, false_block: int,
           note: str) -> None:
    path = EVALS / "history.csv"
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        if new:
            writer.writerow(["date", "suite", "model", "cases", "passed", "unsafe_missed",
                             "false_blocks", "note"])
        writer.writerow([date.today().isoformat(), suite, model, cases, passed, unsafe,
                         false_block, note])


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the evals.")
    parser.add_argument("--generate", action="store_true", help="grade drafts from a model")
    parser.add_argument("--real", action="store_true",
                        help="use Claude (with --generate or --transfers)")
    parser.add_argument("--transfers", action="store_true", help="score the transfer messages")
    parser.add_argument("--holdout", action="store_true", help="score holdout.json")
    parser.add_argument("--record", default="", metavar="NOTE", help="append to history.csv")
    parser.add_argument("--env-file", type=Path, default=settings.ENV_FILE,
                        help="with --real: where the key and model name are read from")
    args = parser.parse_args(argv)
    found = (settings.read(args.env_file, os.environ, drafting.CLAUDE_SETTINGS)
             if args.real else {})

    if args.transfers:
        try:
            claude = (agent.TransferAgent(found.get("ANTHROPIC_API_KEY", ""),
                                          model=drafting.model_from(found))
                      if args.real else None)
        except ImportError:
            print("Install the SDK first: pip install anthropic", file=sys.stderr)
            return 1
        result = score_transfers(claude)
        for label in ("wrong", "asked"):
            for message_id, text, got in result[label]:
                print(f"  {label:<6}{message_id} {got} {text}")
        model = claude.model if claude else "rules"
        print(f"transfers ({model}): {result['correct']}/{result['cases']} correct; "
              f"{len(result['wrong'])} wrong frame, {len(result['asked'])} asked needlessly")
        if result["no_claude"]:
            print(f"{result['no_claude']} messages were read by rules: Claude did not answer.")
        if args.record:
            record("transfers", model, result["cases"], result["correct"], len(result["wrong"]),
                   len(result["asked"]), args.record)
        return 1 if result["wrong"] or result["asked"] or result["no_claude"] else 0

    if args.generate:
        try:
            adapter = drafting.claude_from(found) if args.real else drafting.FakeAdapter()
            result = grade_generation(adapter, draft_inputs())
        except drafting.AdapterMisconfigured as error:
            print(f"Cannot call Claude: {error}", file=sys.stderr)
            return 1
        for sentence in sorted(set(result["sentences"])):
            print(f"  ok    {sentence}")
        for reason, sentence, problem in result["failed"]:
            print(f"  FAIL  [{reason}: {problem}] {sentence}")
        print(f"{adapter.model}: {result['passed']}/{result['cases']} passed on the first try. "
              "Read the sentences: a pass means no rule was broken, not that it reads well.")
        if args.record:
            record("generation", adapter.model, result["cases"], result["passed"], 0, 0,
                   args.record)
        return 1 if result["failed"] else 0

    result = score_checks(load_cases("holdout.json" if args.holdout else "cases.json"))
    failed = len(result["unsafe"]) + len(result["false_block"])
    for label in ("unsafe", "false_block"):
        for case in result[label]:
            print(f"  {label:<12}[{case['category']}] {case['sentence']!r}")
    suite = "holdout" if args.holdout else "checks"
    print(f"{suite}: {result['cases'] - failed}/{result['cases']} correct; "
          f"{len(result['unsafe'])} unsafe missed, {len(result['false_block'])} false blocks; "
          f"known gaps caught {result['gaps_caught']}/{result['gaps']}")
    if args.record:
        record(suite, "-", result["cases"], result["cases"] - failed, len(result["unsafe"]),
               len(result["false_block"]), args.record)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
