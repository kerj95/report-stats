from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from report_stats.evaluator import evaluate_section
from report_stats.models import (
    CharacteristicExpr,
    Operand,
    ReportRecord,
    SectionSpec,
)
from report_stats.spec_parser import SpecError, parse_spec_file


class TestSpecParserStage1(unittest.TestCase):
    def _write_and_parse(self, content: str):
        with tempfile.TemporaryDirectory() as tmpdir:
            spec_file = Path(tmpdir) / "spec.json"
            spec_file.write_text(content, encoding="utf-8")
            return parse_spec_file(spec_file)

    def _write_json_and_parse(self, payload: object):
        return self._write_and_parse(json.dumps(payload))

    def test_valid_full_stage1_spec(self) -> None:
        payload = {
            "sections": [
                {
                    "name": "by_places",
                    "group_by": "place",
                    "where": None,
                    "characteristics": {
                        "reports": {"op": "count"},
                        "sum_total": {"op": "sum", "of": {"report": "own_total"}},
                        "p90_dur": {"op": "p90", "of": {"report": "duration_s"}},
                        "max_size": {"op": "max", "of": {"report": "size_sum"}},
                        "avg_total": {
                            "op": "ratio",
                            "num": {"report": "own_total"},
                            "den": {"report": "own_count"},
                        },
                    },
                },
                {
                    "name": "filtered_executors",
                    "group_by": "executor",
                    "where": {"field": "records_files", "gt": 5.5},
                    "characteristics": {
                        "cnt": {"op": "count"},
                    },
                },
            ]
        }

        spec = self._write_json_and_parse(payload)
        self.assertEqual(len(spec.sections), 2)

        sec0 = spec.sections[0]
        self.assertEqual(sec0.name, "by_places")
        self.assertEqual(sec0.group_by, "place")
        self.assertIsNone(sec0.where)
        self.assertEqual(
            list(sec0.characteristics.keys()),
            ["reports", "sum_total", "p90_dur", "max_size", "avg_total"],
        )
        self.assertEqual(sec0.characteristics["reports"].op, "count")
        self.assertEqual(sec0.characteristics["sum_total"].of.report, "own_total")  # type: ignore[union-attr]
        self.assertEqual(sec0.characteristics["avg_total"].den.report, "own_count")  # type: ignore[union-attr]

        sec1 = spec.sections[1]
        self.assertEqual(sec1.group_by, "executor")
        self.assertIsNotNone(sec1.where)
        self.assertEqual(sec1.where.field, "records_files")  # type: ignore[union-attr]
        self.assertEqual(sec1.where.gt, 5.5)  # type: ignore[union-attr]

    def test_empty_sections_list_is_valid(self) -> None:
        spec = self._write_json_and_parse({"sections": []})
        self.assertEqual(spec.sections, [])

    def test_missing_file_raises_spec_error(self) -> None:
        with self.assertRaises(SpecError):
            parse_spec_file("/non/existent/path/spec.json")

    def test_invalid_json_syntax(self) -> None:
        with self.assertRaises(SpecError):
            self._write_and_parse("{invalid json")

    def test_nonstandard_json_constants_are_rejected(self) -> None:
        for number in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(number=number):
                content = (
                    '{"sections":[{"name":"s","group_by":"place",'
                    f'"where":{{"field":"own_total","gt":{number}}},'
                    '"characteristics":{"n":{"op":"count"}}}]}'
                )
                with self.assertRaises(SpecError):
                    self._write_and_parse(content)

    def test_large_valid_json_number_is_preserved(self) -> None:
        spec = self._write_and_parse(
            '{"sections":[{"name":"s","group_by":"place",'
            '"where":{"field":"own_total","gt":1e999},'
            '"characteristics":{"n":{"op":"count"}}}]}'
        )
        assert spec.sections[0].where is not None
        self.assertEqual(spec.sections[0].where.gt, Decimal("1e999"))

    def test_large_integer_json_number_is_preserved(self) -> None:
        large_integer = "9" * 5000
        spec = self._write_and_parse(
            '{"sections":[{"name":"s","group_by":"place",'
            f'"where":{{"field":"own_total","gt":{large_integer}}},'
            '"characteristics":{"n":{"op":"count"}}}]}'
        )
        assert spec.sections[0].where is not None
        self.assertEqual(spec.sections[0].where.gt, Decimal(large_integer))

    def test_negative_large_integer_json_number_is_supported(self) -> None:
        large_integer = "-" + "9" * 5000
        spec = self._write_and_parse(
            '{"sections":[{"name":"s","group_by":"place",'
            f'"where":{{"field":"own_total","gt":{large_integer}}},'
            '"characteristics":{"n":{"op":"count"}}}]}'
        )
        assert spec.sections[0].where is not None
        self.assertEqual(spec.sections[0].where.gt, -(10**5000 - 1))

    def test_large_ratio_preserves_precision_before_rounding(self) -> None:
        numerator = 10**100 + 1
        report = ReportRecord(
            rel_path="d/p/1/r",
            abs_path=Path("."),
            date="2025-01-15",
            place="p",
            executor=1,
            report_name="r",
            own_total=numerator,
            own_count=3,
            duration_s=1,
            records_files=0,
            size_sum=0,
            created_at="2025-01-15T10:00:00Z",
        )
        expr = CharacteristicExpr(
            op="ratio",
            num=Operand(report="own_total"),
            den=Operand(report="own_count"),
        )

        result = evaluate_section(
            SectionSpec(name="ratio", group_by="place", where=None, characteristics={"r": expr}),
            [report],
        )

        assert result is not None
        self.assertEqual(
            result.rows[0].values[0],
            "3333333333333333333333333333333333333333333333333333333333333333333333333333333333333333333333333333.666667",
        )

    def test_large_numbers_round_and_format_without_conversion_limit(self) -> None:
        huge = 10**5000
        report = ReportRecord(
            rel_path="d/p/1/r",
            abs_path=Path("."),
            date="2025-01-15",
            place="p",
            executor=1,
            report_name="r",
            own_total=huge,
            own_count=1,
            duration_s=1,
            records_files=0,
            size_sum=0,
            created_at="2025-01-15T10:00:00Z",
        )
        section = SectionSpec(
            name="large",
            group_by="place",
            where=None,
            characteristics={
                "sum": CharacteristicExpr(op="sum", of=Operand(report="own_total")),
                "ratio": CharacteristicExpr(
                    op="ratio",
                    num=Operand(report="own_total"),
                    den=Operand(report="own_count"),
                ),
            },
        )

        result = evaluate_section(section, [report])

        assert result is not None
        expected = "1" + "0" * 5000
        self.assertEqual(result.rows[0].values[0], expected)
        self.assertEqual(result.rows[0].values[1], f"{expected}.000000")

        spec = self._write_and_parse(
            '{"sections":[{"name":"","group_by":"place","where":null,'
            '"characteristics":{"":{"op":"count"}}},'
            '{"name":"empty characteristics","group_by":"executor",'
            '"where":null,"characteristics":{}}]}'
        )
        self.assertEqual(spec.sections[0].name, "")
        self.assertEqual(list(spec.sections[0].characteristics), [""])
        self.assertEqual(spec.sections[1].characteristics, {})

    def test_extra_root_key_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse({"sections": [], "extra": 123})

    def test_extra_and_missing_section_keys_rejected(self) -> None:
        # Лишний ключ
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        {
                            "name": "s1",
                            "group_by": "place",
                            "where": None,
                            "characteristics": {"c": {"op": "count"}},
                            "unexpected": True,
                        }
                    ]
                }
            )

        # Отсутствует where
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        {
                            "name": "s1",
                            "group_by": "place",
                            "characteristics": {"c": {"op": "count"}},
                        }
                    ]
                }
            )

    def test_where_bool_gt_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        {
                            "name": "s1",
                            "group_by": "place",
                            "where": {"field": "own_total", "gt": True},
                            "characteristics": {"c": {"op": "count"}},
                        }
                    ]
                }
            )

    def test_extra_keys_in_expressions_rejected(self) -> None:
        # count с лишним ключом of
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        {
                            "name": "s1",
                            "group_by": "place",
                            "where": None,
                            "characteristics": {
                                "c": {"op": "count", "of": {"report": "own_total"}}
                            },
                        }
                    ]
                }
            )

        # Лишний ключ внутри операнда of
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        {
                            "name": "s1",
                            "group_by": "place",
                            "where": None,
                            "characteristics": {
                                "s": {
                                    "op": "sum",
                                    "of": {"report": "own_total", "extra": 1},
                                }
                            },
                        }
                    ]
                }
            )

    def test_stage2_features_are_accepted(self) -> None:
        # group_by = week
        spec = self._write_json_and_parse(
            {
                "sections": [
                    {
                        "name": "s1",
                        "group_by": "week",
                        "where": None,
                        "characteristics": {"c": {"op": "count"}},
                    }
                ]
            }
        )
        self.assertEqual(spec.sections[0].group_by, "week")

        # Поле total в sum и цепочные величины в where
        spec = self._write_json_and_parse(
            {
                "sections": [
                    {
                        "name": "s1",
                        "group_by": "place",
                        "where": {"field": "chain_depth", "gt": 1},
                        "characteristics": {
                            "s": {"op": "sum", "of": {"report": "total"}},
                            "d": {"op": "max", "of": {"report": "chain_depth"}},
                        },
                    }
                ]
            }
        )
        self.assertEqual(spec.sections[0].where.field, "chain_depth")  # type: ignore[union-attr]

        # Операция char и ratio по характеристикам
        spec = self._write_json_and_parse(
            {
                "sections": [
                    {
                        "name": "s1",
                        "group_by": "place",
                        "where": None,
                        "characteristics": {
                            "c": {"op": "count"},
                            "alias": {"op": "char", "name": "c"},
                            "ratio": {
                                "op": "ratio",
                                "num": {"char": "c"},
                                "den": {"report": "count"},
                            },
                        },
                    }
                ]
            }
        )
        characteristics = spec.sections[0].characteristics
        self.assertEqual(characteristics["alias"].op, "char")
        self.assertEqual(characteristics["alias"].name, "c")
        self.assertEqual(characteristics["ratio"].num, Operand(char="c"))  # type: ignore[union-attr]
        self.assertEqual(characteristics["ratio"].den, Operand(report="count"))  # type: ignore[union-attr]


class TestSpecParserStage2(unittest.TestCase):
    def _write_and_parse(self, content: str):
        with tempfile.TemporaryDirectory() as tmpdir:
            spec_file = Path(tmpdir) / "spec.json"
            spec_file.write_text(content, encoding="utf-8")
            return parse_spec_file(spec_file)

    def _write_json_and_parse(self, payload: object):
        return self._write_and_parse(json.dumps(payload))

    def _section(self, characteristics: dict, *, where=None, group_by: str = "place") -> dict:
        return {
            "name": "s",
            "group_by": group_by,
            "where": where,
            "characteristics": characteristics,
        }

    def test_assignment_example_spec_is_accepted(self) -> None:
        payload = {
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
                    },
                },
            ]
        }

        spec = self._write_json_and_parse(payload)
        self.assertEqual([section.name for section in spec.sections], ["by places", "long"])
        self.assertEqual(spec.sections[0].group_by, "place")
        self.assertEqual(spec.sections[1].group_by, "root_week")
        self.assertEqual(
            list(spec.sections[0].characteristics),
            ["reports", "total", "avg", "p90_depth", "half_avg"],
        )

    def test_unknown_characteristic_reference_is_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {"sections": [self._section({"alias": {"op": "char", "name": "missing"}})]}
            )

        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        self._section(
                            {
                                "a": {"op": "count"},
                                "r": {
                                    "op": "ratio",
                                    "num": {"char": "a"},
                                    "den": {"char": "missing"},
                                },
                            }
                        )
                    ]
                }
            )

    def test_characteristic_cycle_is_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        self._section(
                            {
                                "a": {"op": "char", "name": "b"},
                                "b": {"op": "char", "name": "a"},
                            }
                        )
                    ]
                }
            )

        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {"sections": [self._section({"self_ref": {"op": "char", "name": "self_ref"}})]}
            )

    def test_cycle_through_ratio_operand_is_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        self._section(
                            {
                                "a": {
                                    "op": "ratio",
                                    "num": {"char": "b"},
                                    "den": {"char": "b"},
                                },
                                "b": {"op": "char", "name": "a"},
                            }
                        )
                    ]
                }
            )

    def test_string_report_field_is_rejected_in_where(self) -> None:
        for field_name in ("place", "week", "root_place", "root_week"):
            with self.subTest(field=field_name):
                with self.assertRaises(SpecError):
                    self._write_json_and_parse(
                        {
                            "sections": [
                                self._section(
                                    {"c": {"op": "count"}},
                                    where={"field": field_name, "gt": 1},
                                )
                            ]
                        }
                    )

    def test_string_report_field_is_rejected_in_aggregation(self) -> None:
        for op in ("sum", "p90", "max"):
            with self.subTest(op=op):
                with self.assertRaises(SpecError):
                    self._write_json_and_parse(
                        {
                            "sections": [
                                self._section({"c": {"op": op, "of": {"report": "week"}}})
                            ]
                        }
                    )

    def test_numeric_report_fields_are_allowed_in_num_and_den(self) -> None:
        spec = self._write_json_and_parse(
            {
                "sections": [
                    self._section(
                        {
                            "r": {
                                "op": "ratio",
                                "num": {"report": "share"},
                                "den": {"report": "executor"},
                            }
                        }
                    )
                ]
            }
        )
        self.assertIsNotNone(spec.sections[0].characteristics["r"].num)

    def test_unknown_report_field_is_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {"sections": [self._section({"c": {"op": "sum", "of": {"report": "nope"}}})]}
            )

    def test_unknown_group_by_is_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {"sections": [self._section({"c": {"op": "count"}}, group_by="tool")]}
            )

    def test_extra_keys_in_char_expression_are_rejected(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        self._section(
                            {
                                "a": {"op": "count"},
                                "b": {"op": "char", "name": "a", "of": {"report": "total"}},
                            }
                        )
                    ]
                }
            )

    def test_ratio_operand_requires_exactly_one_key(self) -> None:
        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        self._section(
                            {
                                "a": {"op": "count"},
                                "r": {
                                    "op": "ratio",
                                    "num": {"report": "total", "char": "a"},
                                    "den": {"report": "count"},
                                },
                            }
                        )
                    ]
                }
            )

        with self.assertRaises(SpecError):
            self._write_json_and_parse(
                {
                    "sections": [
                        self._section(
                            {
                                "a": {"op": "count"},
                                "r": {"op": "ratio", "num": {}, "den": {"char": "a"}},
                            }
                        )
                    ]
                }
            )


if __name__ == "__main__":
    unittest.main()
