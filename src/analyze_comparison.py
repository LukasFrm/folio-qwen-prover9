import argparse, json, csv, statistics, hashlib, math
from pathlib import Path
from experiment_paths import RECORDED, load_dataset, results_argument


def stat(d):
    return {
        "n": len(d),
        "correct": sum(r["correct"] for r in d),
        "accuracy": sum(r["correct"] for r in d) / len(d),
        "invalid": sum(r["predicted_label"] == "Invalid" for r in d),
        "mean_seconds": statistics.mean(r["duration_seconds"] for r in d),
        "median_seconds": statistics.median(r["duration_seconds"] for r in d),
        "per_class": {
            label: {
                "n": len(s := [r for r in d if r["gold_label"] == label]),
                "correct": sum(r["correct"] for r in s),
            }
            for label in ["True", "False"]
        },
        "by_premises": {
            label: {
                "n": len(s := [r for r in d if (r["premise_count"] >= 5) == long]),
                "correct": sum(r["correct"] for r in s),
            }
            for label, long in [("2–4", False), ("5+", True)]
        },
        "errors": [r["id"] for r in d if not r["correct"]],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Recalculate G0/Q0 against the first-study reference."
    )
    results_argument(parser)
    args = parser.parse_args()
    results = args.results_dir.resolve()
    load_dataset()
    load = lambda n: [
        json.loads(x)
        for x in (
            (
                RECORDED
                if n in ["qwen3_8b_historical.jsonl", "prover9_folio50.jsonl"]
                else results
            )
            / n
        )
        .read_text()
        .splitlines()
    ]
    g = load("gemma7b_folio50.jsonl")
    q = load("qwen3_8b_fresh.jsonl")
    h = load("qwen3_8b_historical.jsonl")
    p = load("prover9_folio50.jsonl")
    assert len(g) == len(q) == len(h) == len(p) == 50
    assert {r["id"] for r in g} == {r["id"] for r in q} == {r["id"] for r in p}
    G = {r["id"]: r for r in g}
    Q = {r["id"]: r for r in q}
    H = {r["id"]: r for r in h}
    pairs = {
        "both_correct": [],
        "gemma_only_correct": [],
        "qwen_only_correct": [],
        "both_wrong": [],
    }
    for id in G:
        a, b = G[id]["correct"], Q[id]["correct"]
        pairs[
            (
                "both_correct"
                if a and b
                else (
                    "gemma_only_correct"
                    if a
                    else "qwen_only_correct" if b else "both_wrong"
                )
            )
        ].append(id)
    s = {
        "gemma": stat(g),
        "qwen_fresh": stat(q),
        "qwen_historical": stat(h),
        "paired_ids": pairs,
        "qwen_changed_from_historical": [
            id for id in Q if Q[id]["predicted_label"] != H[id]["predicted_label"]
        ],
        "without_ambiguous": {
            "gemma": stat([r for r in g if not r["ambiguity_exception"]]),
            "qwen": stat([r for r in q if not r["ambiguity_exception"]]),
        },
        "prover_verified": sum(r["fully_verified"] and r["matches_gold"] for r in p),
    }
    (results / "comparison_summary.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=2)
    )
    with (results / "comparison.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "gold",
                "Gemma",
                "Qwen_fresh",
                "Qwen_historical",
                "Gemma_correct",
                "Qwen_correct",
                "premise_count",
            ]
        )
        for id in G:
            w.writerow(
                [
                    id,
                    G[id]["gold_label"],
                    G[id]["predicted_label"],
                    Q[id]["predicted_label"],
                    H[id]["predicted_label"],
                    G[id]["correct"],
                    Q[id]["correct"],
                    G[id]["premise_count"],
                ]
            )
    print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
