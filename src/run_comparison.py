import argparse, json, time, hashlib, urllib.request, platform, datetime
from pathlib import Path
from collections import Counter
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

RESULTS = RECORDED
SYSTEM = """You are solving a two-class logical reasoning problem.

You will receive a set of premises and a conclusion.

Every example has a known answer. Classify the conclusion as exactly one of:

True:
The conclusion logically follows from the premises.

False:
The negation of the conclusion logically follows from the premises.

Use only the information contained in the premises.
Do not rely on outside knowledge.

Return only the requested structured result."""
SCHEMA = {
    "type": "object",
    "properties": {"label": {"type": "string", "enum": ["True", "False"]}},
    "required": ["label"],
    "additionalProperties": False,
}
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 32}


def api(path, data=None):
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/" + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def prompt(e):
    ps = "\n".join(f"{i+1}. {p}" for i, p in enumerate(e["premises"]))
    return f"Premises:\n{ps}\n\nConclusion:\n{e['conclusion']}\n\nDetermine whether the conclusion is True or False."


def load(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def make_body(model, e):
    b = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt(e)},
        ],
        "format": SCHEMA,
        "stream": False,
        "options": OPTIONS,
        "keep_alive": "10m",
    }
    if model.startswith("qwen"):
        b["think"] = False
    return b


def run(model, *, show_reasoning=False, case=None):
    out = RESULTS / (
        "gemma7b_folio50.jsonl" if model.startswith("gemma") else "qwen3_8b_fresh.jsonl"
    )
    done = load(out) if out.exists() else []
    examples = load_dataset(case)
    ids = {r["id"] for r in done}
    assert len(ids) == len(done) and [r["id"] for r in done] == [
        e["id"] for e in examples[: len(done)]
    ]
    for r, e in zip(done, examples):
        assert r["dataset_sha256"] == hashlib.sha256(DATA.read_bytes()).hexdigest()
        assert r["request"] == make_body(model, e)
    if len(done) == len(examples):
        print("COMPLETE (already recorded)", model, len(done), flush=True)
        return
    meta = api("show", {"model": model})
    (RESULTS / f"{model.replace(':','_')}_metadata.json").write_text(
        json.dumps(meta, indent=2)
    )
    # Warm-up avoids treating model loading as inference latency.
    warm = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK."}],
        "stream": False,
        "options": {**OPTIONS, "num_predict": 4},
        "keep_alive": "10m",
    }
    if model.startswith("qwen"):
        warm["think"] = False
    api("chat", warm)
    for e in examples:
        if e["id"] in ids:
            continue
        body = make_body(model, e)
        start = time.perf_counter()
        response = api("chat", body)
        elapsed = time.perf_counter() - start
        raw = response["message"]["content"]
        try:
            pred = json.loads(raw)["label"]
            if pred not in ["True", "False"]:
                pred = "Invalid"
        except Exception:
            pred = "Invalid"
        row = {
            "id": e["id"],
            "source_example_id": e["source_example_id"],
            "gold_label": e["label"],
            "predicted_label": pred,
            "correct": pred == e["label"],
            "premise_count": e["premise_count"],
            "ambiguity_exception": e["ambiguity_exception"],
            "duration_seconds": elapsed,
            "model": model,
            "options": OPTIONS,
            "thinking": False if model.startswith("qwen") else "not_applicable",
            "dataset_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(),
            "request": body,
            "response": response,
        }
        with out.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        done.append(row)
        if show_reasoning:
            show_response(row)
        print(model, e["id"], pred, e["label"], round(elapsed, 3), flush=True)
    print("COMPLETE", model, sum(r["correct"] for r in done), len(done), flush=True)


def main():
    global RESULTS
    p = argparse.ArgumentParser(
        description="Run G0 (Gemma JSON) and Q0 (Qwen JSON, think=false)."
    )
    results_argument(p, runner=True)
    args = p.parse_args()
    models = ["gemma:7b-instruct", "qwen3:8b"]
    RESULTS, version, tags = prepare_run(args, api, models)
    env = {
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "ollama": version,
        "tags": tags,
        "dataset_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(),
    }
    save_environment(RESULTS / "environment.json", env)
    for m in models:
        run(m, show_reasoning=args.show_reasoning, case=args.case)
    version, tags = check_runtime(api, models, args.ollama_version)
    (RESULTS / "end_environment.json").write_text(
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
