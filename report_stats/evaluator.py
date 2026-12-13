from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

from report_stats.models import (
    CharacteristicExpr,
    ReportRecord,
    SectionSpec,
    Spec,
)

SIX_PLACES = Decimal("0.000001")


def _format_int(value: int) -> str:
    """Форматирует int без системного лимита на длину десятичного представления."""
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    remaining = abs(value)
    chunks: list[int] = []
    while remaining:
        remaining, chunk = divmod(remaining, 1_000_000_000)
        chunks.append(chunk)
    return sign + str(chunks[-1]) + "".join(f"{chunk:09d}" for chunk in reversed(chunks[:-1]))


def _format_integer(value: int) -> str:
    return _format_int(value)


@dataclass(frozen=True)
class GroupRow:
    """Одна вычисленная строка группы внутри раздела."""

    key: str | int
    values: list[str]


@dataclass(frozen=True)
class EvaluatedSection:
    """Результат вычисления одного раздела сводки."""

    name: str
    rows: list[GroupRow]


def _format_decimal_6(value: Decimal) -> str:
    """Округляет Decimal до 6 знаков после точки методом ROUND_HALF_UP."""
    with localcontext() as context:
        context.prec = max(28, len(value.as_tuple().digits) + max(0, value.adjusted()) + 8)
        return str(value.quantize(SIX_PLACES, rounding=ROUND_HALF_UP))


def _format_number(value: int | Decimal) -> str:
    if type(value) is int:
        return _format_integer(value)
    assert isinstance(value, Decimal)
    return _format_decimal_6(value)


def _get_numeric_field(report: ReportRecord, field_name: str) -> int | Decimal | None:
    """Извлекает значение поля из отчёта для фильтрации и агрегации."""
    val = getattr(report, field_name, None)
    if isinstance(val, (int, Decimal)) and type(val) is not bool:
        return val
    return None


def _eval_characteristic(
    expr: CharacteristicExpr,
    reports: list[ReportRecord],
) -> str:
    """Вычисляет одно выражение характеристики для непустой группы отчётов."""
    if expr.op == "count":
        return str(len(reports))

    if expr.op in ("sum", "p90", "max"):
        assert expr.of is not None and expr.of.report is not None
        field_name = expr.of.report
        vals = [
            v
            for r in reports
            if (v := _get_numeric_field(r, field_name)) is not None
        ]
        if not vals:
            return "-"

        if expr.op == "sum":
            result = sum(vals)
            return _format_integer(result) if type(result) is int else str(result)

        if expr.op == "max":
            result = max(vals)
            return _format_integer(result) if type(result) is int else str(result)

        # p90: ceil(0.9 * N)-й по возрастанию элемент (индекс ceil(0.9 * N) - 1)
        sorted_vals = sorted(vals)
        idx = math.ceil(0.9 * len(sorted_vals)) - 1
        chosen = sorted_vals[idx]
        return _format_number(chosen)

    if expr.op == "ratio":
        assert expr.num is not None and expr.num.report is not None
        assert expr.den is not None and expr.den.report is not None
        num_field = expr.num.report
        den_field = expr.den.report

        num_vals = [
            v
            for r in reports
            if (v := _get_numeric_field(r, num_field)) is not None
        ]
        den_vals = [
            v
            for r in reports
            if (v := _get_numeric_field(r, den_field)) is not None
        ]

        sum_num = sum(num_vals)
        sum_den = sum(den_vals)

        if sum_den == 0:
            return "-"
        assert type(sum_num) is int and type(sum_den) is int
        with localcontext() as context:
            context.prec = max(
                28,
                len(_format_int(abs(sum_num))),
                len(_format_int(abs(sum_den))),
            ) + 16
            return _format_decimal_6(Decimal(sum_num) / Decimal(sum_den))

    raise ValueError(f"Неподдерживаемая операция: {expr.op}")


def evaluate_section(
    section: SectionSpec,
    valid_reports: list[ReportRecord],
) -> EvaluatedSection | None:
    """
    Фильтрует отчёты по section.where, группирует по section.group_by
    и вычисляет все характеристики в порядке их объявления.
    Возвращает None, если после фильтрации не осталось ни одного отчёта.
    """
    if section.where is not None:
        filtered: list[ReportRecord] = []
        threshold = Decimal(str(section.where.gt))
        for rep in valid_reports:
            val = _get_numeric_field(rep, section.where.field)
            if val is not None and Decimal(val) > threshold:
                filtered.append(rep)
    else:
        filtered = list(valid_reports)

    if not filtered:
        return None

    groups: dict[str | int, list[ReportRecord]] = defaultdict(list)
    for rep in filtered:
        group_key = getattr(rep, section.group_by)
        groups[group_key].append(rep)

    rows: list[GroupRow] = []
    # Ключи сортируются по возрастанию (int для executor, str для place)
    for key in sorted(groups.keys()):  # type: ignore[type-var]
        group_reports = groups[key]
        values = [
            _eval_characteristic(expr, group_reports)
            for expr in section.characteristics.values()
        ]
        rows.append(GroupRow(key=key, values=values))

    return EvaluatedSection(name=section.name, rows=rows)


def evaluate_spec(
    spec: Spec,
    valid_reports: list[ReportRecord],
) -> list[EvaluatedSection]:
    """Вычисляет все непустые разделы спецификации."""
    results: list[EvaluatedSection] = []
    for section in spec.sections:
        evaluated = evaluate_section(section, valid_reports)
        if evaluated is not None:
            results.append(evaluated)
    return results
