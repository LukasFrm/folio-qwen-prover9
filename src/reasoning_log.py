"""Display Ollama responses in the terminal without changing requests or scores."""

import argparse
import json
import re
import time
from pathlib import Path

from experiment_paths import RECORDED, case_id

SERIES_FILES = {
    "G0": "gemma7b_folio50.jsonl",
    "Q0": "qwen3_8b_fresh.jsonl",
    "G1": "thinking/gemma7b_prompted.jsonl",
    "Q1": "thinking/qwen3_8b_thinking.jsonl",
    "C0": "controlled_32768/responses.jsonl",
    "C1": "controlled_32768/responses.jsonl",
}


# Keep tabs and line breaks while stripping terminal escape/control characters.
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


class ResponseLog:
    """Accept either streamed message fragments or a single complete message."""

    def __init__(self, series, model, example_id):
        self.section = None
        heading = CONTROLS.sub("", f"[{series} | {model} | {example_id}]")
        print(f"\n{heading}", flush=True)

    def write(self, message):
        for field in ("thinking", "content"):
            text = message.get(field)
            if not text:
                continue
            if field != self.section:
                if self.section:
                    print()
                print(f"[{field}]")
                self.section = field
            print(CONTROLS.sub("", text), end="", flush=True)

    def finish(self):
        if self.section:
            print(flush=True)
        if self.section != "content":
            print("[no answer content]", flush=True)


def series_name(row):
    if "think" in row:
        return "C1" if row["think"] else "C0"
    family = "G" if row["request"]["model"].startswith("gemma") else "Q"
    return family + ("1" if "mode" in row else "0")


def show_response(row):
    log = ResponseLog(series_name(row), row["request"]["model"], row["id"])
    log.write(row["response"]["message"])
    log.finish()


def records(stream, follow, *, history=False):
    """Search existing rows for a selected case, or tail from the latest row."""
    if not follow:
        for line in stream:
            if line.strip():
                yield json.loads(line)
        return

    latest = None
    pending = b""
    for line in stream:
        if not line.endswith(b"\n"):
            pending = line
        elif line.strip():
            if history:
                yield json.loads(line)
            else:
                latest = line
    if latest:
        yield json.loads(latest)

    while True:
        chunk = stream.readline()
        if not chunk:
            time.sleep(0.25)
            continue
        pending += chunk
        if pending.endswith(b"\n"):
            if pending.strip():
                yield json.loads(pending)
            pending = b""


def show_result(row):
    status = row.get("scoring_status") or row.get("format_status")
    result = f"[result] predicted={row['predicted_label']} gold={row['gold_label']}"
    if "correct" in row:
        result += f" correct={row['correct']}"
    if status:
        result += f" status={status}"
    print(CONTROLS.sub("", result), flush=True)


def main():
    parser = argparse.ArgumentParser(
        description="Read raw second-study responses without running Ollama."
    )
    parser.add_argument(
        "path",
        type=Path,
        nargs="?",
        help="Raw JSONL file. With --case, defaults to the recorded C0/C1 pair.",
    )
    parser.add_argument("--case", type=case_id, metavar="ID", help="Select e.g. 033.")
    parser.add_argument(
        "--series",
        choices=SERIES_FILES,
        type=str.upper,
        help="Select one series, e.g. C1 (controlled) or Q1 (4,096 tokens).",
    )
    parser.add_argument(
        "--follow",
        action="store_true",
        help="Show the last complete response and follow new ones.",
    )
    args = parser.parse_args()
    if not args.path and not args.case:
        parser.error("Pass a response file or select --case ID.")
    if args.follow and not args.path:
        parser.error("To follow a running experiment, provide its response file.")
    path = args.path or RECORDED / SERIES_FILES[args.series or "C1"]
    matched = set()
    try:
        with path.open("rb") as stream:
            for row in records(stream, args.follow, history=bool(args.case)):
                series = series_name(row)
                if (not args.case or row["id"] == args.case) and (
                    not args.series or series == args.series
                ):
                    if args.case and not matched:
                        prompt = row["request"]["messages"][-1]["content"]
                        print(f"[{args.case} | prompt]\n{CONTROLS.sub('', prompt)}")
                    show_response(row)
                    show_result(row)
                    matched.add(series)
                    if args.case and (
                        args.series or "think" not in row or matched == {"C0", "C1"}
                    ):
                        break
                if args.follow and "total" in row:
                    if row["completed"] + 1 == row["total"]:
                        break
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, KeyError) as error:
        parser.error(f"Cannot read raw responses from {path}: {error}")
    if not matched and (args.case or args.series):
        selected = " ".join(x for x in (args.case, args.series) if x)
        parser.error(f"No saved response for {selected} in {path}.")


if __name__ == "__main__":
    main()
