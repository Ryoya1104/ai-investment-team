import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local_analyst import run, schema, token_count
from swing.analyst import ORDER


class LocalTest(unittest.TestCase):
    def test_constrain_format_not_verdict(self):
        shape = schema()
        self.assertEqual(shape["required"], list(ORDER))
        self.assertEqual(shape["properties"]["verdict"]["enum"], ["recommend", "not_recommend", "insufficient"])
        self.assertEqual(shape["properties"]["evidence"]["items"]["properties"]["value"], {"type": "string"})

    def test_local_files_only_and_reuse(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            engine = base / "completion"
            weights = base / "model.gguf"
            out = base / "exercise"
            engine.write_bytes(b"fake")
            weights.write_bytes(b"fixture")
            folders = []

            def generate(command, **opts):
                tmp = Path(opts["cwd"])
                folders.append(tmp)
                self.assertIn("--offline", command)
                self.assertIn(str(weights), command)
                self.assertNotIn("LLAMA_ARG_MODEL_URL", opts["env"])
                self.assertEqual(opts["stdin"], subprocess.DEVNULL)
                self.assertEqual(json.loads((tmp / "format.json").read_text(encoding="utf-8")), schema())
                prompt = (tmp / "input.txt").read_text(encoding="utf-8")
                self.assertIn("<materials>", prompt)
                self.assertNotIn("https://", prompt)
                self.assertNotIn("fixture", prompt)
                return subprocess.CompletedProcess(command, 0, "{}", "total time = 18.9 ms /  567 tokens")

            with patch.dict(os.environ, LLAMA_ARG_MODEL_URL="invalid"), \
                    patch("local_analyst.subprocess.run", side_effect=generate) as execute:
                first = run(engine, weights, out, 1)
                self.assertEqual(first["tokens"], 567)
                self.assertEqual(first["valid"], 0)
                self.assertEqual(run(engine, weights, out, 1)["started"], 2)
                self.assertEqual(execute.call_count, 2)
                self.assertFalse(any(p.exists() for p in folders))
                weights.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    run(engine, weights, out, 1)
                self.assertEqual(execute.call_count, 2)

    def test_missing_metrics_fail_closed(self):
        with self.assertRaises(ValueError):
            token_count("no stats")
