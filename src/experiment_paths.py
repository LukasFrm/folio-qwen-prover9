"""Shared paths and safeguards for the second study's recorded protocols."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "folio50.jsonl"
RECORDED = ROOT / "results" / "second_study"
DATASET_SHA256 = "c7f047155b6e9576375f6e6322825a7b338c3fe59fc3c0fb83b1b8f55fbe4004"
OLLAMA_VERSION = "0.40.19"
MODEL_DIGESTS = {
    "gemma:7b-instruct": "a72c7f4d0a15522df81486d13ce432c79e191bda2558d024fbad4362c4f7cbf8",
    "qwen3:8b": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
}


def case_id(value):
    """Allow 33, 033 and the exact FOLIO identifier."""
    digits = value.lower().removeprefix("folio50-")
    if not (
        digits.isascii()
        and digits.isdigit()
        and len(digits) <= 3
        and 1 <= int(digits) <= 50
    ):
        raise argparse.ArgumentTypeError("Use a FOLIO case from 001 to 050, e.g. 033.")
    return f"folio50-{int(digits):03d}"


def load_dataset(case=None):
    if hashlib.sha256(DATA.read_bytes()).hexdigest() != DATASET_SHA256:
        raise ValueError("The FOLIO-50 dataset differs from the recorded study.")
    rows = [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]
    if len(rows) != 50 or len({row["id"] for row in rows}) != 50:
        raise ValueError("Expected exactly 50 unique FOLIO examples.")
    if case is not None:
        rows = [row for row in rows if row["id"] == case]
        if not rows:
            raise ValueError(f"Unknown FOLIO case: {case}")
    return rows


def results_argument(parser, *, runner=False):
    if runner:
        parser.add_argument(
            "--case",
            type=case_id,
            metavar="ID",
            help="Run one case (e.g. 033) separately under RESULTS_DIR/cases/.",
        )
        parser.add_argument(
            "--ollama-version",
            default=OLLAMA_VERSION,
            help="Exact server version for this run (recorded study: %(default)s).",
        )
        parser.add_argument(
            "--show-reasoning",
            action="store_true",
            help="Show model output, including thinking when available.",
        )
        parser.add_argument(
            "--check-only",
            action="store_true",
            help="Check the dataset, output path, server and models without inference.",
        )
    parser.add_argument(
        "--results-dir",
        type=Path,
        required=runner,
        default=None if runner else RECORDED,
        help=(
            "Separate result root for a new/resumed run; e.g. artifacts/repeat."
            if runner
            else "Result root to analyze (default: results/second_study)."
        ),
    )


def prepare_run(args, api, models):
    """Keep all three series in a result directory on the same Ollama version."""
    path = args.results_dir.resolve()
    # Neither the first study nor the second study's evidence is a run target.
    recorded_root = (ROOT / "results").resolve()
    if path == recorded_root or path.is_relative_to(recorded_root):
        raise ValueError(
            "Use a separate --results-dir, such as artifacts/repeat; "
            "the versioned results directory is reserved for evidence."
        )
    load_dataset(args.case)
    if path.exists() and not path.is_dir():
        raise ValueError(f"--results-dir must be a directory: {path}")
    if args.case:
        case_path = (path / "cases" / args.case).resolve()
        if not case_path.is_relative_to(path) or case_path == path:
            raise ValueError("The case directory must stay inside --results-dir.")
        path = case_path
        print(f"Case {args.case} | results: {path}", flush=True)
    for folder in (path, path / "thinking", path / "controlled_32768"):
        manifest = folder / "environment.json"
        if manifest.exists():
            saved = json.loads(manifest.read_text())["ollama"]["version"]
            if saved != args.ollama_version:
                raise ValueError(
                    f"{manifest} records Ollama {saved}. Use a new --results-dir "
                    f"for Ollama {args.ollama_version}."
                )
    try:
        version, tags = check_runtime(api, models, args.ollama_version)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    if args.ollama_version != OLLAMA_VERSION:
        print(f"Using Ollama {args.ollama_version}. Recorded study: {OLLAMA_VERSION}.")
    if args.check_only:
        print(f"OK: Ollama {args.ollama_version}, verified hashes: {', '.join(models)}")
        raise SystemExit(0)
    path.mkdir(parents=True, exist_ok=True)
    return path, version, tags


def check_runtime(api, models, expected_version=OLLAMA_VERSION):
    version = api("version")
    actual_version = version.get("version")
    if not actual_version:
        raise ValueError("Ollama did not report a server version.")
    if actual_version != expected_version:
        raise ValueError(
            f"Expected Ollama {expected_version}, server reports {actual_version}. "
            f"For a separate run, use --ollama-version {actual_version} "
            "with an unused --results-dir."
        )
    tags = api("tags")
    actual = {model["name"]: model["digest"] for model in tags["models"]}
    for model in models:
        if actual.get(model) != MODEL_DIGESTS[model]:
            raise ValueError(
                f"Model {model} must have manifest hash {MODEL_DIGESTS[model]}; "
                f"found {actual.get(model)!r}. Model tags can change."
            )
    return version, tags


def save_environment(path, environment):
    """Preserve the initial environment when resuming an interrupted series."""
    if path.exists():
        old = json.loads(path.read_text())
        if old["ollama"] != environment["ollama"]:
            raise ValueError("Ollama changed since this series started.")
        with path.with_name("resume_environment.jsonl").open("a") as stream:
            stream.write(json.dumps(environment) + "\n")
    else:
        path.write_text(json.dumps(environment, indent=2))
