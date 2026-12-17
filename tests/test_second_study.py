"""Offline checks against the study's frozen requests and observed responses."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import analyze_reasoning
from experiment_paths import MODEL_DIGESTS, RECORDED, check_runtime, load_dataset
import run_comparison
import run_controlled
import run_reasoning


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class SecondStudyTests(unittest.TestCase):
    def test_explicit_ollama_version_keeps_version_and_model_checks(self):
        model = "qwen3:8b"
        server = {
            "version": {"version": "0.40.22"},
            "tags": {"models": [{"name": model, "digest": MODEL_DIGESTS[model]}]},
        }
        api = server.__getitem__
        with self.assertRaisesRegex(ValueError, "--ollama-version 0.40.22"):
            check_runtime(api, [model])
        version, _ = check_runtime(api, [model], "0.40.22")
        self.assertEqual(version, server["version"])
        with self.assertRaisesRegex(ValueError, "Expected Ollama"):
            check_runtime(api, [model], "0.40.21")
        server["tags"]["models"][0]["digest"] = "different"
        with self.assertRaisesRegex(ValueError, "manifest hash"):
            check_runtime(api, [model], "0.40.22")

    def test_all_runners_check_only_without_writing_or_generating(self):
        tags = [{"name": name, "digest": sha} for name, sha in MODEL_DIGESTS.items()]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "new"
            for runner in (run_comparison, run_reasoning, run_controlled):
                for version in ("0.40.19", "0.40.22"):
                    argv = ["run", "--results-dir", str(target), "--check-only"]
                    if version != "0.40.19":
                        argv.extend(["--ollama-version", version])
                    replies = {
                        "version": {"version": version},
                        "tags": {"models": tags},
                    }
                    with (
                        self.subTest(runner=runner.__name__, version=version),
                        patch.object(sys, "argv", argv),
                        patch.object(runner, "api", side_effect=replies.__getitem__),
                        patch("builtins.print"),
                    ):
                        with self.assertRaises(SystemExit) as stopped:
                            runner.main()
                        self.assertEqual(stopped.exception.code, 0)
                        self.assertFalse(target.exists())

    def test_different_ollama_versions_cannot_share_a_result_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "thinking"
            folder.mkdir()
            (folder / "environment.json").write_text('{"ollama":{"version":"0.40.19"}}')
            argv = ["run", "--results-dir", directory, "--ollama-version", "0.40.22"]
            with (
                patch.object(sys, "argv", argv),
                patch.object(run_controlled, "api") as api,
            ):
                with self.assertRaisesRegex(ValueError, "new --results-dir"):
                    run_controlled.main()
                api.assert_not_called()
            self.assertFalse((Path(directory) / "controlled_32768").exists())

    def test_all_300_requests_match_the_recorded_protocols(self):
        data = {row["id"]: row for row in load_dataset()}
        checked = 0
        for filename, model in [
            ("gemma7b_folio50.jsonl", "gemma:7b-instruct"),
            ("qwen3_8b_fresh.jsonl", "qwen3:8b"),
        ]:
            records = rows(RECORDED / filename)
            self.assertEqual(len(records), 50)
            for record in records:
                self.assertEqual(
                    record["request"],
                    run_comparison.make_body(model, data[record["id"]]),
                )
                predicted = json.loads(record["response"]["message"]["content"])[
                    "label"
                ]
                self.assertEqual(predicted, record["predicted_label"])
                self.assertEqual(
                    record["correct"], predicted == data[record["id"]]["label"]
                )
                checked += 1
        for mode, model, think in run_reasoning.CONFIGS:
            records = rows(RECORDED / "thinking" / f"{mode}.jsonl")
            self.assertEqual(len(records), 50)
            for record in records:
                self.assertEqual(
                    record["request"],
                    run_reasoning.make_body(model, think, data[record["id"]]),
                )
                self.assertEqual(
                    run_reasoning.parse_response(record["response"]),
                    (record["predicted_label"], record["format_status"]),
                )
                checked += 1
        records = rows(RECORDED / "controlled_32768" / "responses.jsonl")
        self.assertEqual(len(records), 100)
        for record in records:
            self.assertEqual(
                record["request"],
                run_controlled.request(data[record["id"]], record["think"]),
            )
            self.assertEqual(
                analyze_reasoning.label(record),
                (record["predicted_label"], record["scoring_status"]),
            )
            checked += 1
        self.assertEqual(checked, 300)

    def test_all_recorded_summaries_and_tables_reproduce_exactly(self):
        outputs = [
            "comparison_summary.json",
            "comparison.csv",
            "thinking/comparison_summary.json",
            "thinking/comparison.csv",
            "thinking/gemma_prompted_scored.jsonl",
            "thinking/qwen_thinking_scored.jsonl",
            "controlled_32768/summary.json",
            "controlled_32768/comparison.csv",
        ]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "results"
            shutil.copytree(RECORDED, target)
            for script in [
                "analyze_comparison.py",
                "analyze_reasoning.py",
                "analyze_controlled.py",
            ]:
                process = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "src" / script),
                        "--results-dir",
                        str(target),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(process.returncode, 0, process.stderr)
            for filename in outputs:
                with self.subTest(filename=filename):
                    self.assertEqual(
                        (RECORDED / filename).read_bytes(),
                        (target / filename).read_bytes(),
                    )

    def test_runners_reject_versioned_results_before_contacting_ollama(self):
        for script in ["run_comparison.py", "run_reasoning.py", "run_controlled.py"]:
            with self.subTest(script=script):
                process = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "src" / script),
                        "--results-dir",
                        str(RECORDED),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("reserved for evidence", process.stderr)

    def test_controlled_analysis_rejects_a_changed_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "results"
            shutil.copytree(RECORDED / "controlled_32768", target / "controlled_32768")
            path = target / "controlled_32768" / "responses.jsonl"
            records = rows(path)
            records[1]["request"]["options"]["seed"] = 43
            path.write_text("".join(json.dumps(record) + "\n" for record in records))
            process = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "src" / "analyze_controlled.py"),
                    "--results-dir",
                    str(target),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(process.returncode, 0)
            self.assertIn("AssertionError", process.stderr)


if __name__ == "__main__":
    unittest.main()
