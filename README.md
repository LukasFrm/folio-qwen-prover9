# Qwen3-8B + FOLIO + Prover9 experiment

This repository contains the reproducible experiment used for the VU MIF
*Intelektualios sistemos* report. It evaluates the local `qwen3:8b` model on a
deterministic two-class, 50-example subset of the curated FOLIO validation set
and verifies every argument with Prover9 and Mace4. The experiment contains 25
`True` and 25 `False` examples; `Uncertain` is not an allowed gold or predicted
label.

## What is versioned

- `src/` — dataset builder, Qwen runner, theorem-prover runner, and evaluation.
- `data/FOLIO_instances.jsonl` — pinned curated source data.
- `data/folio50.jsonl` — deterministic known-answer subset (seed 42).
- `prompts/qwen.txt` — exact model prompt.
- `prover9_inputs/` — exact first-order-logic problems sent to Prover9/Mace4.
- `prover9_outputs/` — raw proof and countermodel certificates used for the
  report appendix.
- `results/` — machine-readable model, prover, and evaluation results.

Generated submission PDFs/DOCX files and document-rendering artefacts are not
versioned. They can change with the office/LaTeX renderer and are not primary
experimental evidence.

## Prerequisites

- Python 3.11 or newer;
- [Ollama](https://ollama.com/) with the `qwen3:8b` model;
- Prover9 and Mace4 available on `PATH`.

On macOS, Prover9 can be installed with Homebrew:

```bash
brew install prover9
ollama pull qwen3:8b
```

Verify the external tools:

```bash
ollama list
prover9 -help | head
mace4 -help | head
```

## Python environment

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

## Reproduce the experiment

Run the four stages in order. `--restart` replaces the current primary result
files so the experiment can be reproduced from a clean state.

```bash
.venv/bin/python src/build_folio50.py
.venv/bin/python src/qwen_runner.py --restart
.venv/bin/python src/prover9_runner.py --restart
.venv/bin/python src/evaluate.py
```

The same two-class prompt is used for all 50 examples. `True` means that the
conclusion follows; `False` means that the negation of the conclusion follows.
It does not mean merely that the conclusion cannot be proved.

The subset contains one documented ambiguity exception, `concl_452_30`, needed
for the required `False -> True` qualitative error. The source flags only the
English `either ... or` wording; its curation note says that the FOL translation
is accurate, and its original, corrected, and Z3 labels all agree on `False`.
Prover9 proves the negation of its conclusion. All other selected entries are
unambiguous.

The runners save progress after every example and resume completed work. A quick
smoke test can be performed before the full run:

```bash
.venv/bin/python src/qwen_runner.py --limit 1
.venv/bin/python src/prover9_runner.py --limit 1
```

The deterministic dataset builder must report:

```text
Created 50 examples
Classes: TRUE=25, FALSE=25
Premises: min=2, max=8, mean=5.00, median=5, >=5=34
Ambiguous selected: 1
SHA-256: c7f047155b6e9576375f6e6322825a7b338c3fe59fc3c0fb83b1b8f55fbe4004
```

The recorded run used Ollama server 0.34.0, CLI client 0.40.0, Python package
0.6.3, and model manifest digest `b3d9ba7c899c` (Q4_K_M model blob SHA-256
`a3de86cd1c132c822487ededd47a324c50491393e6565cd14bafa40d0b8e686f`). With
seed 42 and temperature 0 it produced 48/50 correct answers (96%): `True` 24/25
and `False` 24/25. Exact outputs can still vary if the Ollama runtime, model
digest, quantization, or hardware backend changes.

## Second study: G0/Q0, G1/Q1 and controlled C0/C1

The second study reuses `data/folio50.jsonl` and the existing Prover9/Mace4
reference labels. Its scripts are in `src/`; its original requests, full model
responses, timings, model metadata and derived tables are in
`results/second_study/`. No external experiment archive is required.


| Series | Model and response | Context / maximum output tokens | Recorded correct |
| --- | --- | --- | --- |
| G0 | Gemma, JSON label | 4096 / 32 | 42/50 |
| Q0 | Qwen3, JSON label, `think=false` | 4096 / 32 | 48/50 |
| G1 | Gemma, prompted stepwise explanation and FINAL label | 8192 / 4096 | 38/50 |
| Q1 | Qwen3, explanation and FINAL label, `think=true` | 8192 / 4096 | 47/50 |
| C0 | Qwen3, explanation and FINAL label, `think=false` | 40960 / 32768 | 45/50 |
| C1 | Same as C0, with `think=true` | 40960 / 32768 | 49/50 |

Gemma has no native thinking switch: G1 changes the instruction. G0/Q0 versus
G1/Q1 changes several settings; only the C0/C1 pair isolates the `think` field.

### Recalculate the recorded results

These commands use only the Python standard library and the versioned files.
They do not call Ollama, download models or rerun Prover9:

```bash
python3 src/analyze_comparison.py
python3 src/analyze_reasoning.py
python3 src/analyze_controlled.py
```

They regenerate the summaries and CSV tables in `results/second_study/`,
`results/second_study/thinking/` and `results/second_study/controlled_32768/`.
The last summary reports C0/C1 median request times of **13.068505854491377 s**
and **27.22058133300743 s**, calculated from 50 `duration_seconds` values per
mode in `controlled_32768/responses.jsonl`. Times cover the whole request,
including the streamed response, after warm-up; they are not generation-only
`eval_duration` values.

The G1/Q1 analysis applies the recorded FINAL-label normalization. The C0/C1
primary score rejects a Markdown heading before FINAL; the separate heading
normalization check produces 46/50 and 49/50. Neither rule inspects thinking
text to determine the final label.

### Run new model requests

The recorded study used **Ollama 0.40.19** (the default), `gemma:7b-instruct`
and `qwen3:8b`. Runners use the local server at `http://127.0.0.1:11434`.
The exact manifest hashes are pinned in
`src/experiment_paths.py` and recorded in the environment JSON files. The
runners check both the runtime version and the hashes before scored requests.
Weights are not included in Git; pulling a current model tag alone does not
establish that it is the recorded artifact. Start `ollama serve` in another
terminal if the server is not already running.

From the repository root, choose an unused output directory:

```bash
python3 src/run_comparison.py --results-dir artifacts/repeat
python3 src/run_reasoning.py --results-dir artifacts/repeat
python3 src/run_controlled.py --results-dir artifacts/repeat
python3 src/analyze_comparison.py --results-dir artifacts/repeat
python3 src/analyze_reasoning.py --results-dir artifacts/repeat
python3 src/analyze_controlled.py --results-dir artifacts/repeat --q1-reference artifacts/repeat/thinking/qwen3_8b_thinking.jsonl
```

For a separate run on another server version, append its exact version to
all three `run_*.py` commands. For example, on **0.40.22** use a fresh directory
and check the server and model hashes without generating answers:

```bash
python3 src/run_reasoning.py --results-dir artifacts/1 --ollama-version 0.40.22 --check-only
```

Omit `--check-only` to run the experiment. Keep the same version and directory
for all three series. The scripts record the actual server version in each
`environment.json` and reject mixing versions. Pass the new directory to the
analysis commands above, including the path in `--q1-reference`.

The runners require an output directory outside the versioned `results/`
tree and resume already recorded requests when the same directory is reused.
Choose another directory for an independent repetition. Each runner performs
100 scored requests; running all three produces 300. They use seed 42 and
preserve the recorded prompts, generation options, scoring and request order.
Repeated runs can produce different answers and timings, especially on a
different machine or under a different load.

The analyses retain the versioned first-study reference and formal-verification
results. `--q1-reference` affects only the Q1 column of the selected C0/C1 case
comparison; without it, the recorded Q1 responses are used. It never affects
C0/C1 scores or timing statistics.

### View model output in the terminal

These examples enable `--show-reasoning` on Ollama 0.40.22.

```bash
python3 src/run_reasoning.py --results-dir artifacts/demo --ollama-version 0.40.22 --show-reasoning
python3 src/run_controlled.py --results-dir artifacts/demo --ollama-version 0.40.22 --show-reasoning
```

Q1 and C1 show Ollama’s `[thinking]` separately from the answer in `[content]`.
G1 and C0 show the prompted explanation and final label. G0 and Q0 request
only a JSON label. The controlled runner displays fragments as they arrive.
The other runners print each completed response. Logging preserves the
requests, saved responses and scoring rules. For timing comparisons, leave
logging off because writing streamed text to the terminal can affect latency.

To watch an existing run, use a second terminal without starting another
runner. This reads the latest completed response and each subsequent one.
Press Ctrl+C to stop watching, or omit `--follow` to read the whole file.

```bash
python3 src/reasoning_log.py artifacts/1/controlled_32768/responses.jsonl --follow
```

### Select a single FOLIO case

Replay the saved task, responses and scores without running Ollama. Case
`033` has gold label `True`. The recorded Qwen3 answer was correct in C0
and incorrect in C1 and Q1.

```bash
python3 src/reasoning_log.py --case 033
python3 src/reasoning_log.py --case 033 --series Q1
```

With no file argument, the default is the recorded C0/C1 pair. Use
`--series` to select G0, G1, Q0, Q1, C0 or C1. A supplied JSONL path takes
precedence. With `--follow --case 033`, the reader checks existing rows
first and waits for any missing response.

To generate fresh responses, use `--case` on any second-study runner.
These examples run the controlled pair and then Q1 alone.

```bash
python3 src/run_controlled.py --case 033 --results-dir artifacts/demo --ollama-version 0.40.22 --show-reasoning
python3 src/run_reasoning.py --case 033 --mode qwen3_8b_thinking --results-dir artifacts/demo --ollama-version 0.40.22 --show-reasoning
```

The IDs `33`, `033` and `folio50-033` are equivalent. These examples save
under `artifacts/demo/cases/folio50-033/`, separate from full-study data.
Reusing the directory resumes the selected case. Choose a new directory
for another run. The analysis scripts still require the complete dataset.

Run the offline reproduction checks with:

```bash
python3 -m unittest discover -s tests -v
```

## Main outputs

- `results/qwen3_8b_folio50.jsonl` — Qwen answers and timings;
- `results/prover9_folio50.jsonl` — formal verification summary;
- `results/final_results.csv` — joined report-ready table;
- `results/evaluation_summary.json` — aggregate metrics;
- `results/report_cases_lt.md` — Lithuanian case-analysis material;
- `prover9_outputs/` — complete raw proofs and countermodels.

`prover9_outputs/` is deliberately retained. Although it can be regenerated, it
is compact and serves as the auditable evidence behind the automatic-proof
appendix. Temporary report builds belong in `reports/`, `artifacts/`, `outputs/`,
or `rendered*/`, which are ignored by the user's global Git excludes file.
