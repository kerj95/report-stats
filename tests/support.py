"""Общие конструкторы тестовых данных для наборов тестов Этапа 1 и Этапа 2."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from report_stats.models import Spec
from report_stats.spec_parser import parse_spec_file


def create_report(
    root: Path,
    rel_dir: str,
    *,
    total: int = 10,
    count: int = 1,
    duration_s: int = 5,
    created_at: str = "2025-01-15T10:00:00Z",
    sizes: tuple[int, ...] = (10,),
    base: str | None = None,
) -> Path:
    """Создаёт каталог отчёта заданной структуры и возвращает его путь."""
    report_dir = root / rel_dir
    (report_dir / "numbers").mkdir(parents=True, exist_ok=True)
    (report_dir / "records").mkdir(parents=True, exist_ok=True)
    (report_dir / "numbers" / "total.txt").write_text(f"{total}\n", encoding="utf-8")
    (report_dir / "numbers" / "count.txt").write_text(f"{count}\n", encoding="utf-8")

    meta = {
        "created_at": created_at,
        "duration_s": duration_s,
        "tool": "test",
        "tool_version": "1.0",
        "note": "note",
    }
    if base is not None:
        meta["base"] = base
    (report_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    for index, size in enumerate(sizes):
        (report_dir / "records" / f"r{index}.json").write_text(
            json.dumps({"size": size, "code": "OK"}), encoding="utf-8"
        )
    return report_dir


def base_link(report_dir: Path, target_dir: Path) -> str:
    """Относительный путь от каталога отчёта к каталогу базового отчёта."""
    return os.path.relpath(target_dir, report_dir)


def parse_spec_file_from_dict(sections: list[dict]) -> Spec:
    """Разбирает спецификацию, заданную списком разделов, через боевой парсер."""
    with tempfile.TemporaryDirectory() as tmpdir:
        spec_file = Path(tmpdir) / "spec.json"
        spec_file.write_text(json.dumps({"sections": sections}), encoding="utf-8")
        return parse_spec_file(spec_file)


def parse_spec_text(text: str) -> Spec:
    """Разбирает спецификацию из сырого JSON-текста через боевой парсер."""
    with tempfile.TemporaryDirectory() as tmpdir:
        spec_file = Path(tmpdir) / "spec.json"
        spec_file.write_text(text, encoding="utf-8")
        return parse_spec_file(spec_file)
