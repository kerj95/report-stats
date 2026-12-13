from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Literal


GroupByField = Literal["place", "executor", "week", "root_place", "root_week"]
OpType = Literal["count", "sum", "p90", "max", "ratio", "char"]


@dataclass(frozen=True)
class Operand:
    """Операнд выражения: ссылка на поле отчёта или на другую характеристику."""

    report: str | None = None
    """Имя величины из отчёта (например, 'own_total', 'duration_s')."""

    char: str | None = None
    """Имя другой характеристики из текущей секции (используется на Этапе 2)."""


@dataclass(frozen=True)
class CharacteristicExpr:
    """Выражение для расчёта одной характеристики в разделе."""

    op: OpType
    """Тип агрегирующей операции ('count', 'sum', 'p90', 'max', 'ratio', 'char')."""

    of: Operand | None = None
    """Операнд для унарных операций ('sum', 'p90', 'max')."""

    num: Operand | None = None
    """Операнд-числитель для операции 'ratio'."""

    den: Operand | None = None
    """Операнд-знаменатель для операции 'ratio'."""

    name: str | None = None
    """Имя целевой характеристики для операции 'char' (Этап 2)."""


@dataclass(frozen=True)
class WhereClause:
    """Условие фильтрации отчётов в разделе (строго field > gt)."""

    field: str
    """Имя проверяемой числовой величины отчёта."""

    gt: int | float | Decimal
    """Пороговое значение, которое величина должна строго превышать."""


@dataclass(frozen=True)
class SectionSpec:
    """Спецификация одного раздела сводки."""

    name: str
    """Заголовок раздела, выводимый в квадратных скобках [<name>]."""

    group_by: GroupByField
    """Признак группировки отчётов ('place', 'executor', а на Этапе 2 — 'week', 'root_place', 'root_week')."""

    where: WhereClause | None
    """Фильтр отчётов перед группировкой; None означает отсутствие фильтрации."""

    characteristics: dict[str, CharacteristicExpr]
    """Словарь вычисляемых характеристик с сохранением порядка вставки ключей."""


@dataclass(frozen=True)
class Spec:
    """Корневая модель спецификации (spec.json)."""

    sections: list[SectionSpec]
    """Упорядоченный список разделов для расчёта и вывода."""


@dataclass
class ReportRecord:
    """Валидный отчёт, прошедший все проверки сканера."""

    rel_path: str
    """Относительный POSIX-путь к каталогу отчёта от корня <path>."""

    abs_path: Path
    """Абсолютный путь к каталогу отчёта в файловой системе."""

    date: str
    """Дата каталога уровня <дата> в формате YYYY-MM-DD."""

    place: str
    """Идентификатор места генерации из структуры каталогов."""

    executor: int
    """Числовой идентификатор исполнителя из структуры каталогов."""

    report_name: str
    """Имя каталога самого отчёта."""

    own_total: int
    """Собственное целое число из файла numbers/total.txt."""

    own_count: int
    """Собственное целое число из файла numbers/count.txt."""

    duration_s: int
    """Длительность выполнения в секундах из meta.json."""

    records_files: int
    """Количество уникальных файлов в records/ с учётом дедупликации симлинков."""

    size_sum: int
    """Сумма полей 'size' по уникальным файлам в records/."""

    created_at: str
    """Метка времени создания отчёта из meta.json (YYYY-MM-DDTHH:MM:SSZ, UTC)."""

    base: str | None = None
    """Относительный путь к базовому отчёту сессии из meta.json (если задан)."""

    # --- Поля Этапа 2 (вычисляются в resolver.py, на Этапе 1 остаются None) ---

    total: int | None = None
    """Кумулятивный total по всей цепочке сессии от корневого отчёта до текущего."""

    count: int | None = None
    """Кумулятивный count по всей цепочке сессии от корневого отчёта до текущего."""

    chain_depth: int | None = None
    """Длина цепочки сессии (количество отчётов от корня до текущего включительно)."""

    share: Decimal | None = None
    """Доля own_total / total (None, если total == 0, при выводе заменяется на '-')."""

    week: str | None = None
    """ISO-неделя собственного created_at в формате YYYY-Www (UTC)."""

    root_place: str | None = None
    """Значение place корневого отчёта, открывшего сессию."""

    root_week: str | None = None
    """ISO-неделя created_at корневого отчёта, открывшего сессию."""


@dataclass(frozen=True)
class BrokenReport:
    """Информация о битом отчёте для диагностики в stderr."""

    code: str
    """Код ошибки из фиксированной таблицы диагностики (например, 'bad-json')."""

    rel_path: str
    """Относительный POSIX-путь к каталогу отчёта от корня <path>."""

    reason: str
    """Человекочитаемое пояснение причины ошибки."""


@dataclass
class ScanResult:
    """Результат полного сканирования корневого каталога отчётов."""

    valid_reports: list[ReportRecord] = field(default_factory=list)
    """Список отчётов, успешно прошедших проверки."""

    broken_reports: list[BrokenReport] = field(default_factory=list)
    """Список отчётов, отбракованных с диагностическим кодом."""
