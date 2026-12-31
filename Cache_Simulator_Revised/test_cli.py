import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class CliTests(unittest.TestCase):
    def call(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "cli.py"), *args],
                              cwd=ROOT, text=True, capture_output=True)

    def test_run(self):
        result = self.call("run", "array_n50000.trace", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)[0]
        self.assertEqual(row["total_accesses"], 50000)
        self.assertEqual(row["hits"], 43750)

    def test_compare_and_sweep(self):
        result = self.call("compare", "binary_search_n75000.trace", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(json.loads(result.stdout)), 5)
        result = self.call("sweep", "binary_search_n75000.trace", "--factor", "policy", "--format", "json")
        self.assertEqual(len(json.loads(result.stdout)), 3)

    def test_custom_trace_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.trace"
            path.write_text("R,0x0\nW,0x4\nR,0x40\nR,0x0\n", encoding="utf-8")
            result = self.call("inspect", str(path), "--capacity", "64", "--block", "16",
                               "--org", "direct", "--format", "json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([r["outcome"] for r in json.loads(result.stdout)],
                             ["MISS", "HIT", "MISS", "MISS"])
            path.write_text("bad input\n", encoding="utf-8")
            result = self.call("run", str(path))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("line 1", result.stderr)

    def test_invalid_config(self):
        result = self.call("run", "array_n50000.trace", "--capacity", "33")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Capacity", result.stderr)


if __name__ == "__main__":
    unittest.main()
