from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:  # тесты импортированы как пакет (discover -t ., discover из корня)
    from .support import base_link, create_report
except ImportError:  # тесты импортированы как top-level модули (discover -s tests)
    from support import base_link, create_report  # type: ignore[no-redef]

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


class TestCliStage2(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name) / "data"
        self.root.mkdir()
        self.spec_path = Path(self._tmpdir.name) / "spec.json"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _run_cli(
        self, *args: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CLI_BIN), *args],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(cwd) if cwd is not None else None,
        )

    def _build_session(self) -> None:
        first = create_report(
            self.root,
            "2024-12-30/msk/10/rep1",
            total=10,
            count=1,
            duration_s=10,
            created_at="2024-12-30T10:00:00Z",
        )
        second_dir = self.root / "2025-01-06/msk/10/rep2"
        second = create_report(
            self.root,
            "2025-01-06/msk/10/rep2",
            total=20,
            count=2,
            duration_s=50,
            created_at="2025-01-06T10:00:00Z",
            base=base_link(second_dir, first),
        )
        third = create_report(
            self.root,
            "2025-01-07/spb/2/rep3",
            total=30,
            count=3,
            duration_s=90,
            created_at="2025-01-07T10:00:00Z",
        )
        fourth_dir = self.root / "2025-01-07/spb/2/rep4"
        create_report(
            self.root,
            "2025-01-07/spb/2/rep4",
            total=0,
            count=0,
            duration_s=5,
            created_at="2025-01-11T10:00:00Z",
            base=base_link(fourth_dir, third),
        )

    def test_end_to_end_sessions_and_char_references(self) -> None:
        self._build_session()
        spec = {
            "sections": [
                {
                    "name": "by places",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {
                        "reports": {"op": "count"},
                        "total": {"op": "sum", "of": {"report": "total"}},
                        "avg": {
                            "op": "ratio",
                            "num": {"report": "total"},
                            "den": {"report": "count"},
                        },
                        "p90_depth": {"op": "p90", "of": {"report": "chain_depth"}},
                        "half_avg": {
                            "op": "ratio",
                            "num": {"char": "avg"},
                            "den": {"char": "reports"},
                        },
                    },
                },
                {
                    "name": "long",
                    "group_by": "root_week",
                    "where": {"field": "chain_depth", "gt": 1},
                    "characteristics": {
                        "reports": {"op": "count"},
                        "slowest": {"op": "max", "of": {"report": "duration_s"}},
                        "share_per_depth": {
                            "op": "ratio",
                            "num": {"report": "share"},
                            "den": {"report": "chain_depth"},
                        },
                    },
                },
                {
                    "name": "weeks",
                    "group_by": "week",
                    "where": None,
                    "characteristics": {
                        "depth": {"op": "max", "of": {"report": "chain_depth"}},
                        "root_place": {"op": "char", "name": "depth"},
                    },
                },
            ]
        }
        self.spec_path.write_text(json.dumps(spec), encoding="utf-8")

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "broken: 0\n")

        expected_stdout = (
            "[by places]\n"
            "msk 2 40 10.000000 2 5.000000\n"
            "spb 2 60 10.000000 2 5.000000\n"
            "[long]\n"
            "2025-W01 1 50 0.333333\n"
            "2025-W02 1 5 0.000000\n"
            "[weeks]\n"
            "2025-W01 1 1\n"
            "2025-W02 2 2\n"
        )
        self.assertEqual(res.stdout, expected_stdout)

    def test_broken_chain_diagnostics_and_exit_1(self) -> None:
        create_report(self.root, "2025-01-01/msk/1/good", total=10, count=1)

        # bad-base: цель существует, но это не отчёт каталога
        (self.root / "loose").mkdir()
        bad_base_dir = self.root / "2025-01-02/msk/1/badbase"
        create_report(
            self.root,
            "2025-01-02/msk/1/badbase",
            base=base_link(bad_base_dir, self.root / "loose"),
        )

        # Взаимный цикл
        cyc_a = self.root / "2025-01-03/msk/1/cyc_a"
        cyc_b = self.root / "2025-01-03/msk/1/cyc_b"
        create_report(self.root, "2025-01-03/msk/1/cyc_a", base=base_link(cyc_a, cyc_b))
        create_report(self.root, "2025-01-03/msk/1/cyc_b", base=base_link(cyc_b, cyc_a))

        # Битый предок и его потомок
        ancestor = create_report(self.root, "2025-01-04/msk/1/bad_json")
        (ancestor / "meta.json").write_text("{broken", encoding="utf-8")
        child_dir = self.root / "2025-01-05/msk/1/child"
        create_report(self.root, "2025-01-05/msk/1/child", base=base_link(child_dir, ancestor))

        # outside-root и unresolved-link для base
        create_report(self.root, "2025-01-06/msk/1/outside", base="../../../../../../etc")
        create_report(self.root, "2025-01-06/msk/1/unres", base="../../../2025-02-01/msk/1/none")

        spec = {
            "sections": [
                {
                    "name": "s",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {
                        "cnt": {"op": "count"},
                        "sum_total": {"op": "sum", "of": {"report": "total"}},
                    },
                }
            ]
        }
        self.spec_path.write_text(json.dumps(spec), encoding="utf-8")

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout, "[s]\nmsk 1 10\n")

        lines = res.stderr.strip().splitlines()
        expected_codes = [
            ("2025-01-02/msk/1/badbase", "bad-base"),
            ("2025-01-03/msk/1/cyc_a", "base-cycle"),
            ("2025-01-03/msk/1/cyc_b", "base-cycle"),
            ("2025-01-04/msk/1/bad_json", "bad-json"),
            ("2025-01-05/msk/1/child", "broken-base"),
            ("2025-01-06/msk/1/outside", "outside-root"),
            ("2025-01-06/msk/1/unres", "unresolved-link"),
        ]
        self.assertEqual(len(lines), len(expected_codes) + 1)
        for line, (rel_path, code) in zip(lines, expected_codes):
            self.assertTrue(
                line.startswith(f"{code}: {rel_path}: "),
                msg=f"ожидалась строка {code}: {rel_path}: ..., получена {line!r}",
            )
        self.assertEqual(lines[-1], f"broken: {len(expected_codes)}")

    def test_relative_root_path_is_supported(self) -> None:
        base_dir = create_report(self.root, "2025-01-01/msk/1/base", total=10, count=1)
        child_dir = self.root / "2025-01-02/msk/1/child"
        create_report(
            self.root,
            "2025-01-02/msk/1/child",
            total=20,
            count=2,
            base=base_link(child_dir, base_dir),
        )
        linked = create_report(self.root, "2025-01-03/msk/1/with_links", total=0, count=1)
        (linked / "numbers" / "total.txt").unlink()
        os.symlink(
            os.path.relpath(base_dir / "numbers" / "total.txt", linked / "numbers"),
            linked / "numbers" / "total.txt",
        )

        spec = {
            "sections": [
                {
                    "name": "s",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {
                        "cnt": {"op": "count"},
                        "total": {"op": "sum", "of": {"report": "total"}},
                    },
                }
            ]
        }
        self.spec_path.write_text(json.dumps(spec), encoding="utf-8")

        res = self._run_cli("data", "spec.json", cwd=Path(self._tmpdir.name))
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stderr, "broken: 0\n")
        # base: 10, child: 10 + 20, with_links (own_total по симлинку): 10
        self.assertEqual(res.stdout, "[s]\nmsk 3 50\n")

    def test_bad_spec_characteristic_cycle_exits_2(self) -> None:
        create_report(self.root, "2025-01-01/msk/1/good")
        spec = {
            "sections": [
                {
                    "name": "s",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {
                        "a": {"op": "char", "name": "b"},
                        "b": {"op": "char", "name": "a"},
                    },
                }
            ]
        }
        self.spec_path.write_text(json.dumps(spec), encoding="utf-8")

        res = self._run_cli(str(self.root), str(self.spec_path))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, "")
        self.assertTrue(res.stderr.startswith(f"bad-spec: {self.spec_path}: "))
        self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
