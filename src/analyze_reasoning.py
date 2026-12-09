"""Score explicit final labels; ignore capitalization/Markdown, never inspect gold to parse."""

import argparse, csv, json, re, statistics
from pathlib import Path
from experiment_paths import RECORDED, load_dataset, results_argument

RESULTS = RECORDED
T = RESULTS / "thinking"


def load(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def label(r):
    if r["response"].get("done_reason") == "length":
        return "Invalid", "token_limit"
    text = (
        r["response"]
        .get("message", {})
        .get("content", "")
        .strip()
        .replace("**", "")
        .replace("`", "")
        .strip()
    )
    m = re.search(r"(?:^|\n)\s*final:\s*(true|false)\.?\s*$", text, re.IGNORECASE)
    return (
        (m.group(1).capitalize(), "valid") if m else ("Invalid", "missing_final_label")
    )


def enriched(path, normalize=False):
    rows = load(path)
    for r in rows:
        if normalize:
            r["strict_predicted_label"] = r["predicted_label"]
            r["strict_correct"] = r["correct"]
            r["predicted_label"], r["scoring_status"] = label(r)
            r["correct"] = r["predicted_label"] == r["gold_label"]
        else:
            r["scoring_status"] = "valid"
    return rows


def stats(rows):
    return {
        "n": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "accuracy": sum(r["correct"] for r in rows) / len(rows),
        "invalid": sum(r["scoring_status"] != "valid" for r in rows),
        "truncated": sum(r["response"].get("done_reason") == "length" for r in rows),
        "mean_seconds": statistics.mean(r["duration_seconds"] for r in rows),
        "median_seconds": statistics.median(r["duration_seconds"] for r in rows),
        "mean_output_tokens": statistics.mean(
            r["response"]["eval_count"] for r in rows
        ),
        "native_thinking_nonempty": sum(
            bool(r["response"].get("message", {}).get("thinking", "").strip())
            for r in rows
        ),
        "per_class": {
            v: {
                "n": len(rr := [r for r in rows if r["gold_label"] == v]),
                "correct": sum(r["correct"] for r in rr),
            }
            for v in ["True", "False"]
        },
        "errors": [r["id"] for r in rows if not r["correct"]],
        "format_errors": [r["id"] for r in rows if r["scoring_status"] != "valid"],
        "strict_correct": sum(r.get("strict_correct", r["correct"]) for r in rows),
        "without_ambiguous": {
            "n": len(
                rr := [r for r in rows if not r.get("ambiguity_exception", False)]
            ),
            "correct": sum(r["correct"] for r in rr),
        },
    }


def main():
    global RESULTS, T
    parser = argparse.ArgumentParser(
        description="Recalculate G0/Q0 and G1/Q1 scores and timings."
    )
    results_argument(parser)
    args = parser.parse_args()
    RESULTS = args.results_dir.resolve()
    T = RESULTS / "thinking"
    load_dataset()
    files = {
        "gemma_baseline": (RESULTS / "gemma7b_folio50.jsonl", False),
        "qwen_baseline": (RESULTS / "qwen3_8b_fresh.jsonl", False),
        "gemma_prompted": (T / "gemma7b_prompted.jsonl", True),
        "qwen_thinking": (T / "qwen3_8b_thinking.jsonl", True),
    }
    data = {k: enriched(p, n) for k, (p, n) in files.items()}
    assert all(len(x) == 50 and len({r["id"] for r in x}) == 50 for x in data.values())
    maps = {k: {r["id"]: r for r in x} for k, x in data.items()}
    assert all(set(m) == set(maps["gemma_baseline"]) for m in maps.values())
    result = {
        "scoring": "Last explicit FINAL: True/False line, case-insensitive, Markdown bold/code markers and optional final period ignored. A truncated answer or missing final label is a failure. No manual reassignment.",
        "runs": {k: stats(x) for k, x in data.items()},
        "changes": {},
    }
    for model, a, b in [
        ("gemma", "gemma_baseline", "gemma_prompted"),
        ("qwen", "qwen_baseline", "qwen_thinking"),
    ]:
        before, after = maps[a], maps[b]
        result["changes"][model] = {
            "fixed": [
                i for i in before if not before[i]["correct"] and after[i]["correct"]
            ],
            "regressed": [
                i for i in before if before[i]["correct"] and not after[i]["correct"]
            ],
            "still_wrong": [
                i
                for i in before
                if not before[i]["correct"] and not after[i]["correct"]
            ],
            "still_correct": [
                i for i in before if before[i]["correct"] and after[i]["correct"]
            ],
        }
    g, q = maps["gemma_prompted"], maps["qwen_thinking"]
    result["extended_pairs"] = {
        "both_correct": [i for i in g if g[i]["correct"] and q[i]["correct"]],
        "gemma_only": [i for i in g if g[i]["correct"] and not q[i]["correct"]],
        "qwen_only": [i for i in g if not g[i]["correct"] and q[i]["correct"]],
        "both_wrong": [i for i in g if not g[i]["correct"] and not q[i]["correct"]],
    }
    (T / "comparison_summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    with (T / "comparison.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(["id", "gold", *data.keys()])
        for i in g:
            w.writerow(
                [i, g[i]["gold_label"], *[maps[k][i]["predicted_label"] for k in data]]
            )
    for k in ["gemma_prompted", "qwen_thinking"]:
        (T / (k + "_scored.jsonl")).write_text(
            "".join(
                json.dumps(
                    {
                        kk: vv
                        for kk, vv in r.items()
                        if kk not in ["request", "response"]
                    },
                    ensure_ascii=False,
                )
                + "\n"
                for r in data[k]
            )
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
