"""Shared paths and safeguards for the second study's recorded protocols."""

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


def load_dataset():
    if hashlib.sha256(DATA.read_bytes()).hexdigest() != DATASET_SHA256:
        raise ValueError("The FOLIO-50 dataset differs from the recorded study.")
    rows = [json.loads(line) for line in DATA.read_text().splitlines() if line.strip()]
    if len(rows) != 50 or len({row["id"] for row in rows}) != 50:
        raise ValueError("Expected exactly 50 unique FOLIO examples.")
    return rows


def results_argument(parser, *, runner=False):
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


def run_directory(path):
    path = path.resolve()
    # Neither the first study nor the second study's evidence is a run target.
    recorded_root = (ROOT / "results").resolve()
    if path == recorded_root or path.is_relative_to(recorded_root):
        raise ValueError(
            "Use a separate --results-dir, such as artifacts/repeat; "
            "the versioned results directory is reserved for evidence."
        )
    load_dataset()
    path.mkdir(parents=True, exist_ok=True)
    return path


def check_runtime(api, models):
    version, tags = api("version"), api("tags")
    if version.get("version") != OLLAMA_VERSION:
        raise ValueError(
            f"This protocol requires Ollama {OLLAMA_VERSION}; got {version}."
        )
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
