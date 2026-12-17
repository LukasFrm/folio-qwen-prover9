# Gemma 7B Instruct and Qwen3-8B on FOLIO

This VU MIF *Intelektualios sistemos* project compares `gemma:7b-instruct` and
`qwen3:8b` on [50 first-order logic problems](data/folio50.jsonl). Prover9 and
Mace4 verified all 50 reference labels. In 25 cases the conclusion follows
(`True`), and in 25 its negation follows (`False`).

## Recorded results

The [first study](#first-study) evaluated Qwen3 alone. The second study ran
both models on the same problems. Each series ID links to the recorded requests,
responses and timings.

| Series | Model | Response | Context / output limit (tokens) | Correct |
| --- | --- | --- | ---: | ---: |
| [G0](results/second_study/gemma7b_folio50.jsonl) | Gemma | JSON label | 4,096 / 32 | 42/50 |
| [Q0](results/second_study/qwen3_8b_fresh.jsonl) | Qwen3 | JSON label, thinking off | 4,096 / 32 | 48/50 |
| [G1](results/second_study/thinking/gemma7b_prompted.jsonl) | Gemma | Prompted explanation and label | 8,192 / 4,096 | 38/50 |
| [Q1](results/second_study/thinking/qwen3_8b_thinking.jsonl) | Qwen3 | Explanation and label, thinking on | 8,192 / 4,096 | 47/50 |
| [C0](results/second_study/controlled_32768/responses.jsonl) | Qwen3 | Explanation and label, thinking off | 40,960 / 32,768 | 45/50 |
| [C1](results/second_study/controlled_32768/responses.jsonl) | Qwen3 | Explanation and label, thinking on | 40,960 / 32,768 | 49/50 |

Gemma has no native thinking switch. G1 asks for reasoning in the prompt.
The [controlled comparison](results/second_study/controlled_32768/protocol.json)
changed only Qwen3’s `think` setting. Median request time rose from 13.07 s to
27.22 s. Two truncated Q1 answers and one incorrectly formatted C0 answer
count as errors.

## Check the saved results offline

From the repository root, use Python 3.11+ to rebuild the summaries, replay
one saved response per model and run the tests. No model downloads are needed.

```bash
python3 src/analyze_comparison.py
python3 src/analyze_reasoning.py
python3 src/analyze_controlled.py
python3 src/reasoning_log.py --case 033 --series C1
python3 src/reasoning_log.py --case 034 --series G1
python3 -m unittest discover -s tests -v
```

## Install for new runs

On macOS, use Homebrew to install [Ollama](https://ollama.com/) and Prover9
(includes Mace4).

```bash
brew install ollama prover9
```

Start `ollama serve` in a separate terminal if needed. Download both models.

```bash
ollama pull gemma:7b-instruct
ollama pull qwen3:8b
ollama list
```

## Run the comparison

The second study used Ollama **0.40.19**. Set `version` to your server version
(**0.40.22** below). `--check-only` verifies both [model hashes](src/experiment_paths.py)
without generating answers. Choose a new directory outside `results/` for an
independent run, or reuse it to resume.

```bash
version=0.40.22
out=artifacts/repeat
python3 src/run_reasoning.py --results-dir "$out" --ollama-version "$version" --check-only
python3 src/run_comparison.py --results-dir "$out" --ollama-version "$version"
python3 src/run_reasoning.py --results-dir "$out" --ollama-version "$version"
python3 src/run_controlled.py --results-dir "$out" --ollama-version "$version"
python3 src/analyze_comparison.py --results-dir "$out"
python3 src/analyze_reasoning.py --results-dir "$out"
python3 src/analyze_controlled.py --results-dir "$out" --q1-reference "$out/thinking/qwen3_8b_thinking.jsonl"
```

Append `--case 033 --show-reasoning` to a run command to inspect one case.
It saves under `$out/cases/folio50-033/`. Only Q1 and C1 have a separate
`[thinking]` field. The analyses require all 50 cases.

## Experiment outputs

New runs mirror [results/second_study/](results/second_study/) under `$out`.
To follow completed requests in a second terminal, run
`python3 src/reasoning_log.py artifacts/repeat/controlled_32768/responses.jsonl --follow`.

| Series | Per-case results | Summary |
| --- | --- | --- |
| G0 and Q0 | [comparison.csv](results/second_study/comparison.csv) | [comparison_summary.json](results/second_study/comparison_summary.json) |
| G1 and Q1 | [thinking/comparison.csv](results/second_study/thinking/comparison.csv) | [thinking/comparison_summary.json](results/second_study/thinking/comparison_summary.json) |
| C0 and C1 | [controlled_32768/comparison.csv](results/second_study/controlled_32768/comparison.csv) | [controlled_32768/summary.json](results/second_study/controlled_32768/summary.json) |

## First study

Qwen3-8B scored **48/50** on Ollama 0.34.0. The [dataset builder](src/build_folio50.py)
uses seed 42 to select 50 cases from the [curated data](data/FOLIO_instances.jsonl),
including case 005 with ambiguous English wording. Use a separate checkout
because `--restart` replaces the recorded first-study outputs.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python src/build_folio50.py
.venv/bin/python src/qwen_runner.py --restart
.venv/bin/python src/prover9_runner.py --restart
.venv/bin/python src/evaluate.py
```

- [Qwen3 responses](results/qwen3_8b_folio50.jsonl), [scores](results/final_results.csv), [summary](results/evaluation_summary.json) and [case analyses](results/report_cases_lt.md)
- [Prover9 and Mace4 inputs](prover9_inputs/), [proofs and countermodels](prover9_outputs/) and [verification results](results/prover9_folio50.jsonl)
