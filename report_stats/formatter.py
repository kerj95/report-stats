from __future__ import annotations

from report_stats.evaluator import EvaluatedSection
from report_stats.models import BrokenReport


def format_stdout(sections: list[EvaluatedSection]) -> str:
    """
    Форматирует сводку по непустым разделам для вывода в stdout.
    Если разделов нет, возвращает пустую строку.
    """
    if not sections:
        return ""

    lines: list[str] = []
    for section in sections:
        lines.append(f"[{section.name}]")
        for row in section.rows:
            row_parts = [str(row.key), *row.values]
            lines.append(" ".join(row_parts))

    return "\n".join(lines) + "\n"


def format_stderr(broken_reports: list[BrokenReport]) -> str:
    """
    Форматирует диагностику битых отчётов для вывода в stderr.
    Строки отсортированы по возрастанию относительного пути отчёта,
    в конце всегда печатается 'broken: <N>'.
    """
    sorted_broken = sorted(broken_reports, key=lambda b: b.rel_path)
    lines = [
        f"{item.code}: {item.rel_path}: {item.reason}"
        for item in sorted_broken
    ]
    lines.append(f"broken: {len(sorted_broken)}")
    return "\n".join(lines) + "\n"
