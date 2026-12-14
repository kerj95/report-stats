from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from report_stats.models import BrokenReport, ReportRecord, ScanResult

DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _is_valid_date_dir(name: str) -> bool:
    if not DATE_DIR_RE.match(name):
        return False
    try:
        datetime.strptime(name, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _is_valid_iso_utc(value: str) -> bool:
    if not ISO_UTC_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        return True
    except ValueError:
        return False


def _reject_nonstandard_json_constant(value: str) -> None:
    """Сигнализирует о невалидной JSON-константе вроде NaN или Infinity."""
    raise ValueError(f"некорректная константа JSON: {value}")


def _parse_integer_text(value: str) -> int:
    """Преобразует целую десятичную строку без лимита длины int()."""
    sign = -1 if value.startswith("-") else 1
    digits = value[1:] if value[:1] in ("+", "-") else value
    result = 0
    for offset in range(0, len(digits), 9):
        chunk = digits[offset : offset + 9]
        result = result * (10 ** len(chunk)) + int(chunk)
    return sign * result


def _parse_json_integer(value: str) -> int:
    """Преобразует целое JSON-число без лимита Python на длину десятичной строки."""
    return _parse_integer_text(value)


def _load_json_file(file_path: Path) -> Any:
    """Загружает JSON, отклоняя расширения Python к стандарту JSON."""
    return json.loads(
        file_path.read_text(encoding="utf-8"),
        parse_int=_parse_json_integer,
        parse_constant=_reject_nonstandard_json_constant,
    )


def _is_within_root(target: Path, root_resolved: Path) -> bool:
    """Проверяет, находится ли путь target внутри root_resolved (или равен ему)."""
    try:
        target.relative_to(root_resolved)
        return True
    except ValueError:
        return False


def _check_link_safety(entry_path: Path, root_resolved: Path) -> tuple[str, str] | None:
    """
    Проверяет путь (включая симлинки) на выход за пределы root_resolved и на битость.
    Возвращает ('outside-root', reason) или ('unresolved-link', reason), либо None если всё ок.
    """
    try:
        if entry_path.is_symlink():
            raw_target = os.readlink(entry_path)
            candidate = Path(os.path.normpath(entry_path.parent / raw_target))
            parent_resolved = entry_path.parent.resolve(strict=False)
            candidate_from_resolved = Path(os.path.normpath(parent_resolved / raw_target))
            if not _is_within_root(candidate, root_resolved) or not _is_within_root(
                candidate_from_resolved, root_resolved
            ):
                return ("outside-root", f"ссылка '{entry_path.name}' выводит за пределы корня")
    except OSError as exc:
        return ("unresolved-link", f"ошибка чтения ссылки '{entry_path.name}': {exc}")

    try:
        resolved_loose = entry_path.resolve(strict=False)
    except RuntimeError:
        return ("unresolved-link", f"цикл символических ссылок в '{entry_path.name}'")
    except OSError as exc:
        return ("unresolved-link", f"не удалось разрешить путь '{entry_path.name}': {exc}")

    if not _is_within_root(resolved_loose, root_resolved):
        return ("outside-root", f"путь '{entry_path.name}' выводит за пределы корня")

    try:
        entry_path.resolve(strict=True)
    except FileNotFoundError:
        return ("unresolved-link", f"битая ссылка '{entry_path.name}': цель не существует")
    except RuntimeError:
        return ("unresolved-link", f"цикл символических ссылок в '{entry_path.name}'")
    except OSError as exc:
        return ("unresolved-link", f"ошибка доступа к '{entry_path.name}': {exc}")

    return None


def _check_base_target(
    report_dir: Path, base_value: str, root_resolved: Path
) -> tuple[tuple[str, str] | None, Path | None]:
    """
    Проверяет путь `base` из meta.json (проверки 7 и 8 таблицы диагностики).
    Возвращает пару (ошибка | None, канонический путь цели | None).
    """
    candidate = Path(os.path.normpath(report_dir / base_value))
    if not _is_within_root(candidate, root_resolved):
        return ("outside-root", f"base '{base_value}' выводит за пределы корня"), None

    try:
        resolved_loose = candidate.resolve(strict=False)
    except RuntimeError:
        return ("unresolved-link", f"цикл символических ссылок в base '{base_value}'"), None
    except OSError as exc:
        return ("unresolved-link", f"не удалось разрешить base '{base_value}': {exc}"), None

    if not _is_within_root(resolved_loose, root_resolved):
        return ("outside-root", f"base '{base_value}' выводит за пределы корня"), None

    try:
        target = candidate.resolve(strict=True)
    except FileNotFoundError:
        return ("unresolved-link", f"цель base '{base_value}' не существует"), None
    except RuntimeError:
        return ("unresolved-link", f"цикл символических ссылок в base '{base_value}'"), None
    except OSError as exc:
        return ("unresolved-link", f"ошибка доступа к base '{base_value}': {exc}"), None

    return None, target


def _parse_int_file(file_path: Path) -> int | None:
    """Читает файл и проверяет, что в нём записано ровно одно целое число."""
    try:
        content = file_path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not content:
        return None
    if not re.fullmatch(r"[+-]?\d+", content):
        return None
    try:
        return _parse_integer_text(content)
    except ValueError:
        return None


def _validate_meta(data: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Проверяет структуру и типы полей meta.json."""
    if not isinstance(data, dict):
        return None, "meta.json должен быть JSON-объектом"

    required_str_fields = ("created_at", "tool", "tool_version", "note")
    for field_name in required_str_fields:
        if field_name not in data or type(data[field_name]) is not str:
            return None, f"в meta.json отсутствует или имеет неверный тип поле '{field_name}'"

    if not _is_valid_iso_utc(data["created_at"]):
        return None, "поле 'created_at' не соответствует формату YYYY-MM-DDTHH:MM:SSZ"

    if "duration_s" not in data or type(data["duration_s"]) is not int:
        return None, "в meta.json отсутствует или не является целым числом поле 'duration_s'"

    if "base" in data and data["base"] is not None:
        if type(data["base"]) is not str or not data["base"]:
            return None, "поле 'base' в meta.json должно быть непустой строкой"

    return data, None


def _validate_record_data(data: Any) -> tuple[int, str] | None:
    """Проверяет структуру записи из records/*.json. Возвращает (size, code) или None."""
    if not isinstance(data, dict):
        return None
    if "size" not in data or "code" not in data:
        return None
    if type(data["size"]) is not int or type(data["code"]) is not str:
        return None
    return data["size"], data["code"]


def _inspect_report(
    report_dir: Path,
    root_resolved: Path,
    rel_path: str,
    date_str: str,
    place: str,
    executor: int,
    report_name: str,
) -> ReportRecord | BrokenReport:
    """Выполняет полный цикл проверок одного каталога отчёта в строгом порядке приоритета."""

    # --- Проверка 1: missing-structure ---
    numbers_dir = report_dir / "numbers"
    records_dir = report_dir / "records"
    meta_file = report_dir / "meta.json"

    if not numbers_dir.exists() or not records_dir.exists() or not meta_file.exists():
        return BrokenReport(
            code="missing-structure",
            rel_path=rel_path,
            reason="отсутствует numbers/, records/ или meta.json",
        )

    if not numbers_dir.is_dir() or not records_dir.is_dir() or not meta_file.is_file():
        return BrokenReport(
            code="missing-structure",
            rel_path=rel_path,
            reason="numbers и records должны быть каталогами, а meta.json — файлом",
        )

    # --- Проверка 2: extra-entry ---
    expected_root_entries = {"numbers", "records", "meta.json"}
    try:
        actual_entries = {p.name for p in report_dir.iterdir()}
    except OSError as exc:
        return BrokenReport(code="missing-structure", rel_path=rel_path, reason=str(exc))

    extra_root = actual_entries - expected_root_entries
    if extra_root:
        return BrokenReport(
            code="extra-entry",
            rel_path=rel_path,
            reason=f"лишние элементы в корне отчёта: {sorted(extra_root)}",
        )

    # Отложенная ошибка симлинка (приоритеты 7 и 8 ниже проверок содержимого 3-6)
    deferred_link_error: tuple[str, str] | None = None

    def record_link_error(err: tuple[str, str]) -> None:
        nonlocal deferred_link_error
        if deferred_link_error is None:
            deferred_link_error = err
        elif deferred_link_error[0] == "unresolved-link" and err[0] == "outside-root":
            deferred_link_error = err

    for p in (numbers_dir, records_dir, meta_file):
        err = _check_link_safety(p, root_resolved)
        if err is not None:
            record_link_error(err)

    number_files_ok = True

    try:
        num_by_name: dict[str, Path] = {}
        for entry in sorted(numbers_dir.iterdir(), key=lambda item: item.name):
            # Как и в records/, ссылку проверяем у любого элемента numbers/:
            # ТЗ говорит о ссылке в numbers/ вообще, независимо от имени файла.
            if entry.is_symlink():
                err = _check_link_safety(entry, root_resolved)
                if err is not None:
                    record_link_error(err)
            if entry.name in {"total.txt", "count.txt"}:
                num_by_name[entry.name] = entry
    except OSError:
        number_files_ok = False
        num_by_name = {}

    total_file = num_by_name.get("total.txt", numbers_dir / "total.txt")
    count_file = num_by_name.get("count.txt", numbers_dir / "count.txt")

    record_files: list[Path] = []
    records_json_not_file = False
    try:
        for entry in sorted(records_dir.iterdir(), key=lambda item: item.name):
            # Любой элемент records/ может оказаться ссылкой: ТЗ требует проверять
            # выход за корень и разрешимость для ссылок в records/ вообще,
            # не ограничиваясь именами *.json.
            if entry.is_symlink():
                err = _check_link_safety(entry, root_resolved)
                if err is not None:
                    record_link_error(err)
                    continue
            if entry.suffix != ".json":
                continue  # записью является только *.json
            if not entry.is_file():
                records_json_not_file = True
                continue
            record_files.append(entry)
    except OSError:
        records_json_not_file = True

    # --- Проверка 3: bad-json ---
    meta_raw: Any = None
    meta_readable = False
    if _check_link_safety(meta_file, root_resolved) is None:
        try:
            meta_raw = _load_json_file(meta_file)
            meta_readable = True
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return BrokenReport(
                code="bad-json",
                rel_path=rel_path,
                reason=f"ошибка разбора meta.json: {exc}",
            )

    parsed_records: list[tuple[Path, Any]] = []
    for rec_path in record_files:
        try:
            rec_data = _load_json_file(rec_path)
            parsed_records.append((rec_path, rec_data))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return BrokenReport(
                code="bad-json",
                rel_path=rel_path,
                reason=f"ошибка разбора {rec_path.name}: {exc}",
            )


    # --- Проверка 4: bad-number ---
    if not number_files_ok:
        return BrokenReport(
            code="bad-number",
            rel_path=rel_path,
            reason="не удалось прочитать содержимое numbers/",
        )
    if "total.txt" not in num_by_name or "count.txt" not in num_by_name:
        return BrokenReport(
            code="bad-number",
            rel_path=rel_path,
            reason="в numbers/ отсутствует total.txt или count.txt",
        )

    own_total: int | None = None
    own_count: int | None = None
    if _check_link_safety(total_file, root_resolved) is None:
        if not total_file.is_file():
            return BrokenReport(code="bad-number", rel_path=rel_path, reason="total.txt не является файлом")
        own_total = _parse_int_file(total_file)
        if own_total is None:
            return BrokenReport(
                code="bad-number",
                rel_path=rel_path,
                reason="total.txt не содержит корректное целое число",
            )

    if _check_link_safety(count_file, root_resolved) is None:
        if not count_file.is_file():
            return BrokenReport(code="bad-number", rel_path=rel_path, reason="count.txt не является файлом")
        own_count = _parse_int_file(count_file)
        if own_count is None:
            return BrokenReport(
                code="bad-number",
                rel_path=rel_path,
                reason="count.txt не содержит корректное целое число",
            )

    # --- Проверка 5: bad-meta ---
    meta_valid: dict[str, Any] | None = None
    if meta_readable:
        meta_valid, meta_err = _validate_meta(meta_raw)
        if meta_err is not None:
            return BrokenReport(code="bad-meta", rel_path=rel_path, reason=meta_err)

    # --- Проверки 7 и 8 для поля base (откладываются до общего этапа проверки ссылок) ---
    base_value: str | None = None
    base_target: Path | None = None
    if meta_valid is not None and isinstance(meta_valid.get("base"), str):
        base_value = meta_valid["base"]
        assert isinstance(base_value, str)
        base_err, base_target = _check_base_target(report_dir, base_value, root_resolved)
        if base_err is not None:
            record_link_error(base_err)

    # --- Проверка 6: bad-record ---
    if records_json_not_file:
        return BrokenReport(
            code="bad-record",
            rel_path=rel_path,
            reason="в records/ присутствует *.json, не являющийся файлом",
        )

    validated_records: list[tuple[Path, int]] = []
    for rec_path, rec_data in parsed_records:
        validated = _validate_record_data(rec_data)
        if validated is None:
            return BrokenReport(
                code="bad-record",
                rel_path=rel_path,
                reason=f"некорректная структура записи в {rec_path.name}",
            )
        validated_records.append((rec_path, validated[0]))

    # --- Проверки 7 и 8: outside-root и unresolved-link ---
    if deferred_link_error is not None:
        return BrokenReport(
            code=deferred_link_error[0],
            rel_path=rel_path,
            reason=deferred_link_error[1],
        )

    assert meta_valid is not None
    assert own_total is not None
    assert own_count is not None

    # Подсчёт records_files и size_sum с дедупликацией по (st_dev, st_ino)
    seen_inodes: set[tuple[int, int]] = set()
    unique_files_count = 0
    unique_size_sum = 0

    for rec_path, rec_size in validated_records:
        st = rec_path.stat()
        inode_key = (st.st_dev, st.st_ino)
        if inode_key not in seen_inodes:
            seen_inodes.add(inode_key)
            unique_files_count += 1
            unique_size_sum += rec_size

    return ReportRecord(
        rel_path=rel_path,
        abs_path=report_dir,
        date=date_str,
        place=place,
        executor=executor,
        report_name=report_name,
        own_total=own_total,
        own_count=own_count,
        duration_s=meta_valid["duration_s"],
        records_files=unique_files_count,
        size_sum=unique_size_sum,
        created_at=meta_valid["created_at"],
        base=base_value,
        base_target=base_target,
    )


def scan_reports(root_path: str | Path) -> ScanResult:
    """
    Сканирует дерево каталогов <path>/<дата>/<место>/<исполнитель>/<отчёт>
    и возвращает список валидных и битых отчётов.
    """
    root = Path(root_path)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Каталог отчётов не найден: {root}")

    # Все проверки путей выполняются по абсолютному каноническому корню,
    # чтобы относительный аргумент <path> не давал ложных outside-root.
    root_resolved = root.resolve()
    result = ScanResult()

    # Уровень 1: <дата YYYY-MM-DD>
    for date_entry in sorted(root_resolved.iterdir(), key=lambda p: p.name):
        if date_entry.name.startswith(".") or not date_entry.is_dir():
            continue
        if not _is_valid_date_dir(date_entry.name):
            continue

        # Уровень 2: <место str>
        for place_entry in sorted(date_entry.iterdir(), key=lambda p: p.name):
            if place_entry.name.startswith(".") or not place_entry.is_dir():
                continue

            # Уровень 3: <исполнитель int>
            for exec_entry in sorted(place_entry.iterdir(), key=lambda p: p.name):
                if exec_entry.name.startswith(".") or not exec_entry.is_dir():
                    continue
                if not re.fullmatch(r"[+-]?[0-9]+", exec_entry.name):
                    continue
                try:
                    executor_id = int(exec_entry.name)
                except ValueError:
                    # страховка от лимита Python на длину десятичной строки в int()
                    continue

                # Уровень 4: <отчёт str>
                for report_entry in sorted(exec_entry.iterdir(), key=lambda p: p.name):
                    if report_entry.name.startswith(".") or not report_entry.is_dir():
                        continue

                    rel_path = (
                        f"{date_entry.name}/{place_entry.name}/"
                        f"{exec_entry.name}/{report_entry.name}"
                    )
                    outcome = _inspect_report(
                        report_dir=report_entry,
                        root_resolved=root_resolved,
                        rel_path=rel_path,
                        date_str=date_entry.name,
                        place=place_entry.name,
                        executor=executor_id,
                        report_name=report_entry.name,
                    )
                    if isinstance(outcome, ReportRecord):
                        result.valid_reports.append(outcome)
                    else:
                        result.broken_reports.append(outcome)
                    result.report_index[report_entry.resolve()] = outcome

    return result
