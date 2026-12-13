from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_BIN = REPO_ROOT / "report-stats"


class TestCliStage1(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name) / "data"
        self.root.mkdir()
        self.spec_path = Path(self._tmpdir.name) / "spec.json"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CLI_BIN), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def _make_report(
        self,
        rel_dir: str,
        total: int,
        count: int,
        duration_s: int,
        sizes: list[int],
    ) -> None:
        rdir = self.root / rel_dir
        (rdir / "numbers").mkdir(parents=True, exist_ok=True)
        (rdir / "records").mkdir(parents=True, exist_ok=True)
        (rdir / "numbers" / "total.txt").write_text(f"{total}\n", encoding="utf-8")
        (rdir / "numbers" / "count.txt").write_text(f"{count}\n", encoding="utf-8")
        meta = {
            "created_at": "2025-02-01T12:00:00Z",
            "duration_s": duration_s,
            "tool": "worker",
            "tool_version": "2.1",
            "note": "run",
        }
        (rdir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        for idx, sz in enumerate(sizes):
            (rdir / "records" / f"rec_{idx}.json").write_text(
                json.dumps({"size": sz, "code": "OK"}),
                encoding="utf-8",
            )

    def test_end_to_end_clean_data_exit_0(self) -> None:
        # msk: 2 отчёта, spb: 1 отчёт
        self._make_report("2025-02-01/msk/10/r1", total=100, count=3, duration_s=10, sizes=[50, 50])
        self._make_report("2025-02-01/msk/2/r2", total=205, count=3, duration_s=30, sizes=[200])
        self._make_report("2025-02-01/spb/10/r3", total=50, count=0, duration_s=20, sizes=[])

        spec = {
            "sections": [
                {
                    "name": "places_summary",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {
                        "cnt": {"op": "count"},
                        "sum_tot": {"op": "sum", "of": {"report": "own_total"}},
                        "max_dur": {"op": "max", "of": {"report": "duration_s"}},
                        "p90_dur": {"op": "p90", "of": {"report": "duration_s"}},
                        "ratio_tc": {
                            "op": "ratio",
                            "num": {"report": "own_total"},
                            "den": {"report": "own_count"},
                        },
                    },
                },
                {
                    "name": "executors_filtered",
                    "group_by": "executor",
                    "where": {"field": "own_total", "gt": 60},
                    "characteristics": {
                        "reports": {"op": "count"},
                        "size_all": {"op": "sum", "of": {"report": "size_sum"}},
                    },
                },
                {
                    "name": "empty_section",
                    "group_by": "place",
                    "where": {"field": "own_total", "gt": 999999},
                    "characteristics": {"cnt": {"op": "count"}},
                },
            ]
        }
        self.spec_path.write_text(json.dumps(spec), encoding="utf-8")

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "broken: 0\n")

        # msk: sum_tot=305, sum_count=6 -> 305/6 = 50.8333333... -> 50.833333
        # spb: sum_tot=50, sum_count=0 -> "-"
        # executors (сортировка как int: 2 перед 10): 2 -> size_all=200, 10 -> size_all=100
        # empty_section не выводится вообще
        expected_stdout = (
            "[places_summary]\n"
            "msk 2 305 30 30 50.833333\n"
            "spb 1 50 20 20 -\n"
            "[executors_filtered]\n"
            "2 1 200\n"
            "10 1 100\n"
        )
        self.assertEqual(res.stdout, expected_stdout)

    def test_broken_reports_exit_1_and_sorted_stderr(self) -> None:
        self._make_report("2025-02-01/msk/1/good", total=10, count=1, duration_s=5, sizes=[10])

        # Два битых отчёта в обратном лексикографическом порядке
        b2 = self.root / "2025-02-02/msk/1/bad_b"
        b2.mkdir(parents=True)
        b1 = self.root / "2025-02-01/msk/1/bad_a"
        b1.mkdir(parents=True)

        spec = {
            "sections": [
                {
                    "name": "s",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {"cnt": {"op": "count"}},
                }
            ]
        }
        self.spec_path.write_text(json.dumps(spec), encoding="utf-8")

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout, "[s]\nmsk 1\n")

        stderr_lines = res.stderr.strip().splitlines()
        self.assertEqual(len(stderr_lines), 3)
        self.assertTrue(stderr_lines[0].startswith("missing-structure: 2025-02-01/msk/1/bad_a: "))
        self.assertTrue(stderr_lines[1].startswith("missing-structure: 2025-02-02/msk/1/bad_b: "))
        self.assertEqual(stderr_lines[2], "broken: 2")

    def test_empty_names_and_characteristics_are_valid_in_cli(self) -> None:
        self._make_report("2025-02-01/msk/1/r1", total=10, count=1, duration_s=5, sizes=[])
        self.spec_path.write_text(
            '{"sections":[{"name":"","group_by":"place","where":null,'
            '"characteristics":{"":{"op":"count"}}},'
            '{"name":"empty","group_by":"executor","where":null,'
            '"characteristics":{}}]}',
            encoding="utf-8",
        )

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "[]\nmsk 1\n[empty]\n1\n")
        self.assertEqual(res.stderr, "broken: 0\n")

    def test_bad_spec_exit_2_and_empty_stdout(self) -> None:
        self.spec_path.write_text('{"sections": "not_a_list"}', encoding="utf-8")

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, "")
        self.assertTrue(res.stderr.startswith(f"bad-spec: {self.spec_path}: "))

    def test_nonstandard_json_number_is_reported_as_bad_spec(self) -> None:
        self.spec_path.write_text(
            '{"sections":[{"name":"s","group_by":"place",'
            '"where":{"field":"own_total","gt":NaN},'
            '"characteristics":{"n":{"op":"count"}}}]}',
            encoding="utf-8",
        )

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, "")
        self.assertTrue(res.stderr.startswith(f"bad-spec: {self.spec_path}: "))
        self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
