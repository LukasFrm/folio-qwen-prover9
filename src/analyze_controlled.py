"""Validate complete matched requests and summarize the controlled comparison."""

import argparse
import csv
import hashlib
import json
import re
import statistics
from pathlib import Path
from zoneinfo import ZoneInfo
from datetime import datetime
from analyze_reasoning import label, stats
from run_controlled import OPTIONS, EXPECTED_DIGEST, request

from experiment_paths import ROOT, RECORDED, load_dataset, results_argument

T = RECORDED / "controlled_32768"


def load(p):
    return [json.loads(s) for s in p.read_text().splitlines() if s.strip()]


def heading_sensitivity(maps):
    """Post-hoc format-only check; preserve the pre-specified primary scores."""
    out = {
        "post_hoc": True,
        "rule": "Additionally remove a Markdown heading prefix (# through ######) before FINAL; all other parsing and truncation rules unchanged.",
        "runs": {},
    }
    for key, m in maps.items():
        correct, valid, changed = 0, 0, []
        for r in m.values():
            text = (
                r["response"]["message"]["content"].replace("**", "").replace("`", "")
            )
            normalized = re.sub(r"(?mi)^([ \t]*)#{1,6}[ \t]+(?=final:)", r"\1", text)
            rr = {
                **r,
                "response": {
                    **r["response"],
                    "message": {**r["response"]["message"], "content": normalized},
                },
            }
            pred, status = label(rr)
            correct += pred == r["gold_label"]
            valid += status == "valid"
            if pred != r["predicted_label"]:
                changed.append(
                    {
                        "id": r["id"],
                        "primary": r["predicted_label"],
                        "normalized": pred,
                        "correct": pred == r["gold_label"],
                    }
                )
        out["runs"][key] = {
            "n": len(m),
            "correct": correct,
            "valid": valid,
            "changed": changed,
        }
    return out


def main():
    global T
    parser = argparse.ArgumentParser(
        description="Validate C0/C1 pairs and recalculate scores and timings."
    )
    results_argument(parser)
    parser.add_argument(
        "--q1-reference",
        type=Path,
        default=RECORDED / "thinking/qwen3_8b_thinking.jsonl",
        help="Q1 responses for the historical case comparison; not used in C0/C1 scores.",
    )
    args = parser.parse_args()
    T = args.results_dir.resolve() / "controlled_32768"
    rows = load(T / "responses.jsonl")
    data = load_dataset()
    gold = {e["id"]: e for e in data}
    assert len(rows) == 100
    expected_order = [
        (e["id"], flag)
        for i, e in enumerate(data)
        for flag in ([False, True] if i % 2 == 0 else [True, False])
    ]
    assert [(r["id"], r["think"]) for r in rows] == expected_order
    assert [r["completed"] for r in rows] == list(range(100))
    maps = {
        key: {r["id"]: r for r in rows if r["think"] == flag}
        for key, flag in [("C0", False), ("C1", True)]
    }
    assert all(len(m) == 50 and set(m) == set(gold) for m in maps.values())
    digest = hashlib.sha256((ROOT / "data/folio50.jsonl").read_bytes()).hexdigest()
    for r in rows:
        pred, status = label(r)
        assert r["request"] == request(gold[r["id"]], r["think"])
        assert r["predicted_label"] == pred and r["scoring_status"] == status
        assert r["gold_label"] == gold[r["id"]]["label"]
        assert r["correct"] == (pred == r["gold_label"])
        assert r["dataset_sha256"] == digest and r["model_digest"] == EXPECTED_DIGEST
        assert r["response"]["done"] and r["response"]["eval_count"] <= 32768
        assert r["response"]["prompt_eval_count"] + 32768 <= 40960
        assert r["think"] or not r["response"]["message"].get("thinking")
    for ident in gold:
        a = dict(maps["C0"][ident]["request"])
        b = dict(maps["C1"][ident]["request"])
        assert a.pop("think") is False and b.pop("think") is True
        assert a == b, ident
    start = json.loads((T / "environment.json").read_text())
    end = json.loads((T / "end_environment.json").read_text())
    assert start["ollama"] == end["ollama"]
    assert (
        start["model"]["digest"]
        == next(m for m in end["tags"]["models"] if m["name"] == "qwen3:8b")["digest"]
    )
    loaded = json.loads((T / "loaded_models.json").read_text())
    assert (
        next(m for m in loaded["models"] if m["name"] == "qwen3:8b")["context_length"]
        == 40960
    )
    assert (
        next(m for m in end["ps"]["models"] if m["name"] == "qwen3:8b")[
            "context_length"
        ]
        == 40960
    )
    runstats = {}
    for key, m in maps.items():
        rr = list(m.values())
        s = stats(rr)
        s.update(
            {
                "median_output_tokens": statistics.median(
                    r["response"]["eval_count"] for r in rr
                ),
                "total_output_tokens": sum(r["response"]["eval_count"] for r in rr),
                "total_seconds": sum(r["duration_seconds"] for r in rr),
                "mean_generation_seconds": statistics.mean(
                    r["response"]["eval_duration"] / 1e9 for r in rr
                ),
                "max_output_tokens": max(r["response"]["eval_count"] for r in rr),
                "max_input_tokens": max(r["response"]["prompt_eval_count"] for r in rr),
                "first_in_pair": sum(r["completed"] % 2 == 0 for r in rr),
                "groups": {
                    name: {"n": len(g), "correct": sum(x["correct"] for x in g)}
                    for name, g in [
                        ("short", [x for x in rr if x["premise_count"] < 5]),
                        ("long", [x for x in rr if x["premise_count"] >= 5]),
                    ]
                },
            }
        )
        runstats[key] = s
    a, b = maps["C0"], maps["C1"]
    paired = {
        "both_correct": [i for i in gold if a[i]["correct"] and b[i]["correct"]],
        "thinking_only_correct": [
            i for i in gold if not a[i]["correct"] and b[i]["correct"]
        ],
        "nonthinking_only_correct": [
            i for i in gold if a[i]["correct"] and not b[i]["correct"]
        ],
        "both_wrong": [i for i in gold if not a[i]["correct"] and not b[i]["correct"]],
        "different_labels": [
            i for i in gold if a[i]["predicted_label"] != b[i]["predicted_label"]
        ],
    }
    older = {r["id"]: r for r in load(args.q1_reference)}
    selected = [
        "folio50-" + n for n in ["005", "018", "023", "031", "032", "033", "046", "048"]
    ]
    local = ZoneInfo("Europe/Vilnius")
    timepoints = [
        datetime.fromisoformat(r["timestamp_utc"]).astimezone(local) for r in rows
    ]
    summary = {
        "protocol": json.loads((T / "protocol.json").read_text()),
        "validation": {
            "matched_pairs": 50,
            "request_differences": ["think"],
            "model_and_runtime_unchanged": True,
            "recorded_requests": 100,
        },
        "dates": {
            "started_utc": start["timestamp_utc"],
            "finished_utc": end["timestamp_utc"],
            "local_first_response": min(timepoints).isoformat(),
            "local_last_response": max(timepoints).isoformat(),
        },
        "runs": runstats,
        "paired": paired,
        "accuracy_difference_pp": 100
        * (runstats["C1"]["accuracy"] - runstats["C0"]["accuracy"]),
        "median_time_ratio": runstats["C1"]["median_seconds"]
        / runstats["C0"]["median_seconds"],
        "mean_tokens_ratio": runstats["C1"]["mean_output_tokens"]
        / runstats["C0"]["mean_output_tokens"],
        "heading_format_sensitivity": heading_sensitivity(maps),
        "cases": [
            {
                "id": i,
                "gold": gold[i]["label"],
                "Q1": label(older[i])[0],
                "C0": a[i]["predicted_label"],
                "C1": b[i]["predicted_label"],
                "C0_status": a[i]["scoring_status"],
                "C1_status": b[i]["scoring_status"],
                "C0_tokens": a[i]["response"]["eval_count"],
                "C1_tokens": b[i]["response"]["eval_count"],
                "C0_seconds": a[i]["duration_seconds"],
                "C1_seconds": b[i]["duration_seconds"],
            }
            for i in selected
        ],
    }
    (T / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    with (T / "comparison.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "gold",
                "C0_label",
                "C1_label",
                "C0_status",
                "C1_status",
                "C0_correct",
                "C1_correct",
                "C0_tokens",
                "C1_tokens",
                "C0_seconds",
                "C1_seconds",
            ]
        )
        for i in gold:
            w.writerow(
                [
                    i,
                    gold[i]["label"],
                    a[i]["predicted_label"],
                    b[i]["predicted_label"],
                    a[i]["scoring_status"],
                    b[i]["scoring_status"],
                    a[i]["correct"],
                    b[i]["correct"],
                    a[i]["response"]["eval_count"],
                    b[i]["response"]["eval_count"],
                    a[i]["duration_seconds"],
                    b[i]["duration_seconds"],
                ]
            )
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k != "protocol"},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
