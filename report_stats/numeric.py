from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext

SIX_PLACES = Decimal("0.000001")


def format_int(value: int) -> str:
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


def digit_count(value: int | Decimal) -> int:
    """Возвращает число десятичных разрядов значения без преобразования int в str."""
    if isinstance(value, Decimal):
        return len(value.as_tuple().digits)
    return max(1, len(format_int(abs(value))))


def format_decimal_6(value: Decimal) -> str:
    """Округляет Decimal до 6 знаков после точки методом ROUND_HALF_UP."""
    with localcontext() as context:
        context.prec = max(28, len(value.as_tuple().digits) + max(0, value.adjusted()) + 8)
        return str(value.quantize(SIX_PLACES, rounding=ROUND_HALF_UP))


def format_numeric(value: int | Decimal) -> str:
    """Форматирует числовую величину: целые как есть, дробные — с 6 знаками."""
    if type(value) is int:
        return format_int(value)
    assert isinstance(value, Decimal)
    return format_decimal_6(value)


def sum_numeric(values: list[int | Decimal]) -> int | Decimal:
    """Суммирует целые без потери точности, а дробные — в контексте достаточной ширины."""
    if all(type(value) is int for value in values):
        return sum(values)
    with localcontext() as context:
        context.prec = max([28, *(digit_count(abs(value)) for value in values)]) + len(
            str(len(values))
        ) + 8
        return sum((Decimal(value) for value in values), Decimal(0))


def divide(numerator: int | Decimal, denominator: int | Decimal) -> Decimal | None:
    """
    Делит numerator на denominator без округления результата.
    Возвращает None при нулевом знаменателе (величина не определена).
    Округление ROUND_HALF_UP до 6 знаков выполняется только при печати,
    поэтому промежуточные величины (share, значения характеристик) не теряют точность.
    """
    if denominator == 0:
        return None
    with localcontext() as context:
        context.prec = max(28, digit_count(numerator), digit_count(denominator)) + 16
        return Decimal(numerator) / Decimal(denominator)


def format_value(value: int | Decimal | None) -> str:
    """Форматирует величину для печати: None — как '-', целые без точки, дробные с 6 знаками."""
    if value is None:
        return "-"
    return format_numeric(value)
