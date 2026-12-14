from __future__ import annotations

import sys
from pathlib import Path

from report_stats.evaluator import evaluate_spec
from report_stats.formatter import format_stderr, format_stdout
from report_stats.resolver import resolve_sessions
from report_stats.scanner import scan_reports
from report_stats.spec_parser import SpecError, parse_spec_file


def main(argv: list[str] | None = None) -> int:
    """Точка входа CLI для утилиты report-stats."""
    args = sys.argv[1:] if argv is None else argv

    if len(args) != 2:
        sys.stderr.write("Использование: report-stats <path> <spec.json>\n")
        return 2

    root_path_str, spec_path_str = args[0], args[1]

    try:
        spec = parse_spec_file(spec_path_str)
    except SpecError as exc:
        sys.stderr.write(f"bad-spec: {spec_path_str}: {exc}\n")
        return 2

    root_path = Path(root_path_str)
    if not root_path.exists() or not root_path.is_dir():
        sys.stderr.write(f"Каталог отчётов не найден: {root_path_str}\n")
        return 2

    scan_result = scan_reports(root_path)
    resolution = resolve_sessions(scan_result)
    evaluated_sections = evaluate_spec(spec, resolution.valid_reports)

    stdout_text = format_stdout(evaluated_sections)
    stderr_text = format_stderr(resolution.broken_reports)

    if stdout_text:
        sys.stdout.write(stdout_text)
    sys.stderr.write(stderr_text)

    return 1 if resolution.broken_reports else 0
