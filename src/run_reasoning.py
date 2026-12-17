"""FOLIO-50: Qwen3 native thinking and Gemma prompted stepwise reasoning.
Gemma 7B has no native thinking switch. No results are called native Gemma thinking.
"""

import argparse, datetime, hashlib, json, platform, re, time, urllib.error, urllib.request
from pathlib import Path
from run_comparison import SYSTEM, prompt
from reasoning_log import show_response
from experiment_paths import (
    ROOT,
    DATA,
    RECORDED,
    load_dataset,
    results_argument,
    prepare_run,
    check_runtime,
    save_environment,
)

OUT = RECORDED / "thinking"
DATA_HASH = hashlib.sha256(DATA.read_bytes()).hexdigest()
OPTIONS = {
    "temperature": 0.6,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0,
    "repeat_penalty": 1.0,
    "seed": 42,
    "num_ctx": 8192,
    "num_predict": 4096,
}
REASONING_SYSTEM = SYSTEM.replace(
    "Return only the requested structured result.",
    """Reason through the premises before deciding. Check both the conclusion and its negation, using classical first-order logic and only the stated premises.
Keep your explanation concise. End your response with exactly one of these two final lines:
FINAL: True
FINAL: False
The final line must contain the single label you choose. Do not output both alternatives.""",
)
CONFIGS = [
    ("gemma7b_prompted", "gemma:7b-instruct", None),
    ("qwen3_8b_thinking", "qwen3:8b", True),
]


def api(path, data=None, timeout=900):
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/" + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as f:
        return json.load(f)


def read(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def make_body(model, think, e):
    b = {
        "model": model,
        "messages": [
            {"role": "system", "content": REASONING_SYSTEM},
            {"role": "user", "content": prompt(e)},
        ],
        "options": OPTIONS,
        "stream": False,
        "keep_alive": "10m",
    }
    if think is not None:
        b["think"] = think
    return b


def parse_response(response):
    content = response.get("message", {}).get("content", "").strip()
    content = content.replace("**", "").replace("`", "").strip()
    # Only a final answer line at the end of the final-content field is scored.
    m = re.search(r"(?:^|\n)\s*FINAL:\s*(True|False)\s*$", content)
    if response.get("done_reason") == "length":
        return "Invalid", "token_limit"
    if not m:
        return "Invalid", "missing_final_line"
    return m.group(1), "valid"


def run(mode, model, think, pilot=False, *, show_reasoning=False, case=None):
    path = OUT / (mode + ("_pilot" if pilot else "") + ".jsonl")
    records = read(path) if path.exists() else []
    seen = {r["id"] for r in records}
    if pilot:
        examples = [
            {
                "id": "synthetic-pilot",
                "source_example_id": "synthetic-pilot",
                "label": "True",
                "premise_count": 2,
                "ambiguity_exception": False,
                "premises": ["All birds are animals.", "Robin is a bird."],
                "conclusion": "Robin is an animal.",
            }
        ]
    else:
        examples = load_dataset(case)
    if not pilot:
        assert len(seen) == len(records) and [r["id"] for r in records] == [
            e["id"] for e in examples[: len(records)]
        ]
        assert all(
            r["dataset_sha256"] == DATA_HASH
            and r["options"] == OPTIONS
            and r["request"] == make_body(model, think, e)
            for r, e in zip(records, examples)
        )
    for e in examples:
        if e["id"] in seen:
            continue
        body = make_body(model, think, e)
        started = time.perf_counter()
        response = api("chat", body)
        seconds = time.perf_counter() - started
        pred, status = parse_response(response)
        row = {
            "id": e["id"],
            "source_example_id": e["source_example_id"],
            "gold_label": e["label"],
            "predicted_label": pred,
            "correct": pred == e["label"],
            "format_status": status,
            "premise_count": e["premise_count"],
            "ambiguity_exception": e["ambiguity_exception"],
            "duration_seconds": seconds,
            "model": model,
            "mode": mode,
            "native_thinking": think is True,
            "options": OPTIONS,
            "dataset_sha256": DATA_HASH,
            "request": body,
            "response": response,
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        with path.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        records.append(row)
        if show_reasoning:
            show_response(row)
        print(
            mode,
            e["id"],
            pred,
            e["label"],
            status,
            "seconds",
            round(seconds, 2),
            "tokens",
            response.get("eval_count"),
            "thinking_chars",
            len(response.get("message", {}).get("thinking", "")),
            flush=True,
        )
    print(
        "COMPLETE", mode, len(records), sum(r["correct"] for r in records), flush=True
    )


def main():
    global OUT
    p = argparse.ArgumentParser(
        description="Run G1 (Gemma prompted reasoning) and Q1 (Qwen thinking)."
    )
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--mode", choices=[x[0] for x in CONFIGS])
    results_argument(p, runner=True)
    args = p.parse_args()
    if args.pilot and args.case:
        p.error("--pilot uses a synthetic example and cannot be combined with --case.")
    selected = [c for c in CONFIGS if not args.mode or c[0] == args.mode]
    models = [c[1] for c in selected]
    root, version, tags = prepare_run(args, api, models)
    OUT = root / "thinking"
    OUT.mkdir(parents=True, exist_ok=True)
    envpath = OUT / "environment.json"
    save_environment(
        envpath,
        {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "platform": platform.platform(),
            "ollama": version,
            "tags": tags,
            "options": OPTIONS,
            "dataset_sha256": DATA_HASH,
            "system_prompt": REASONING_SYSTEM,
            "scoring": "FINAL line at end of message.content after removing Markdown bold and code markers. Truncation or missing final line counts as failure.",
            "scope": "One run per model. Compare configurations, not an isolated causal effect of thinking.",
        },
    )
    for mode, model, think in CONFIGS:
        if args.mode and args.mode != mode:
            continue
        metadata = OUT / f"{model.replace(':','_')}_metadata.json"
        if not metadata.exists():
            metadata.write_text(json.dumps(api("show", {"model": model}), indent=2))
        warm = {
            "model": model,
            "messages": [{"role": "user", "content": "Reply OK."}],
            "options": {**OPTIONS, "num_predict": 4},
            "stream": False,
            "keep_alive": "10m",
        }
        if think is not None:
            warm["think"] = False
        api("chat", warm)
        run(
            mode, model, think, args.pilot,
            show_reasoning=args.show_reasoning, case=args.case,
        )
    version, tags = check_runtime(api, models, args.ollama_version)
    (OUT / "end_environment.json").write_text(
        json.dumps(
            {
                "timestamp_utc": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
                "ollama": version,
                "tags": tags,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
