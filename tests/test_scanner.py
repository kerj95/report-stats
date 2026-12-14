from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from report_stats.scanner import scan_reports


class TestScannerStage1(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _create_report(
        self,
        rel_dir: str,
        total: str = "10",
        count: str = "2",
        meta: dict | str | None = None,
        records: dict[str, dict | str] | None = None,
    ) -> Path:
        report_dir = self.root / rel_dir
        (report_dir / "numbers").mkdir(parents=True, exist_ok=True)
        (report_dir / "records").mkdir(parents=True, exist_ok=True)

        (report_dir / "numbers" / "total.txt").write_text(total, encoding="utf-8")
        (report_dir / "numbers" / "count.txt").write_text(count, encoding="utf-8")

        if meta is None:
            meta = {
                "created_at": "2025-01-15T10:00:00Z",
                "duration_s": 120,
                "tool": "bench",
                "tool_version": "1.0.0",
                "note": "ok",
            }
        if isinstance(meta, dict):
            (report_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        else:
            (report_dir / "meta.json").write_text(meta, encoding="utf-8")

        if records is None:
            records = {"r1.json": {"size": 100, "code": "OK"}}
        for fname, content in records.items():
            target = report_dir / "records" / fname
            if isinstance(content, dict):
                target.write_text(json.dumps(content), encoding="utf-8")
            else:
                target.write_text(content, encoding="utf-8")

        return report_dir

    def test_valid_report_and_ignored_non_report_dirs(self) -> None:
        self._create_report(
            "2025-01-15/msk/42/rep_1",
            total=" 150\n",
            count="-5\n",
            records={
                "a.json": {"size": 10, "code": "A"},
                "b.json": {"size": 25, "code": "B"},
            },
        )
        # Неформатные каталоги и скрытые файлы выше уровня отчёта должны игнорироваться
        (self.root / ".hidden_dir").mkdir()
        (self.root / "not-a-date").mkdir()
        (self.root / "2025-01-15" / "msk" / "not_an_int").mkdir()
        (self.root / "2025-01-15" / "msk" / "²").mkdir()
        # Не целые имена: пробел, разделитель разрядов, не-ASCII цифры
        (self.root / "2025-01-15" / "msk" / " 5").mkdir()
        (self.root / "2025-01-15" / "msk" / "1_0").mkdir()
        (self.root / "2025-01-15" / "msk" / "١٢").mkdir()

        res = scan_reports(self.root)
        self.assertEqual(res.broken_reports, [])
        self.assertEqual(len(res.valid_reports), 1)

        rep = res.valid_reports[0]
        self.assertEqual(rep.rel_path, "2025-01-15/msk/42/rep_1")
        self.assertEqual(rep.place, "msk")
        self.assertEqual(rep.executor, 42)
        self.assertEqual(rep.own_total, 150)
        self.assertEqual(rep.own_count, -5)
        self.assertEqual(rep.duration_s, 120)
        self.assertEqual(rep.records_files, 2)
        self.assertEqual(rep.size_sum, 35)

    def test_signed_executor_directory_is_scanned(self) -> None:
        # Идентификатор исполнителя — целое число, поэтому знак допустим
        self._create_report("2025-01-15/msk/-5/neg", total="20")
        self._create_report("2025-01-15/msk/+5/pos", total="30")

        res = scan_reports(self.root)
        self.assertEqual(res.broken_reports, [])
        executors = sorted((r.executor, r.own_total) for r in res.valid_reports)
        self.assertEqual(executors, [(-5, 20), (5, 30)])

    def test_missing_structure_and_extra_entry(self) -> None:
        # 1. missing-structure (нет records/)
        r_miss = self.root / "2025-01-15/msk/1/r_miss"
        (r_miss / "numbers").mkdir(parents=True)
        (r_miss / "meta.json").write_text("{}", encoding="utf-8")

        # 2. extra-entry (лишний файл в корне отчёта)
        r_extra = self._create_report("2025-01-15/msk/1/r_extra")
        (r_extra / "README.txt").write_text("extra", encoding="utf-8")

        res = scan_reports(self.root)
        self.assertEqual(len(res.valid_reports), 0)
        by_path = {b.rel_path: b.code for b in res.broken_reports}
        self.assertEqual(by_path["2025-01-15/msk/1/r_miss"], "missing-structure")
        self.assertEqual(by_path["2025-01-15/msk/1/r_extra"], "extra-entry")

    def test_bad_number_reports_missing_expected_name(self) -> None:
        report = self._create_report("2025-01-15/msk/1/r_missing_count")
        (report / "numbers" / "count.txt").unlink()

        result = scan_reports(self.root)

        self.assertEqual(len(result.broken_reports), 1)
        self.assertEqual(result.broken_reports[0].code, "bad-number")

    def test_unexpected_numbers_entries_are_ignored(self) -> None:
        report = self._create_report("2025-01-15/msk/1/r_extra_numbers")
        (report / "numbers" / "notes.txt").write_text("ignored", encoding="utf-8")
        (report / "numbers" / "archive").mkdir()

        result = scan_reports(self.root)

        self.assertEqual(len(result.broken_reports), 0)
        self.assertEqual(len(result.valid_reports), 1)
        self.assertEqual(result.valid_reports[0].own_total, 10)
        self.assertEqual(result.valid_reports[0].own_count, 2)

    def test_numbers_links_are_checked_regardless_of_name(self) -> None:
        # Ссылка с не-total/count именем наружу — outside-root (приоритет 7)
        r_out = self._create_report("2025-01-15/msk/1/r_num_outside")
        os.symlink("../../../../../../outside.txt", r_out / "numbers" / "sidecar.txt")

        # Битая ссылка с таким же именем — unresolved-link (приоритет 8)
        r_dangling = self._create_report("2025-01-15/msk/1/r_num_dangling")
        os.symlink("missing.txt", r_dangling / "numbers" / "sidecar.txt")

        # Битая ссылка-сосед не перекрывает bad-number (приоритет 4)
        r_prio = self._create_report("2025-01-15/msk/1/r_num_prio", total="12.5")
        os.symlink("missing.txt", r_prio / "numbers" / "sidecar.txt")

        # Валидная ссылка с посторонним именем не делает отчёт битым
        r_ok = self._create_report("2025-01-15/msk/1/r_num_ok")
        os.symlink(str(r_ok / "numbers" / "total.txt"), r_ok / "numbers" / "copy.txt")

        result = scan_reports(self.root)
        by_path = {b.rel_path: b.code for b in result.broken_reports}
        self.assertEqual(by_path["2025-01-15/msk/1/r_num_outside"], "outside-root")
        self.assertEqual(by_path["2025-01-15/msk/1/r_num_dangling"], "unresolved-link")
        self.assertEqual(by_path["2025-01-15/msk/1/r_num_prio"], "bad-number")
        self.assertEqual([r.rel_path for r in result.valid_reports], ["2025-01-15/msk/1/r_num_ok"])

    def test_bad_json_bad_number_bad_meta(self) -> None:
        # bad-json в records
        self._create_report(
            "2025-01-15/msk/1/r_bad_json",
            records={"broken.json": "{not valid json"},
        )
        # bad-number (дробное число)
        self._create_report("2025-01-15/msk/1/r_bad_num", total="12.34")
        # bad-meta (bool вместо int в duration_s)
        self._create_report(
            "2025-01-15/msk/1/r_bad_meta",
            meta={
                "created_at": "2025-01-15T10:00:00Z",
                "duration_s": True,
                "tool": "bench",
                "tool_version": "1.0",
                "note": "bool is not int",
            },
        )

        res = scan_reports(self.root)
        by_path = {b.rel_path: b.code for b in res.broken_reports}
        self.assertEqual(by_path["2025-01-15/msk/1/r_bad_json"], "bad-json")
        self.assertEqual(by_path["2025-01-15/msk/1/r_bad_num"], "bad-number")
        self.assertEqual(by_path["2025-01-15/msk/1/r_bad_meta"], "bad-meta")
        
    def test_nonstandard_json_number_in_report_files_is_bad_json(self) -> None:
        meta_report = self._create_report(
            "2025-01-15/msk/1/r_nan_meta",
            meta=(
                '{"created_at":"2025-01-15T10:00:00Z","duration_s":1,'
                '"tool":"bench","tool_version":"1.0","note":NaN}'
            ),
        )
        record_report = self._create_report(
            "2025-01-15/msk/1/r_infinite_record",
            records={"record.json": '{"size":Infinity,"code":"OK"}'},
        )

        result = scan_reports(self.root)
        broken_by_path = {item.rel_path: item.code for item in result.broken_reports}
        self.assertEqual(
            broken_by_path[meta_report.relative_to(self.root).as_posix()], "bad-json"
        )
        self.assertEqual(
            broken_by_path[record_report.relative_to(self.root).as_posix()], "bad-json"
        )

    def test_valid_record_accepts_large_standard_json_numbers(self) -> None:
        large_integer = "9" * 5000
        self._create_report(
            "2025-01-15/msk/1/r_large_json_number",
            records={
                "record.json": (
                    '{"size":1,"code":"OK","large_float":1e999,'
                    f'"large_integer":{large_integer}'
                    '}'
                )
            },
        )

        result = scan_reports(self.root)
        self.assertEqual(len(result.valid_reports), 1)
        self.assertEqual(result.broken_reports, [])

    def test_bad_record(self) -> None:
        # size — строка вместо int
        self._create_report(
            "2025-01-15/msk/1/r_bad_rec1",
            records={"a.json": {"size": "100", "code": "OK"}},
        )
        # *.json, который не является файлом
        r2 = self._create_report("2025-01-15/msk/1/r_bad_rec2")
        (r2 / "records" / "nested.json").mkdir()

        res = scan_reports(self.root)
        by_path = {b.rel_path: b.code for b in res.broken_reports}
        self.assertEqual(by_path["2025-01-15/msk/1/r_bad_rec1"], "bad-record")
        self.assertEqual(by_path["2025-01-15/msk/1/r_bad_rec2"], "bad-record")

    def test_symlinks_deduplication_and_errors(self) -> None:
        # Отчёт-источник за 2025-01-14
        src = self._create_report(
            "2025-01-14/msk/7/rep_base",
            records={"shared.json": {"size": 500, "code": "SHARED"}},
        )
        shared_target = src / "records" / "shared.json"
        total_target = src / "numbers" / "total.txt"
        count_target = src / "numbers" / "count.txt"

        # Валидный отчёт со ссылками в numbers/ и records/ на другой отчёт исполнителя
        # за другую дату: обе ссылки должны читаться как обычные входные файлы.
        dst = self._create_report(
            "2025-01-15/msk/7/rep_link",
            records={"own.json": {"size": 100, "code": "OWN"}},
        )
        rel_link = os.path.relpath(shared_target, dst / "records")
        os.symlink(rel_link, dst / "records" / "link1.json")
        os.symlink(rel_link, dst / "records" / "link2.json")
        os.unlink(dst / "numbers" / "total.txt")
        os.unlink(dst / "numbers" / "count.txt")
        os.symlink(os.path.relpath(total_target, dst / "numbers"), dst / "numbers" / "total.txt")
        os.symlink(os.path.relpath(count_target, dst / "numbers"), dst / "numbers" / "count.txt")

        # Отчёт с симлинком за пределы <path> -> outside-root
        out_rep = self._create_report("2025-01-15/msk/7/rep_outside")
        os.symlink("../../../../../../etc/hosts", out_rep / "records" / "escape.json")

        # Отчёт с битым симлинком внутри <path> -> unresolved-link
        unres_rep = self._create_report("2025-01-15/msk/7/rep_unresolved")
        os.symlink("does_not_exist.json", unres_rep / "records" / "broken_link.json")

        res = scan_reports(self.root)
        valid_by_path = {r.rel_path: r for r in res.valid_reports}
        broken_by_path = {b.rel_path: b.code for b in res.broken_reports}

        # Проверяем данные source-report через numbers/, а records/ dedupe:
        # own.json (100) + shared.json (500, учтён 1 раз) = 2 файла, size_sum = 600
        rep_link = valid_by_path["2025-01-15/msk/7/rep_link"]
        self.assertEqual(rep_link.own_total, 10)
        self.assertEqual(rep_link.own_count, 2)
        self.assertEqual(rep_link.records_files, 2)
        self.assertEqual(rep_link.size_sum, 600)

        self.assertEqual(broken_by_path["2025-01-15/msk/7/rep_outside"], "outside-root")
        self.assertEqual(broken_by_path["2025-01-15/msk/7/rep_unresolved"], "unresolved-link")

    def test_missing_structure_precedes_broken_structure_symlink(self) -> None:
        report = self.root / "2025-01-15/msk/1/r_missing_link"
        report.mkdir(parents=True)
        (report / "records").mkdir()
        (report / "meta.json").write_text("{}", encoding="utf-8")
        os.symlink("missing_numbers", report / "numbers")

        result = scan_reports(self.root)
        self.assertEqual(len(result.broken_reports), 1)
        self.assertEqual(result.broken_reports[0].code, "missing-structure")

    def test_non_json_entries_are_ignored_but_their_links_are_checked(self) -> None:
        # 1. Не-.json файл записью не является: отчёт валиден, файл не учитывается
        r_ok = self._create_report(
            "2025-01-15/msk/1/r_notes",
            records={"a.json": {"size": 10, "code": "A"}},
        )
        (r_ok / "records" / "notes.txt").write_text("hello", encoding="utf-8")

        # 2. Ссылка с не-.json именем наружу — outside-root (приоритет 7)
        r_out = self._create_report("2025-01-15/msk/1/r_txt_outside")
        os.symlink("../../../../../../outside.txt", r_out / "records" / "outside.txt")

        # 3. Битая ссылка с не-.json именем — unresolved-link (приоритет 8)
        r_dangling = self._create_report("2025-01-15/msk/1/r_txt_dangling")
        os.symlink("missing.txt", r_dangling / "records" / "dangling.txt")

        res = scan_reports(self.root)
        by_path = {b.rel_path: b.code for b in res.broken_reports}
        self.assertEqual(
            sorted(by_path),
            ["2025-01-15/msk/1/r_txt_dangling", "2025-01-15/msk/1/r_txt_outside"],
        )
        self.assertEqual(by_path["2025-01-15/msk/1/r_txt_outside"], "outside-root")
        self.assertEqual(by_path["2025-01-15/msk/1/r_txt_dangling"], "unresolved-link")

        self.assertEqual([r.rel_path for r in res.valid_reports], ["2025-01-15/msk/1/r_notes"])
        valid = res.valid_reports[0]
        self.assertEqual(valid.records_files, 1)
        self.assertEqual(valid.size_sum, 10)

    def test_bad_record_precedes_link_errors(self) -> None:
        # bad-record (приоритет 6) важнее outside-root/unresolved-link (7-8)
        report = self._create_report("2025-01-15/msk/1/r_prio")
        (report / "records" / "nested.json").mkdir()
        os.symlink("../../../../../../outside.txt", report / "records" / "outside.txt")
        os.symlink("missing.txt", report / "records" / "dangling.txt")

        result = scan_reports(self.root)
        self.assertEqual(len(result.broken_reports), 1)
        self.assertEqual(result.broken_reports[0].code, "bad-record")

    def test_large_integer_files_are_supported(self) -> None:
        huge_number = "9" * 5000
        self._create_report(
            "2025-01-15/msk/1/r_large_numbers",
            total=huge_number,
            count=huge_number,
        )

        result = scan_reports(self.root)
        self.assertEqual(len(result.valid_reports), 1)
        self.assertEqual(result.valid_reports[0].own_total, 10**5000 - 1)
        self.assertEqual(result.broken_reports, [])

    def test_error_priority_order(self) -> None:
        # Одновременно extra-entry (приоритет 2) и bad-json в meta.json (приоритет 3) -> должен победить extra-entry
        r_prio = self._create_report("2025-01-15/msk/1/r_prio", meta="{broken")
        (r_prio / "extra_file").write_text("x", encoding="utf-8")

        res = scan_reports(self.root)
        self.assertEqual(len(res.broken_reports), 1)
        self.assertEqual(res.broken_reports[0].code, "extra-entry")


if __name__ == "__main__":
    unittest.main()
