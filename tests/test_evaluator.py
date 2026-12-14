from __future__ import annotations

import unittest
from pathlib import Path

from report_stats.evaluator import evaluate_section
from report_stats.models import ReportRecord, SectionSpec
from report_stats.numeric import divide, format_value
try:  # тесты импортированы как пакет (discover -t ., discover из корня)
    from .support import parse_spec_file_from_dict
except ImportError:  # тесты импортированы как top-level модули (discover -s tests)
    from support import parse_spec_file_from_dict  # type: ignore[no-redef]


def make_report(
    *,
    own_total: int = 10,
    own_count: int = 2,
    place: str = "msk",
    executor: int = 1,
    duration_s: int = 5,
    total: int | None = None,
    chain_depth: int = 1,
    week: str = "2025-W03",
    root_place: str | None = None,
    root_week: str | None = None,
) -> ReportRecord:
    total_value = own_total if total is None else total
    return ReportRecord(
        rel_path=f"2025-01-15/{place}/{executor}/rep",
        abs_path=Path("."),
        date="2025-01-15",
        place=place,
        executor=executor,
        report_name="rep",
        own_total=own_total,
        own_count=own_count,
        duration_s=duration_s,
        records_files=1,
        size_sum=100,
        created_at="2025-01-15T10:00:00Z",
        total=total_value,
        count=own_count,
        chain_depth=chain_depth,
        share=divide(own_total, total_value),
        week=week,
        root_place=place if root_place is None else root_place,
        root_week=week if root_week is None else root_week,
    )


def section_from(section: dict) -> SectionSpec:
    return parse_spec_file_from_dict([section]).sections[0]


def values_of(section: dict, reports: list[ReportRecord]) -> list[list[str]]:
    evaluated = evaluate_section(section_from(section), reports)
    assert evaluated is not None
    return [row.values for row in evaluated.rows]


class TestCharacteristicReferences(unittest.TestCase):
    def test_char_allows_forward_reference(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "alias": {"op": "char", "name": "reports"},
                "reports": {"op": "count"},
            },
        }
        self.assertEqual(values_of(section, [make_report(), make_report()]), [["2", "2"]])

    def test_char_chain_resolves_in_arbitrary_order(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "third": {"op": "char", "name": "second"},
                "second": {"op": "char", "name": "first"},
                "first": {"op": "count"},
            },
        }
        self.assertEqual(values_of(section, [make_report()]), [["1", "1", "1"]])

    def test_ratio_operands_may_reference_characteristics(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "total": {"op": "sum", "of": {"report": "total"}},
                "reports": {"op": "count"},
                "avg": {"op": "ratio", "num": {"char": "total"}, "den": {"char": "reports"}},
            },
        }
        reports = [make_report(own_total=10, total=10), make_report(own_total=20, total=20)]
        self.assertEqual(values_of(section, reports), [["30", "2", "15.000000"]])

    def test_undefined_characteristic_propagates_dash(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "max_share": {"op": "max", "of": {"report": "share"}},
                "alias": {"op": "char", "name": "max_share"},
                "half": {"op": "ratio", "num": {"char": "alias"}, "den": {"char": "reports"}},
                "reports": {"op": "count"},
            },
        }
        # total == 0 -> share не определён, поэтому максимум и все зависящие величины тоже '-'
        report = make_report(own_total=0, total=0)
        self.assertEqual(values_of(section, [report]), [["-", "-", "-", "1"]])


class TestAggregates(unittest.TestCase):
    def test_ratio_with_zero_denominator_is_dash(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "avg": {"op": "ratio", "num": {"report": "total"}, "den": {"report": "own_count"}}
            },
        }
        self.assertEqual(values_of(section, [make_report(own_count=0)]), [["-"]])

    def test_sum_of_share_keeps_six_digits(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "share_sum": {"op": "sum", "of": {"report": "share"}},
            },
        }
        reports = [
            make_report(own_total=10, total=20),
            make_report(own_total=20, total=30),
        ]
        self.assertEqual(values_of(section, reports), [["1.166667"]])

    def test_max_and_p90_of_share_are_formatted(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "max_share": {"op": "max", "of": {"report": "share"}},
                "p90_share": {"op": "p90", "of": {"report": "share"}},
            },
        }
        reports = [
            make_report(own_total=10, total=20),
            make_report(own_total=20, total=30),
            make_report(own_total=10, total=10),
        ]
        self.assertEqual(values_of(section, reports), [["1.000000", "1.000000"]])

    def test_sum_of_share_uses_exact_values(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "share_sum": {"op": "sum", "of": {"report": "share"}},
            },
        }
        reports = [
            make_report(own_total=1, total=3),
            make_report(own_total=1, total=3),
            make_report(own_total=1, total=3),
        ]
        # 1/3 + 1/3 + 1/3 = 1 -> 1.000000, а не 0.999999 от поштучно округлённых долей
        self.assertEqual(values_of(section, reports), [["1.000000"]])

    def test_char_chain_keeps_precision_before_rounding(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "reports": {"op": "count"},
                "avg": {"op": "ratio", "num": {"report": "total"}, "den": {"report": "count"}},
                "half_avg": {"op": "ratio", "num": {"char": "avg"}, "den": {"char": "reports"}},
            },
        }
        reports = [
            make_report(own_total=1, total=1, own_count=1),
            make_report(own_total=1, total=1, own_count=2),
        ]
        # total = 2, count = 3 -> avg = 2/3, half_avg = (2/3) / 2 = 1/3
        self.assertEqual(values_of(section, reports), [["2", "0.666667", "0.333333"]])

    def test_sum_of_share_ignores_undefined_values(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": None,
            "characteristics": {
                "share_sum": {"op": "sum", "of": {"report": "share"}},
            },
        }
        reports = [make_report(own_total=10, total=20), make_report(own_total=0, total=0)]
        self.assertEqual(values_of(section, reports), [["0.500000"]])


class TestFilterAndGrouping(unittest.TestCase):
    def test_where_on_chain_depth(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": {"field": "chain_depth", "gt": 1},
            "characteristics": {"cnt": {"op": "count"}},
        }
        reports = [
            make_report(place="msk", chain_depth=1),
            make_report(place="msk", chain_depth=2),
            make_report(place="spb", chain_depth=3),
        ]
        self.assertEqual(values_of(section, reports), [["1"], ["1"]])

    def test_where_on_share_compares_exact_value(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": {"field": "share", "gt": 0.333333},
            "characteristics": {"cnt": {"op": "count"}},
        }
        # 1/3 строго больше 0.333333, хотя при печати доля равна 0.333333
        self.assertEqual(values_of(section, [make_report(own_total=1, total=3)]), [["1"]])

    def test_where_on_share_skips_undefined_value(self) -> None:
        section = {
            "name": "s",
            "group_by": "place",
            "where": {"field": "share", "gt": 0},
            "characteristics": {"cnt": {"op": "count"}},
        }
        reports = [make_report(own_total=0, total=0), make_report(own_total=5, total=10)]
        self.assertEqual(values_of(section, reports), [["1"]])

    def test_group_by_week_sorts_keys(self) -> None:
        section = {
            "name": "s",
            "group_by": "week",
            "where": None,
            "characteristics": {"cnt": {"op": "count"}},
        }
        reports = [
            make_report(week="2025-W02"),
            make_report(week="2025-W01"),
            make_report(week="2025-W02"),
        ]
        evaluated = evaluate_section(section_from(section), reports)
        assert evaluated is not None
        self.assertEqual([row.key for row in evaluated.rows], ["2025-W01", "2025-W02"])
        self.assertEqual([row.values for row in evaluated.rows], [["1"], ["2"]])

    def test_group_by_root_place_uses_session_root(self) -> None:
        section = {
            "name": "s",
            "group_by": "root_place",
            "where": None,
            "characteristics": {"cnt": {"op": "count"}},
        }
        reports = [
            make_report(place="spb", root_place="msk"),
            make_report(place="msk", root_place="msk"),
        ]
        evaluated = evaluate_section(section_from(section), reports)
        assert evaluated is not None
        self.assertEqual([row.key for row in evaluated.rows], ["msk"])
        self.assertEqual(evaluated.rows[0].values, ["2"])

    def test_empty_section_is_not_printed(self) -> None:
        section = {
            "name": "s",
            "group_by": "week",
            "where": {"field": "chain_depth", "gt": 10},
            "characteristics": {"cnt": {"op": "count"}},
        }
        self.assertIsNone(evaluate_section(section_from(section), [make_report()]))


class TestShareValue(unittest.TestCase):
    def test_division_is_exact_and_rounding_happens_only_on_print(self) -> None:
        self.assertEqual(format_value(divide(1, 3)), "0.333333")
        self.assertEqual(format_value(divide(2, 3)), "0.666667")
        # 1 / 2_000_000 = 0.0000005 -> половина вверх даёт 0.000001
        self.assertEqual(format_value(divide(1, 2_000_000)), "0.000001")
        # 1 / 2_500_000 = 0.0000004 -> округляется вниз до 0.000000
        self.assertEqual(format_value(divide(1, 2_500_000)), "0.000000")
        self.assertIsNone(divide(1, 0))
        self.assertEqual(format_value(None), "-")


if __name__ == "__main__":
    unittest.main()
