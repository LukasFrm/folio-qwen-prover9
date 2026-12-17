"""The terminal display must preserve the recorded response and scoring inputs."""

from contextlib import nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from experiment_paths import RECORDED
import reasoning_log
import run_controlled
import run_reasoning


class ReasoningLogTests(unittest.TestCase):
    def test_all_series_display_only_the_fields_returned_by_ollama(self):
        for path, series in [
            ("gemma7b_folio50.jsonl", "G0"),
            ("qwen3_8b_fresh.jsonl", "Q0"),
            ("thinking/gemma7b_prompted.jsonl", "G1"),
            ("thinking/qwen3_8b_thinking.jsonl", "Q1"),
            ("controlled_32768/responses.jsonl", None),
        ]:
            for line in (RECORDED / path).read_text().splitlines():
                row = json.loads(line)
                message = row["response"]["message"]
                code = series or ("C1" if row["think"] else "C0")
                with redirect_stdout(io.StringIO()) as out:
                    reasoning_log.show_response(row)
                text = out.getvalue()
                heading = f"[{code} | {row['request']['model']} | {row['id']}]"
                self.assertIn(heading, text)
                for field in ("thinking", "content"):
                    self.assertEqual(f"[{field}]" in text, bool(message.get(field)))
                if not message.get("content"):
                    self.assertIn("[no answer content]", text)

    def test_stream_is_visible_before_done_and_does_not_change_scoring(self):
        body = {"model": "qwen3:8b", "think": True}
        status = {"id": "test"}
        out = io.StringIO()

        def parts():
            yield b'{"message":{"thinking":"draft "}}\n'
            self.assertIn("[thinking]\ndraft ", out.getvalue())
            yield b'{"message":{"thinking":"FINAL: False","content":"FINAL: "}}\n'
            yield b'{"message":{"content":"True"},"done":true}\n'

        with (
            patch("urllib.request.urlopen", return_value=nullcontext(parts())),
            redirect_stdout(out),
        ):
            response, _ = run_controlled.chat(body, status, show_reasoning=True)
        self.assertIn(
            "[thinking]\ndraft FINAL: False\n[content]\nFINAL: True", out.getvalue()
        )
        self.assertEqual(response["message"]["thinking"], "draft FINAL: False")
        self.assertEqual(
            run_controlled.label({"response": response}), ("True", "valid")
        )

    def test_pilot_log_is_opt_in_and_does_not_change_the_saved_record(self):
        message = {"role": "assistant", "content": "Explanation.\nFINAL: True"}
        response = {"message": message, "done": True}
        for enabled in (False, True):
            with (
                tempfile.TemporaryDirectory() as folder,
                patch.object(run_reasoning, "OUT", Path(folder)),
                patch.object(run_reasoning, "api", return_value=response),
                redirect_stdout(io.StringIO()) as out,
            ):
                run_reasoning.run(
                    *run_reasoning.CONFIGS[0], pilot=True, show_reasoning=enabled
                )
                path = Path(folder) / "gemma7b_prompted_pilot.jsonl"
                record = json.loads(path.read_text())
                self.assertEqual(record["response"], response)
                self.assertFalse(record["request"]["stream"])
                self.assertEqual(message["content"] in out.getvalue(), enabled)
                self.assertNotIn("[thinking]", out.getvalue())

    def test_selected_case_shows_one_prompt_and_the_recorded_qwen_error(self):
        for case, series in [("33", None), ("033", "C1"), ("folio50-033", "Q1")]:
            argv = ["log", "--case", case]
            if series:
                argv.extend(["--series", series])
            with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()) as out:
                reasoning_log.main()
            text = out.getvalue()
            self.assertEqual(text.count("[folio50-033 | prompt]"), 1)
            self.assertIn("Space sucks.", text)
            self.assertEqual(text.count("[result]"), 1 if series else 2)
            self.assertIn(f"[{series or 'C1'} | qwen3:8b | folio50-033]", text)
            self.assertIn("predicted=False gold=True correct=False", text)
            if series is None:
                self.assertIn("[C0 | qwen3:8b | folio50-033]", text)
                self.assertIn("predicted=True gold=True correct=True", text)

    def test_controlled_case_keeps_order_and_isolated_resume(self):
        model = run_controlled.MODEL
        info = {
            "name": model,
            "digest": run_controlled.EXPECTED_DIGEST,
            "context_length": run_controlled.OPTIONS["num_ctx"],
        }

        def api(path, body=None):
            return {
                "version": {"version": "0.40.22"},
                "tags": {"models": [info]},
                "show": {"capabilities": ["thinking"]},
                "ps": {"models": [info]},
                "chat": {},
            }[path]

        source = RECORDED / "controlled_32768" / "responses.jsonl"
        rows = [json.loads(line) for line in source.read_text().splitlines()]
        for case in ("032", "033"):
            selected = [r for r in rows if r["id"] == "folio50-" + case]
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                argv = [
                    "run", "--case", case, "--results-dir", folder,
                    "--ollama-version", "0.40.22",
                ]
                with (
                    patch.object(sys, "argv", argv),
                    patch.object(run_controlled, "OUT", root),
                    patch.object(run_controlled, "api", side_effect=api),
                    patch.object(run_controlled, "chat") as chat,
                    redirect_stdout(io.StringIO()),
                ):
                    chat.side_effect = [(r["response"], 1.0) for r in selected]
                    run_controlled.main()
                    run_controlled.main()
                self.assertEqual(chat.call_count, 2)
                self.assertEqual(
                    [call.args[0] for call in chat.call_args_list],
                    [r["request"] for r in selected],
                )
                self.assertFalse((root / "controlled_32768").exists())
                out = root / "cases" / ("folio50-" + case) / "controlled_32768"
                progress = json.loads((out / "progress.json").read_text())
                self.assertEqual((progress["completed"], progress["total"]), (2, 2))
                protocol = json.loads((out / "protocol.json").read_text())
                self.assertEqual(protocol["n_per_mode"], 1)

    def test_invalid_case_is_rejected_before_contacting_ollama(self):
        for flags in (["--case", "051"], ["--case", "033", "--pilot"]):
            argv = ["run", "--results-dir", "unused", *flags]
            with (
                patch.object(sys, "argv", argv),
                patch.object(sys, "stderr", io.StringIO()),
                patch.object(run_reasoning, "api") as api,
                self.assertRaises(SystemExit) as stopped,
            ):
                run_reasoning.main()
            self.assertEqual(stopped.exception.code, 2)
            api.assert_not_called()

    def test_follow_skips_history_and_waits_for_a_complete_utf8_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "responses.jsonl"
            line = '{"id":"žyma"}\n'.encode()
            path.write_bytes(b'{"id":1}\n{"id":2}\n' + line[:8])
            with path.open("rb") as stream:
                followed = reasoning_log.records(stream, follow=True)
                self.assertEqual(next(followed), {"id": 2})
                with path.open("ab") as writer:
                    writer.write(line[8:])
                self.assertEqual(next(followed), {"id": "žyma"})


if __name__ == "__main__":
    unittest.main()
