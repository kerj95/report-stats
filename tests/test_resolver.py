from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from report_stats.numeric import format_value
from report_stats.resolver import iso_week, resolve_sessions
from report_stats.scanner import scan_reports
try:  # тесты импортированы как пакет (discover -t ., discover из корня)
    from .support import base_link, create_report
except ImportError:  # тесты импортированы как top-level модули (discover -s tests)
    from support import base_link, create_report  # type: ignore[no-redef]


class TestResolver(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name) / "data"
        self.root.mkdir()

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _resolve(self):
        return resolve_sessions(scan_reports(self.root))

    def _split(self, result):
        valid = {report.rel_path: report for report in result.valid_reports}
        broken = {report.rel_path: report.code for report in result.broken_reports}
        return valid, broken

    def test_chain_accumulates_total_count_and_depth(self) -> None:
        first = create_report(
            self.root,
            "2024-12-30/msk/10/a",
            total=10,
            count=1,
            created_at="2024-12-30T10:00:00Z",
        )
        second = create_report(
            self.root,
            "2025-01-06/msk/10/b",
            total=20,
            count=2,
            created_at="2025-01-06T10:00:00Z",
            base=base_link(self.root / "2025-01-06/msk/10/b", first),
        )
        third_dir = self.root / "2025-01-07/msk/10/c"
        create_report(
            self.root,
            "2025-01-07/msk/10/c",
            total=30,
            count=3,
            created_at="2025-01-07T10:00:00Z",
            base=base_link(third_dir, second),
        )

        valid, broken = self._split(self._resolve())
        self.assertEqual(broken, {})

        rep_a = valid["2024-12-30/msk/10/a"]
        self.assertEqual(rep_a.total, 10)
        self.assertEqual(rep_a.count, 1)
        self.assertEqual(rep_a.chain_depth, 1)
        self.assertEqual(format_value(rep_a.share), "1.000000")
        self.assertEqual(rep_a.week, "2025-W01")
        self.assertEqual(rep_a.root_place, "msk")
        self.assertEqual(rep_a.root_week, "2025-W01")

        rep_b = valid["2025-01-06/msk/10/b"]
        self.assertEqual(rep_b.total, 30)
        self.assertEqual(rep_b.count, 3)
        self.assertEqual(rep_b.chain_depth, 2)
        self.assertEqual(format_value(rep_b.share), "0.666667")
        self.assertEqual(rep_b.week, "2025-W02")

        rep_c = valid["2025-01-07/msk/10/c"]
        self.assertEqual(rep_c.total, 60)
        self.assertEqual(rep_c.count, 6)
        self.assertEqual(rep_c.chain_depth, 3)
        self.assertEqual(format_value(rep_c.share), "0.500000")
        self.assertEqual(rep_c.root_place, "msk")
        self.assertEqual(rep_c.root_week, "2025-W01")

    def test_branching_session_counts_base_in_every_branch(self) -> None:
        base_dir = create_report(self.root, "2025-01-01/msk/1/base", total=100, count=10)
        first_dir = self.root / "2025-01-02/msk/1/branch_a"
        second_dir = self.root / "2025-01-02/msk/1/branch_b"
        create_report(
            self.root,
            "2025-01-02/msk/1/branch_a",
            total=10,
            count=1,
            base=base_link(first_dir, base_dir),
        )
        create_report(
            self.root,
            "2025-01-02/msk/1/branch_b",
            total=20,
            count=2,
            base=base_link(second_dir, base_dir),
        )

        valid, broken = self._split(self._resolve())
        self.assertEqual(broken, {})
        self.assertEqual(valid["2025-01-01/msk/1/base"].total, 100)
        self.assertEqual(valid["2025-01-01/msk/1/base"].chain_depth, 1)
        self.assertEqual(valid["2025-01-02/msk/1/branch_a"].total, 110)
        self.assertEqual(valid["2025-01-02/msk/1/branch_a"].count, 11)
        self.assertEqual(valid["2025-01-02/msk/1/branch_a"].chain_depth, 2)
        self.assertEqual(valid["2025-01-02/msk/1/branch_b"].total, 120)
        self.assertEqual(valid["2025-01-02/msk/1/branch_b"].count, 12)

    def test_share_rounds_half_up_at_sixth_digit_when_printed(self) -> None:
        # 1 / 2_000_000 = 0.0000005 -> округление половины вверх даёт 0.000001
        base_dir = create_report(self.root, "2025-01-01/msk/1/a", total=1999999)
        child_dir = self.root / "2025-01-02/msk/1/b"
        create_report(
            self.root,
            "2025-01-02/msk/1/b",
            total=1,
            count=0,
            base=base_link(child_dir, base_dir),
        )
        # 1 / 2_500_000 = 0.0000004 -> округляется вниз до 0.000000
        small_base = create_report(self.root, "2025-01-01/spb/1/a", total=2499999)
        small_child = self.root / "2025-01-02/spb/1/b"
        create_report(
            self.root,
            "2025-01-02/spb/1/b",
            total=1,
            count=0,
            base=base_link(small_child, small_base),
        )

        valid, _ = self._split(self._resolve())
        self.assertEqual(format_value(valid["2025-01-02/msk/1/b"].share), "0.000001")
        self.assertEqual(format_value(valid["2025-01-02/spb/1/b"].share), "0.000000")

    def test_share_is_undefined_when_total_is_zero(self) -> None:
        base_dir = create_report(self.root, "2025-01-01/msk/1/a", total=5, count=1)
        child_dir = self.root / "2025-01-02/msk/1/b"
        create_report(
            self.root,
            "2025-01-02/msk/1/b",
            total=-5,
            count=-1,
            base=base_link(child_dir, base_dir),
        )

        valid, broken = self._split(self._resolve())
        self.assertEqual(broken, {})
        child = valid["2025-01-02/msk/1/b"]
        self.assertEqual(child.total, 0)
        self.assertIsNone(child.share)

    def test_iso_week_handles_calendar_year_boundary(self) -> None:
        self.assertEqual(_week("2024-12-30T00:00:00Z"), "2025-W01")
        self.assertEqual(_week("2025-01-05T23:59:59Z"), "2025-W01")
        self.assertEqual(_week("2025-01-06T00:00:00Z"), "2025-W02")
        self.assertEqual(_week("2026-01-01T00:00:00Z"), "2026-W01")

    def test_root_week_comes_from_root_report_of_session(self) -> None:
        base_dir = create_report(
            self.root,
            "2024-12-30/msk/1/a",
            created_at="2024-12-30T10:00:00Z",
        )
        child_dir = self.root / "2025-01-10/msk/1/b"
        create_report(
            self.root,
            "2025-01-10/msk/1/b",
            created_at="2025-01-10T10:00:00Z",
            base=base_link(child_dir, base_dir),
        )

        valid, _ = self._split(self._resolve())
        child = valid["2025-01-10/msk/1/b"]
        self.assertEqual(child.week, "2025-W02")
        self.assertEqual(child.root_week, "2025-W01")

    def test_bad_base_when_target_has_no_meta_json(self) -> None:
        target = self.root / "2025-01-03/msk/1/not_report"
        (target / "numbers").mkdir(parents=True)
        (target / "records").mkdir(parents=True)
        child_dir = self.root / "2025-01-03/msk/1/child"
        create_report(
            self.root,
            "2025-01-03/msk/1/child",
            base=base_link(child_dir, target),
        )

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-03/msk/1/child"], "bad-base")

    def test_bad_base_when_target_is_a_file(self) -> None:
        source = create_report(self.root, "2025-01-01/msk/1/a")
        child_dir = self.root / "2025-01-02/msk/1/b"
        create_report(
            self.root,
            "2025-01-02/msk/1/b",
            base=base_link(child_dir, source / "meta.json"),
        )

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/b"], "bad-base")

    def test_bad_base_when_target_is_outside_catalog_hierarchy(self) -> None:
        # Каталог с корректной структурой отчёта, но вне иерархии <дата>/<место>/<исполнитель>.
        loose = self.root / "storage" / "snapshot"
        (loose / "numbers").mkdir(parents=True)
        (loose / "records").mkdir(parents=True)
        (loose / "numbers" / "total.txt").write_text("7\n", encoding="utf-8")
        (loose / "numbers" / "count.txt").write_text("1\n", encoding="utf-8")
        (loose / "meta.json").write_text(
            json.dumps(
                {
                    "created_at": "2025-01-01T10:00:00Z",
                    "duration_s": 1,
                    "tool": "test",
                    "tool_version": "1.0",
                    "note": "n",
                }
            ),
            encoding="utf-8",
        )

        child_dir = self.root / "2025-01-02/msk/1/b"
        create_report(self.root, "2025-01-02/msk/1/b", base=base_link(child_dir, loose))

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/b"], "bad-base")

    def test_self_cycle_is_base_cycle(self) -> None:
        create_report(self.root, "2025-01-02/msk/1/self", base=".")

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/self"], "base-cycle")

    def test_long_cycle_marks_every_member_and_downstream(self) -> None:
        dir_a = self.root / "2025-01-05/msk/1/cyc_a"
        dir_b = self.root / "2025-01-05/msk/1/cyc_b"
        dir_c = self.root / "2025-01-05/msk/1/cyc_c"
        create_report(self.root, "2025-01-05/msk/1/cyc_a", base=base_link(dir_a, dir_c))
        create_report(self.root, "2025-01-05/msk/1/cyc_b", base=base_link(dir_b, dir_a))
        create_report(self.root, "2025-01-05/msk/1/cyc_c", base=base_link(dir_c, dir_b))
        downstream = self.root / "2025-01-05/msk/1/after_cycle"
        create_report(self.root, "2025-01-05/msk/1/after_cycle", base=base_link(downstream, dir_a))

        valid, broken = self._split(self._resolve())
        self.assertEqual(valid, {})
        self.assertEqual(broken["2025-01-05/msk/1/cyc_a"], "base-cycle")
        self.assertEqual(broken["2025-01-05/msk/1/cyc_b"], "base-cycle")
        self.assertEqual(broken["2025-01-05/msk/1/cyc_c"], "base-cycle")
        self.assertEqual(broken["2025-01-05/msk/1/after_cycle"], "broken-base")

    def test_broken_ancestor_propagates_broken_base_transitively(self) -> None:
        ancestor = create_report(self.root, "2025-01-06/msk/1/bad_ancestor")
        (ancestor / "meta.json").write_text("{broken", encoding="utf-8")

        child_dir = self.root / "2025-01-07/msk/1/child"
        create_report(self.root, "2025-01-07/msk/1/child", base=base_link(child_dir, ancestor))
        grandchild_dir = self.root / "2025-01-08/msk/1/grandchild"
        create_report(
            self.root,
            "2025-01-08/msk/1/grandchild",
            base=base_link(grandchild_dir, child_dir),
        )

        valid, broken = self._split(self._resolve())
        self.assertEqual(valid, {})
        self.assertEqual(broken["2025-01-06/msk/1/bad_ancestor"], "bad-json")
        self.assertEqual(broken["2025-01-07/msk/1/child"], "broken-base")
        self.assertEqual(broken["2025-01-08/msk/1/grandchild"], "broken-base")

    def test_base_outside_root_and_unresolved_link(self) -> None:
        create_report(
            self.root,
            "2025-01-02/msk/1/outside",
            base="../../../../../../etc",
        )
        create_report(self.root, "2025-01-02/msk/1/unresolved", base="../../../2025-02-01/msk/1/none")

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/outside"], "outside-root")
        self.assertEqual(broken["2025-01-02/msk/1/unresolved"], "unresolved-link")

    def test_base_error_does_not_mask_extra_entry(self) -> None:
        # extra-entry (приоритет 2) важнее ошибки base (приоритеты 7-8).
        outside = self.root / "2025-01-02/msk/1/prio"
        create_report(self.root, "2025-01-02/msk/1/prio", base="../../../../../../etc")
        (outside / "stray.txt").write_text("x", encoding="utf-8")

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/prio"], "extra-entry")

    def test_bad_record_precedes_base_link_error(self) -> None:
        # bad-record (приоритет 6) важнее outside-root для base (приоритет 7).
        report = create_report(
            self.root, "2025-01-02/msk/1/prio_rec", base="../../../../../../etc"
        )
        (report / "records" / "nested.json").mkdir()

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/prio_rec"], "bad-record")

    def test_bad_number_precedes_base_unresolved_link(self) -> None:
        # bad-number (приоритет 4) важнее unresolved-link для base (приоритет 8).
        report = create_report(
            self.root,
            "2025-01-02/msk/1/prio_num",
            base="../../../2026-01-01/msk/1/none",
        )
        (report / "numbers" / "total.txt").write_text("12.5", encoding="utf-8")

        _, broken = self._split(self._resolve())
        self.assertEqual(broken["2025-01-02/msk/1/prio_num"], "bad-number")

    def test_root_place_comes_from_root_report_of_other_place(self) -> None:
        base_dir = create_report(
            self.root,
            "2024-12-30/msk/1/a",
            created_at="2024-12-30T10:00:00Z",
        )
        child_dir = self.root / "2025-01-10/spb/5/b"
        create_report(
            self.root,
            "2025-01-10/spb/5/b",
            created_at="2025-01-10T10:00:00Z",
            base=base_link(child_dir, base_dir),
        )

        valid, broken = self._split(self._resolve())
        self.assertEqual(broken, {})
        child = valid["2025-01-10/spb/5/b"]
        self.assertEqual(child.place, "spb")
        self.assertEqual(child.root_place, "msk")
        self.assertEqual(child.root_week, "2025-W01")
        self.assertEqual(child.week, "2025-W02")

    def test_report_without_base_gets_identity_chain(self) -> None:
        create_report(self.root, "2025-01-02/spb/3/solo", total=42, count=7)
        valid, broken = self._split(self._resolve())
        self.assertEqual(broken, {})
        report = valid["2025-01-02/spb/3/solo"]
        self.assertEqual(report.total, 42)
        self.assertEqual(report.count, 7)
        self.assertEqual(report.chain_depth, 1)
        self.assertEqual(format_value(report.share), "1.000000")
        self.assertEqual(report.root_place, "spb")
        self.assertEqual(report.root_week, report.week)


def _week(created_at: str) -> str:
    return iso_week(created_at)


if __name__ == "__main__":
    unittest.main()
