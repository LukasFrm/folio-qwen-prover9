"""Paired Qwen3 FOLIO-50 run: identical requests except the think boolean.

Fixed protocol is saved before the first scored request. No prompt tuning or
answer-dependent retries. Warm-up calls are synthetic and excluded from scoring.
"""

import argparse
import datetime
import hashlib
import json
import platform
import time
import urllib.request
from pathlib import Path

from analyze_reasoning import label
from run_comparison import prompt
from run_reasoning import REASONING_SYSTEM
from reasoning_log import ResponseLog

from experiment_paths import (
    ROOT,
    RECORDED,
    load_dataset,
    results_argument,
    prepare_run,
    check_runtime,
)

OUT = RECORDED / "controlled_32768"
MODEL = "qwen3:8b"
EXPECTED_DIGEST = "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
OPTIONS = {
    "temperature": 0.6,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0,
    "repeat_penalty": 1.0,
    "seed": 42,
    "num_ctx": 40960,
    "num_predict": 32768,
}
DATA = ROOT / "data" / "folio50.jsonl"
DATA_HASH = hashlib.sha256(DATA.read_bytes()).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def save(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2))
    tmp.replace(path)


def api(path, body=None):
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as f:
        return json.load(f)


def request(e, think):
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": REASONING_SYSTEM},
            {"role": "user", "content": prompt(e)},
        ],
        "think": think,
        "options": dict(OPTIONS),
        "stream": True,
        "keep_alive": "60m",
    }


def chat(body, status, *, show_reasoning=False):
    log = None
    if show_reasoning:
        log = ResponseLog("C1" if body["think"] else "C0", body["model"], status["id"])
    started = time.perf_counter()
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    content, thinking, last = [], [], started
    final = None
    with urllib.request.urlopen(req, timeout=300) as f:
        for line in f:
            if not line.strip():
                continue
            part = json.loads(line)
            if "error" in part:
                raise RuntimeError(part["error"])
            m = part.get("message", {})
            content.append(m.get("content", ""))
            thinking.append(m.get("thinking", ""))
            if log:
                log.write(m)
            elapsed = time.perf_counter() - started
            if time.perf_counter() - last >= 20:
                live = {
                    **status,
                    "updated_at_utc": now(),
                    "elapsed_seconds": elapsed,
                    "content_chars": sum(map(len, content)),
                    "thinking_chars": sum(map(len, thinking)),
                }
                save(OUT / "progress.json", live)
                if not log:  # Keep progress markers out of the streamed text.
                    print("PROGRESS", json.dumps(live), flush=True)
                last = time.perf_counter()
            if part.get("done"):
                final = part
    if final is None:
        raise RuntimeError("Stream ended without done response")
    final["message"] = {
        "role": "assistant",
        "content": "".join(content),
        "thinking": "".join(thinking),
    }
    seconds = time.perf_counter() - started
    if log:
        log.finish()
    return final, seconds


def modes_for(example):
    """Keep the original counterbalanced order even for a single even-numbered ID."""
    number = int(example["id"].rsplit("-", 1)[1])
    return (False, True) if number % 2 else (True, False)


def main():
    global OUT
    parser = argparse.ArgumentParser(
        description="Run paired C0/C1 with 32768 output tokens."
    )
    results_argument(parser, runner=True)
    args = parser.parse_args()
    root, version, tags = prepare_run(args, api, [MODEL])
    OUT = root / "controlled_32768"
    OUT.mkdir(parents=True, exist_ok=True)
    examples = load_dataset(args.case)
    total = 2 * len(examples)
    model_info = api("show", {"model": MODEL})
    model = next(m for m in tags["models"] if m["name"] == MODEL)
    assert model["digest"] == EXPECTED_DIGEST
    assert "thinking" in model_info["capabilities"]
    protocol = {
        "model": MODEL,
        "model_digest": EXPECTED_DIGEST,
        "dataset_sha256": DATA_HASH,
        "options": OPTIONS,
        "system_prompt": REASONING_SYSTEM,
        "n_per_mode": len(examples),
        "variable": "think",
        "levels": [False, True],
        "stream": True,
        "order": "Dataset ID order; odd IDs off then on, even IDs on then off.",
        "scoring": "Existing analyze_reasoning.label: final content only, case/Markdown/terminal-period normalization; truncation or missing FINAL is failure.",
        "context_rationale": "40960 total tokens accommodates 32768 output tokens plus the input; identical for both modes.",
        "seed_repetitions": 1,
        "warmup": "Reply OK., 4 output tokens, once per mode before scored requests.",
        "history": "No history across tasks. No gold labels or FOL formulas in the request.",
    }
    if args.case:
        protocol["case"] = args.case
    pf = OUT / "protocol.json"
    if pf.exists():
        assert json.loads(pf.read_text()) == protocol, "Protocol changed on resume"
    else:
        save(pf, protocol)
    env = {
        "timestamp_utc": now(),
        "platform": platform.platform(),
        "ollama": version,
        "model": model,
        "model_info": model_info,
    }
    ep = OUT / "environment.json"
    if ep.exists():
        old = json.loads(ep.read_text())
        assert old["ollama"] == version and old["model"]["digest"] == model["digest"]
        with (OUT / "resume_environment.jsonl").open("a") as f:
            f.write(json.dumps(env) + "\n")
    else:
        save(ep, env)
    rows_path = OUT / "responses.jsonl"
    rows = (
        [json.loads(s) for s in rows_path.read_text().splitlines()]
        if rows_path.exists()
        else []
    )
    seen = {(r["id"], r["think"]) for r in rows}
    assert len(rows) == len(seen)
    for r in rows:
        e = next(e for e in examples if e["id"] == r["id"])
        assert r["request"] == request(e, r["think"])
        assert r["dataset_sha256"] == DATA_HASH and r["model_digest"] == EXPECTED_DIGEST
    expected_order = [
        (e["id"], flag) for e in examples for flag in modes_for(e)
    ]
    assert [(r["id"], r["think"]) for r in rows] == expected_order[: len(rows)]
    if len(rows) == total:
        print("COMPLETE (already recorded)", len(rows), flush=True)
        return
    for think in [False, True]:
        warm = {
            "model": MODEL,
            "messages": [{"role": "user", "content": "Reply OK."}],
            "think": think,
            "options": {**OPTIONS, "num_predict": 4},
            "stream": False,
            "keep_alive": "60m",
        }
        result = api("chat", warm)
        with (OUT / "warmup.jsonl").open("a") as f:
            f.write(
                json.dumps(
                    {"timestamp_utc": now(), "request": warm, "response": result}
                )
                + "\n"
            )
    loaded = api("ps")
    save(OUT / "loaded_models.json", loaded)
    active = next(m for m in loaded["models"] if m["name"] == MODEL)
    assert active["context_length"] == OPTIONS["num_ctx"], active
    for e in examples:
        for think in modes_for(e):
            if (e["id"], think) in seen:
                continue
            body = request(e, think)
            status = {
                "id": e["id"],
                "think": think,
                "completed": len(rows),
                "total": total,
                "started_at_utc": now(),
            }
            save(OUT / "progress.json", status)
            print("START", json.dumps(status), flush=True)
            try:
                response, seconds = chat(
                    body, status, show_reasoning=args.show_reasoning
                )
            except Exception as error:
                with (OUT / "infrastructure_errors.jsonl").open("a") as f:
                    f.write(
                        json.dumps({**status, "error": repr(error), "request": body})
                        + "\n"
                    )
                raise
            row = {
                **status,
                "timestamp_utc": now(),
                "source_example_id": e["source_example_id"],
                "gold_label": e["label"],
                "premise_count": e["premise_count"],
                "ambiguity_exception": e.get("ambiguity_exception", False),
                "dataset_sha256": DATA_HASH,
                "model_digest": EXPECTED_DIGEST,
                "duration_seconds": seconds,
                "request": body,
                "response": response,
            }
            row["predicted_label"], row["scoring_status"] = label(row)
            row["correct"] = row["predicted_label"] == row["gold_label"]
            assert (
                response["prompt_eval_count"] + OPTIONS["num_predict"]
                <= OPTIONS["num_ctx"]
            )
            assert think or not response["message"]["thinking"]
            with rows_path.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
            rows.append(row)
            seen.add((e["id"], think))
            print(
                "DONE",
                e["id"],
                think,
                row["predicted_label"],
                e["label"],
                "seconds",
                round(seconds, 2),
                "tokens",
                response["eval_count"],
                "completed",
                len(rows),
                flush=True,
            )
    end_version, end_tags = check_runtime(api, [MODEL], args.ollama_version)
    end = {
        "timestamp_utc": now(),
        "ollama": end_version,
        "tags": end_tags,
        "ps": api("ps"),
    }
    save(OUT / "end_environment.json", end)
    assert end["ollama"] == version
    assert (
        next(m for m in end["tags"]["models"] if m["name"] == MODEL)["digest"]
        == EXPECTED_DIGEST
    )
    assert len(rows) == total
    save(
        OUT / "progress.json",
        {"completed": len(rows), "total": total, "finished_at_utc": now()},
    )
    print("COMPLETE", len(rows), flush=True)


if __name__ == "__main__":
    main()
