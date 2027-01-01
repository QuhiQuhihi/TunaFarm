"""Offline fixtures for public auditor-report sourcing and receipt verification."""
from contextlib import nullcontext
import gzip
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_sources as audit


ACC = "20240408000001"
DAY = "20240409"
NAME = "예시기업"
FORM = "감사보고서 (2023.12)"
JOB = dict(country="kr", symbol="012340", issuer_id="00000012", id="kr-00000012")
PLAN = dict(rev="1" * 40, start="2024-04-09", end="2024-04-09", jobs=[JOB])
CAT = [ACC, JOB["issuer_id"], JOB["symbol"], DAY, FORM, NAME, False]
RAW = "<?xml version='1.0'?><DOCUMENT>독립된 감사인의 감사보고서</DOCUMENT>"
DAILY = [ACC, JOB["issuer_id"], JOB["symbol"], DAY, FORM, "ok", RAW]
EXPECTED = {ACC: (JOB["id"], dict(accession=ACC, issuer_id=JOB["issuer_id"],
                                   symbol=JOB["symbol"], name=NAME, form=FORM, filed=PLAN["start"]))}
SPEC = dict(sha="a" * 64, path="dart/allFilings/20240409.parquet")


class AuditSources(TestCase):
    def test_catalog_checks_identifiers_duplicates_and_window(self):
        with TemporaryDirectory() as temp, duckdb.connect() as db:
            path = Path(temp) / "catalog.parquet"
            db.execute("""CREATE TABLE cat(rceptNo VARCHAR, corpCode VARCHAR, stockCode VARCHAR,
                       date VARCHAR, reportName VARCHAR, companyName VARCHAR, deleted BOOL)""")
            rows = [CAT]
            for n, (idx, value) in enumerate([(1, "00000033"), (2, "111110"), (3, "20240408"),
                                               (3, "20240410"), (4, "사업보고서"), (6, True)], 2):
                row = CAT.copy()
                row[0], row[idx] = ACC[:-1] + str(n), value
                rows.append(row)
            rows += [[ACC[:-1] + "8", *CAT[1:]]] * 2
            db.executemany("INSERT INTO cat VALUES (?,?,?,?,?,?,?)", rows)
            db.table("cat").write_parquet(str(path))
            days, skipped = audit._select(PLAN, path)
            self.assertEqual(days, {DAY: EXPECTED})
            self.assertEqual(skipped, {"issuer_mismatch": 2, "invalid_or_duplicate_receipt": 2})

    def test_daily_conflicts_status_and_empty_body(self):
        for idx, value in [(0, "20240408000002"), (1, "00000001"), (2, "123450"),
                           (3, "20240408"), (4, "감사보고서제출"), (5, "no_body"),
                           (5, "error"), (5, "unknown"), (6, " "), (6, None)]:
            with self.subTest(field=idx):
                bad = DAILY.copy()
                bad[idx] = value
                result = list(audit._match(EXPECTED, [bad], SPEC))
                self.assertIsNone(result[0][2])
                self.assertNotEqual(result[0][3], "ok")
        duplicate = list(audit._match(EXPECTED, [DAILY, DAILY], SPEC))
        self.assertEqual(duplicate[0][3], "duplicate_receipt")
        self.assertEqual(audit._kind("[기재정정]연결감사보고서 (2024.12)"), "report")
        self.assertEqual(audit._kind("감사보고서제출(자회사의 주요경영사항)"), "notice")
        self.assertEqual(audit._kind("기타경영사항(감사보고서 제출 지연)"), "other")

    def test_run_preserves_raw_and_publication_date(self):
        with TemporaryDirectory() as temp, patch.object(audit.source, "ROOT", Path(temp)), \
                patch.object(audit, "_exclusive", nullcontext), duckdb.connect() as db:
            path = audit.source.target("reference", SPEC)
            path.parent.mkdir()
            db.execute("""CREATE TABLE t(rcept_no VARCHAR, corp_code VARCHAR, stock_code VARCHAR,
                       rcept_dt VARCHAR, report_nm VARCHAR, fetch_status VARCHAR, content_raw VARCHAR)""")
            db.execute("INSERT INTO t VALUES (?,?,?,?,?,?,?)", DAILY)
            db.table("t").write_parquet(str(path))
            with patch.object(audit, "_prepare", return_value=({DAY: EXPECTED}, {}, {DAY: SPEC})):
                paths = audit.run(PLAN)
                self.assertEqual(audit.run(PLAN), paths)
            docs = json.loads(gzip.decompress(paths[JOB["id"]].read_bytes()))
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0]["raw"], RAW)
            self.assertEqual(docs[0]["filed"], "2024-04-09")
            self.assertEqual(docs[0]["sha256"], SPEC["sha"])
            self.assertEqual(docs[0]["source_path"], SPEC["path"])
            self.assertTrue(docs[0]["source_url"].endswith("rcpNo=" + ACC))
            self.assertNotIn(RAW, (Path(temp) / "audit-sources.json").read_text(encoding="utf-8"))

    def test_fingerprint_and_no_http_retry(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "day.parquet"
            path.write_bytes(b"hello")
            spec = dict(sha=hashlib.sha256(b"hello").hexdigest(), size=5)
            audit._verify(path, spec)
            path.write_bytes(b"other")
            with self.assertRaises(ValueError):
                audit._verify(path, spec)
        error = HTTPError("https://example.invalid/", 429, "rate", None, None)
        with patch.object(audit.source.Fetch, "retrieve", side_effect=error) as retrieve:
            with self.assertRaisesRegex(RuntimeError, "HTTP_429"):
                audit._fetch(PLAN["rev"], {SPEC["path"]: SPEC}, [DAY])
            self.assertEqual(retrieve.call_count, 1)

    def test_optional_dart_recovery_only_for_error_with_verified_index(self):
        with TemporaryDirectory() as tmp, patch.object(audit.source, "ROOT", Path(tmp)), \
                patch.object(audit, "_exclusive", nullcontext):
            folder = Path(tmp) / "reference"
            folder.mkdir()
            form = "감사보고서제출"
            plan = dict(PLAN, jobs=[dict(JOB, name="법인명")])
            expected = {ACC: (JOB["id"], dict(EXPECTED[ACC][1], form=form))}
            row = [*DAILY[:4], form, "error", None]
            main = ('<head><title>법인명/감사보고서제출/2024.04.09</title>'
                    '<script>open("<head><title>이미지새창보기</title></head>")</script></head>'
                    '<span onclick="openCorpInfoNew(\'00000012\', \'winCorpInfo\');">'
                    f'<script>viewDoc("{ACC}", "123", "0", "0", "0", "HTML", "");</script>')
            body = ('<head><title>예시기업/감사보고서 제출/(2024.04.09)감사보고서 제출</title></head>'
                    '<body>감사의견  재무제표</body>')

            def fixture(index=main, raw=body, **changes):
                meta = dict(accession=ACC, dcmNo="123")
                for key, data in [("main_sha", index.encode()), ("body_sha", raw.encode("cp949"))]:
                    digest = hashlib.sha256(data).hexdigest()
                    (folder / f"dart-{digest}.html").write_bytes(data)
                    meta[key] = digest
                (folder / f"dart-{ACC}.json").write_text(json.dumps(dict(meta, **changes)), encoding="utf-8")

            def recover():
                return audit._direct(expected[ACC][1], "법인명")

            self.assertEqual(recover(), (None, "error"))
            for change in [dict(index=main.replace("00000012", "00000023")),
                           dict(index=main.replace("법인명", "다른법인")),
                           dict(index=main.replace('"HTML"', '"XML"')),
                           dict(raw=body.replace("2024.04.09", "2024.04.10")),
                           dict(raw=body.replace("감사의견", "")),
                           dict(dcmNo="124"), dict(accession="20240408000002"),
                           dict(body_sha="0"*64), dict(main_sha="../../example")]:
                with self.subTest(fields=tuple(change)):
                    fixture(**change)
                    self.assertEqual(recover(), (None, "direct_conflict"))
            fixture()
            with patch.object(audit, "_prepare", return_value=({DAY: expected}, {}, {DAY: SPEC})), \
                    patch.object(audit, "_extract", return_value=[row]):
                paths = audit.run(plan)
                path = paths[JOB["id"]]
                direct = json.loads(gzip.decompress(path.read_bytes()))[0]
                self.assertEqual(direct["raw"], body)
                self.assertEqual(direct["sha256"], hashlib.sha256(body.encode("cp949")).hexdigest())
                self.assertEqual(direct["dcmNo"], "123")
                self.assertEqual(direct["source_path"], f"dart/direct/{ACC}.html")
                row[5] = "no_body"
                self.assertEqual(audit.run(plan), {})
                row[5:] = ["ok", RAW]
                other = audit.run(plan)[JOB["id"]]
                self.assertNotEqual(path.parent, other.parent)
                self.assertEqual(json.loads(gzip.decompress(other.read_bytes()))[0]["raw"], RAW)
                self.assertEqual(json.loads(gzip.decompress(path.read_bytes()))[0]["raw"], body)
