from __future__ import annotations

import json
import math
from decimal import Decimal
from pathlib import Path
from typing import Any

from report_stats.models import (
    CharacteristicExpr,
    Operand,
    SectionSpec,
    Spec,
    WhereClause,
)

GROUP_BY_FIELDS = frozenset({"place", "executor", "week", "root_place", "root_week"})

REPORT_FIELDS = frozenset(
    {
        "own_total",
        "own_count",
        "duration_s",
        "records_files",
        "size_sum",
        "place",
        "executor",
        "total",
        "count",
        "chain_depth",
        "share",
        "week",
        "root_place",
        "root_week",
    }
)

STRING_REPORT_FIELDS = frozenset({"place", "week", "root_place", "root_week"})

UNARY_OPS = frozenset({"sum", "p90", "max"})


class SpecError(Exception):
    """Ошибка чтения или валидации файла спецификации spec.json."""


def _is_number(value: Any) -> bool:
    """Проверяет конечное число JSON, строго исключая bool."""
    if type(value) is int:
        return True
    if isinstance(value, Decimal):
        return value.is_finite()
    return type(value) is float and math.isfinite(value)


def _reject_nonstandard_constant(value: str) -> None:
    """Отклоняет NaN и Infinity, которые json.loads принимает по умолчанию."""
    raise SpecError(f"некорректная константа JSON: {value}")


def _check_exact_keys(obj: dict[str, Any], expected: set[str], context: str) -> None:
    """Проверяет точное совпадение набора ключей словаря без лишних и пропущенных."""
    actual = set(obj.keys())
    missing = expected - actual
    if missing:
        raise SpecError(f"{context}: отсутствуют обязательные ключи: {sorted(missing)}")
    extra = actual - expected
    if extra:
        raise SpecError(f"{context}: обнаружены лишние ключи: {sorted(extra)}")


def _parse_report_field(value: Any, context: str) -> str:
    """Проверяет имя величины отчёта и возвращает его."""
    if type(value) is not str:
        raise SpecError(f"{context}: ожидалась строка с именем величины отчёта")
    if value not in REPORT_FIELDS:
        raise SpecError(f"{context}: недопустимая величина отчёта '{value}'")
    return value


def _parse_numeric_field(value: Any, context: str) -> str:
    """Проверяет, что величина отчёта числовая и пригодна для агрегации."""
    field_name = _parse_report_field(value, context)
    if field_name in STRING_REPORT_FIELDS:
        raise SpecError(f"{context}: величина '{field_name}' имеет строковое значение")
    return field_name


def _parse_report_operand(raw: Any, context: str) -> Operand:
    """Разбирает операнд вида {'report': '<field>'} для sum, p90, max и ratio."""
    if not isinstance(raw, dict):
        raise SpecError(f"{context}: операнд должен быть JSON-объектом")
    _check_exact_keys(raw, {"report"}, context)
    return Operand(report=_parse_numeric_field(raw["report"], f"{context}.report"))


def _parse_ratio_operand(raw: Any, context: str) -> Operand:
    """Разбирает операнд ratio: {'report': '<field>'} либо {'char': '<name>'}."""
    if not isinstance(raw, dict):
        raise SpecError(f"{context}: операнд должен быть JSON-объектом")

    keys = set(raw.keys())
    if keys == {"report"}:
        return Operand(report=_parse_numeric_field(raw["report"], f"{context}.report"))
    if keys == {"char"}:
        name = raw["char"]
        if type(name) is not str:
            raise SpecError(f"{context}.char: ожидалась строка с именем характеристики")
        return Operand(char=name)
    if not keys:
        raise SpecError(f"{context}: операнд не может быть пустым объектом")
    raise SpecError(
        f"{context}: операнд должен содержать ровно один ключ 'report' или 'char'"
    )


def _parse_where(raw: Any, context: str) -> WhereClause | None:
    """Разбирает поле 'where' секции."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SpecError(f"{context}: ожидался null или JSON-объект")

    _check_exact_keys(raw, {"field", "gt"}, context)

    field_name = _parse_report_field(raw["field"], f"{context}.field")
    if field_name in STRING_REPORT_FIELDS:
        raise SpecError(
            f"{context}.field: величина '{field_name}' имеет строковое значение "
            "и не может сравниваться с числом"
        )

    gt_val = raw["gt"]
    if not _is_number(gt_val):
        raise SpecError(f"{context}.gt: ожидалось конечное число (не bool)")

    return WhereClause(field=field_name, gt=gt_val)


def _parse_expression(raw: Any, context: str) -> CharacteristicExpr:
    """Разбирает выражение одной характеристики."""
    if not isinstance(raw, dict):
        raise SpecError(f"{context}: выражение характеристики должно быть JSON-объектом")
    if "op" not in raw:
        raise SpecError(f"{context}: отсутствует обязательный ключ 'op'")

    op = raw["op"]
    if type(op) is not str:
        raise SpecError(f"{context}.op: ожидалась строка")

    if op == "count":
        _check_exact_keys(raw, {"op"}, context)
        return CharacteristicExpr(op="count")

    if op in UNARY_OPS:
        _check_exact_keys(raw, {"op", "of"}, context)
        operand = _parse_report_operand(raw["of"], f"{context}.of")
        return CharacteristicExpr(op=op, of=operand)  # type: ignore[arg-type]

    if op == "ratio":
        _check_exact_keys(raw, {"op", "num", "den"}, context)
        num_op = _parse_ratio_operand(raw["num"], f"{context}.num")
        den_op = _parse_ratio_operand(raw["den"], f"{context}.den")
        return CharacteristicExpr(op="ratio", num=num_op, den=den_op)

    if op == "char":
        _check_exact_keys(raw, {"op", "name"}, context)
        name = raw["name"]
        if type(name) is not str:
            raise SpecError(f"{context}.name: ожидалась строка с именем характеристики")
        return CharacteristicExpr(op="char", name=name)

    raise SpecError(f"{context}.op: недопустимая операция '{op}'")


def characteristic_dependencies(expr: CharacteristicExpr) -> list[str]:
    """Возвращает имена характеристик, от которых зависит выражение."""
    dependencies: list[str] = []
    if expr.op == "char" and expr.name is not None:
        dependencies.append(expr.name)
    if expr.op == "ratio":
        for operand in (expr.num, expr.den):
            if operand is not None and operand.char is not None:
                dependencies.append(operand.char)
    return dependencies


def characteristic_order(characteristics: dict[str, CharacteristicExpr]) -> list[str]:
    """
    Возвращает топологический порядок характеристик раздела.
    Проверяет разрешимость ссылок `char` и отсутствие циклов между характеристиками.
    """
    resolved: set[str] = set()
    order: list[str] = []
    pending = list(characteristics)

    while pending:
        progressed = False
        remaining: list[str] = []
        for name in pending:
            dependencies = characteristic_dependencies(characteristics[name])
            for dependency in dependencies:
                if dependency not in characteristics:
                    raise SpecError(
                        f"характеристика '{name}' ссылается на неизвестную "
                        f"характеристику '{dependency}'"
                    )
            if all(dependency in resolved for dependency in dependencies):
                order.append(name)
                resolved.add(name)
                progressed = True
            else:
                remaining.append(name)
        if not progressed:
            raise SpecError(
                "характеристики образуют цикл ссылок: "
                + ", ".join(f"'{name}'" for name in sorted(remaining))
            )
        pending = remaining

    return order


def _parse_section(raw: Any, index: int) -> SectionSpec:
    """Разбирает и валидирует одну секцию из массива sections."""
    context = f"sections[{index}]"
    if not isinstance(raw, dict):
        raise SpecError(f"{context}: секция должна быть JSON-объектом")

    _check_exact_keys(raw, {"name", "group_by", "where", "characteristics"}, context)

    name = raw["name"]
    if type(name) is not str:
        raise SpecError(f"{context}.name: ожидалась строка")

    group_by = raw["group_by"]
    if type(group_by) is not str:
        raise SpecError(f"{context}.group_by: ожидалась строка")
    if group_by not in GROUP_BY_FIELDS:
        raise SpecError(f"{context}.group_by: недопустимый признак '{group_by}'")

    where_clause = _parse_where(raw["where"], f"{context}.where")

    raw_chars = raw["characteristics"]
    if not isinstance(raw_chars, dict):
        raise SpecError(f"{context}.characteristics: ожидался JSON-объект")

    characteristics: dict[str, CharacteristicExpr] = {}
    for char_name, char_expr_raw in raw_chars.items():
        if type(char_name) is not str:
            raise SpecError(
                f"{context}.characteristics: имя характеристики должно быть строкой"
            )
        characteristics[char_name] = _parse_expression(
            char_expr_raw, f"{context}.characteristics.{char_name}"
        )

    characteristic_order(characteristics)

    return SectionSpec(
        name=name,
        group_by=group_by,  # type: ignore[arg-type]
        where=where_clause,
        characteristics=characteristics,
    )


def parse_spec_file(spec_path: str | Path) -> Spec:
    """Читает и валидирует файл спецификации spec.json."""
    path = Path(spec_path)
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecError(f"не удалось прочитать файл спецификации: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise SpecError(f"некорректная кодировка UTF-8: {exc}") from exc

    try:
        data = json.loads(
            raw_text,
            parse_int=Decimal,
            parse_float=Decimal,
            parse_constant=_reject_nonstandard_constant,
        )
    except json.JSONDecodeError as exc:
        raise SpecError(f"синтаксическая ошибка JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise SpecError("корень спецификации должен быть JSON-объектом")

    _check_exact_keys(data, {"sections"}, "корень")

    raw_sections = data["sections"]
    if not isinstance(raw_sections, list):
        raise SpecError("поле 'sections' должно быть списком")

    sections = [_parse_section(item, idx) for idx, item in enumerate(raw_sections)]
    return Spec(sections=sections)
