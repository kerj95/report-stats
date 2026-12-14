from __future__ import annotations

from datetime import datetime
from pathlib import Path

from report_stats.models import (
    BrokenReport,
    ReportRecord,
    ResolutionResult,
    ScanResult,
)
from report_stats.numeric import divide

ROOT = "root"
PARENT = "parent"
OK = "ok"
BAD_BASE = "bad-base"
BASE_CYCLE = "base-cycle"
BROKEN_BASE = "broken-base"

_REASONS = {
    BAD_BASE: "по base лежит не отчёт каталога: нет каталога или meta.json",
    BASE_CYCLE: "цепочка base образует цикл",
    BROKEN_BASE: "база сессии битая",
}


def iso_week(created_at: str) -> str:
    """Возвращает ISO-неделю метки created_at (UTC) в формате YYYY-Www."""
    moment = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%SZ")
    calendar = moment.isocalendar()
    return f"{calendar.year}-W{calendar.week:02d}"


def _classify_base(
    report: ReportRecord,
    index: dict[Path, ReportRecord | BrokenReport],
) -> tuple[str, Path | None]:
    """
    Определяет положение отчёта в графе сессий без учёта циклов.

    Возвращает пару (статус, путь предка): статус 'root' — у отчёта нет base,
    'parent' — предок валиден и путь предка передан вторым элементом,
    'bad-base'/'broken-base' — цепочка обрывается на этом отчёте.
    """
    if report.base is None:
        return ROOT, None

    target = report.base_target
    if target is None:
        return BAD_BASE, None
    if not target.is_dir() or not (target / "meta.json").exists():
        return BAD_BASE, None

    entry = index.get(target)
    if entry is None:
        return BAD_BASE, None
    if isinstance(entry, BrokenReport):
        return BROKEN_BASE, None
    return PARENT, target


def _resolve_statuses(
    own: dict[Path, str],
    edges: dict[Path, Path],
) -> dict[Path, str]:
    """
    Разрешает статус каждого отчёта с учётом циклов и транзитивной битости базы.

    Отчёты, входящие в цикл, получают 'base-cycle'; отчёты, чья цепочка упирается
    в битого предка или в цикл, — 'broken-base'.
    """
    final: dict[Path, str] = {}

    for start in own:
        if start in final:
            continue

        path: list[Path] = []
        position: dict[Path, int] = {}
        current = start
        cycle_start: int | None = None

        while True:
            if current in final:
                break
            if current in position:
                cycle_start = position[current]
                break

            position[current] = len(path)
            path.append(current)

            kind = own[current]
            if kind != PARENT:
                final[current] = OK if kind == ROOT else kind
                path.pop()
                break

            current = edges[current]

        if cycle_start is not None:
            for node in path[cycle_start:]:
                final[node] = BASE_CYCLE
            for node in path[:cycle_start]:
                final[node] = BROKEN_BASE
            continue

        for node in reversed(path):
            final[node] = OK if final[edges[node]] == OK else BROKEN_BASE

    return final


def _chain_values(
    reports: dict[Path, ReportRecord],
    own: dict[Path, str],
    edges: dict[Path, Path],
    status: dict[Path, str],
) -> dict[Path, tuple[int, int, int, str, str]]:
    """
    Вычисляет цепочные величины (total, count, chain_depth, root_place, root_week)
    для отчётов со статусом 'ok' проходом от корня сессии к потомкам.
    """
    chain: dict[Path, tuple[int, int, int, str, str]] = {}

    for start in reports:
        if status[start] != OK or start in chain:
            continue

        pending: list[Path] = []
        current = start
        while current not in chain:
            if own[current] == ROOT:
                root = reports[current]
                chain[current] = (
                    root.own_total,
                    root.own_count,
                    1,
                    root.place,
                    iso_week(root.created_at),
                )
                break
            pending.append(current)
            current = edges[current]

        for node in reversed(pending):
            parent = chain[edges[node]]
            report = reports[node]
            chain[node] = (
                parent[0] + report.own_total,
                parent[1] + report.own_count,
                parent[2] + 1,
                parent[3],
                parent[4],
            )

    return chain


def resolve_sessions(scan_result: ScanResult) -> ResolutionResult:
    """
    Строит граф сессий по полю `base`, вычисляет цепочные величины отчётов
    и дополняет диагностику кодами `bad-base`, `base-cycle` и `broken-base`.
    """
    reports: dict[Path, ReportRecord] = {
        report.abs_path.resolve(): report for report in scan_result.valid_reports
    }

    own: dict[Path, str] = {}
    edges: dict[Path, Path] = {}
    for path, report in reports.items():
        kind, parent = _classify_base(report, scan_result.report_index)
        own[path] = kind
        if parent is not None:
            edges[path] = parent

    status = _resolve_statuses(own, edges)
    chain = _chain_values(reports, own, edges, status)

    result = ResolutionResult(broken_reports=list(scan_result.broken_reports))

    for path, report in reports.items():
        state = status[path]
        if state != OK:
            result.broken_reports.append(
                BrokenReport(code=state, rel_path=report.rel_path, reason=_REASONS[state])
            )
            continue

        total, count, depth, root_place, root_week = chain[path]
        report.total = total
        report.count = count
        report.chain_depth = depth
        report.root_place = root_place
        report.root_week = root_week
        report.week = iso_week(report.created_at)
        report.share = divide(report.own_total, total)
        result.valid_reports.append(report)

    return result
