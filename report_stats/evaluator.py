from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from report_stats.models import (
    CharacteristicExpr,
    Operand,
    ReportRecord,
    SectionSpec,
    Spec,
)
from report_stats.numeric import (
    divide,
    format_value,
    sum_numeric,
)
from report_stats.spec_parser import characteristic_order

NumericValue = int | Decimal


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


def _numeric_values(reports: list[ReportRecord], field_name: str) -> list[NumericValue]:
    """Собирает числовые значения величины отчёта, пропуская неопределённые ('-')."""
    values: list[NumericValue] = []
    for report in reports:
        value = getattr(report, field_name, None)
        if type(value) is bool:
            continue
        if isinstance(value, (int, Decimal)):
            values.append(value)
    return values


def _operand_sum(
    operand: Operand | None,
    reports: list[ReportRecord],
    computed: dict[str, NumericValue | None],
) -> NumericValue | None:
    """
    Считает операнд ratio: сумму величины отчёта по группе либо значение
    характеристики раздела. None означает неопределённую величину ('-').
    """
    assert operand is not None
    if operand.char is not None:
        return computed.get(operand.char)

    assert operand.report is not None
    values = _numeric_values(reports, operand.report)
    if not values:
        return 0
    return sum_numeric(values)


def _eval_expression(
    expr: CharacteristicExpr,
    reports: list[ReportRecord],
    computed: dict[str, NumericValue | None],
) -> NumericValue | None:
    """
    Вычисляет одно выражение характеристики для непустой группы отчётов.
    Возвращает точное значение (int/Decimal) или None для неопределённой величины;
    округление до 6 знаков выполняется только при печати.
    """
    if expr.op == "count":
        return len(reports)

    if expr.op == "char":
        assert expr.name is not None
        return computed.get(expr.name)

    if expr.op in ("sum", "p90", "max"):
        assert expr.of is not None and expr.of.report is not None
        values = _numeric_values(reports, expr.of.report)
        if not values:
            return None

        if expr.op == "sum":
            return sum_numeric(values)

        if expr.op == "max":
            return max(values)

        # p90: ceil(0.9 * N)-й по возрастанию элемент (индекс ceil(0.9 * N) - 1)
        ordered = sorted(values)
        index = math.ceil(0.9 * len(ordered)) - 1
        return ordered[index]

    if expr.op == "ratio":
        numerator = _operand_sum(expr.num, reports, computed)
        denominator = _operand_sum(expr.den, reports, computed)
        if numerator is None or denominator is None:
            return None
        return divide(numerator, denominator)

    raise ValueError(f"Неподдерживаемая операция: {expr.op}")


def _evaluate_characteristics(
    section: SectionSpec,
    reports: list[ReportRecord],
) -> list[str]:
    """
    Вычисляет характеристики группы в топологическом порядке зависимостей,
    а возвращает их значения в порядке перечисления в спецификации.
    """
    computed: dict[str, NumericValue | None] = {}
    for name in characteristic_order(section.characteristics):
        computed[name] = _eval_expression(section.characteristics[name], reports, computed)
    return [format_value(computed[name]) for name in section.characteristics]


def _matches_where(
    report: ReportRecord,
    where_field: str | None,
    threshold: Decimal | None,
) -> bool:
    """Проверяет условие where: строго больше порога; неопределённое значение не проходит."""
    if where_field is None or threshold is None:
        return True
    value = getattr(report, where_field, None)
    if type(value) is bool or not isinstance(value, (int, Decimal)):
        return False
    return Decimal(value) > threshold


def evaluate_section(
    section: SectionSpec,
    valid_reports: list[ReportRecord],
) -> EvaluatedSection | None:
    """
    Фильтрует отчёты по section.where, группирует по section.group_by
    и вычисляет все характеристики в порядке их объявления.
    Возвращает None, если после фильтрации не осталось ни одного отчёта.
    """
    where_field = section.where.field if section.where is not None else None
    threshold = (
        Decimal(str(section.where.gt)) if section.where is not None else None
    )
    filtered = [
        report for report in valid_reports if _matches_where(report, where_field, threshold)
    ]
    if not filtered:
        return None

    groups: dict[str | int, list[ReportRecord]] = defaultdict(list)
    for report in filtered:
        groups[getattr(report, section.group_by)].append(report)

    rows: list[GroupRow] = []
    # Ключи сортируются по возрастанию (int для executor, str для остальных признаков)
    for key in sorted(groups.keys()):  # type: ignore[type-var]
        rows.append(GroupRow(key=key, values=_evaluate_characteristics(section, groups[key])))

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
