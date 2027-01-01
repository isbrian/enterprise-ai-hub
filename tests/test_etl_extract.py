"""ETL 匯入與文件抽取測試：隔離/去重、XLSX fallback、PDF needs_ocr、
知識版本取代、抽取信心與人工佇列。全部 stdlib unittest、不需外部服務。
"""

import io
import sys
import unittest
from unittest import mock
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.etl import parsers, schemas, service
from app.extract import extractor
from app.genai import rag
from app.state import reset_state

ORDERS_CSV = """order_id,date,branch,sku,qty,unit_price,amount
ORD-1001,2026-12-01,branch-a,SKU-001,10,12000,120000
ORD-1002,2026-13-40,branch-a,SKU-001,2,12000,24000
ORD-1003,2026-12-03,branch-c,SKU-005,-4,6000,-24000
ORD-1001,2026-12-01,branch-a,SKU-001,10,12000,120000
""".encode("utf-8")


def _xlsx_bytes(sheet_xml: str, shared_xml: str | None = None) -> bytes:
    """手寫最小 XLSX（測試用，證明 fallback 不依賴 openpyxl）。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml",
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<sheets><sheet name="s" sheetId="1" r:id="rId1"/></sheets></workbook>')
        zf.writestr("xl/_rels/workbook.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>')
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if shared_xml:
            zf.writestr("xl/sharedStrings.xml", shared_xml)
    return buffer.getvalue()


NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


class TestEtlStructured(unittest.TestCase):
    def setUp(self):
        self.state = reset_state()

    def test_csv_quarantine_and_dedup(self):
        report = service.import_file(self.state, "orders.csv", "orders", ORDERS_CSV)
        self.assertEqual(report["status"], "completed_with_quarantine")
        self.assertEqual(report["total_rows"], 4)
        self.assertEqual(report["succeeded"], 1)
        self.assertEqual(report["quarantined_count"], 2)
        self.assertEqual(report["duplicates"], 1)
        reasons = " ".join(r for q in report["quarantined"] for r in q["reasons"])
        self.assertIn("日期格式錯誤", reasons)
        self.assertIn("超出範圍", reasons)
        # 隔離列不進資料庫，成功列有進
        self.assertEqual(len(self.state.imported["orders"]), 1)

    def test_reimport_dedup_against_existing(self):
        service.import_file(self.state, "orders.csv", "orders", ORDERS_CSV)
        again = service.import_file(self.state, "orders.csv", "orders", ORDERS_CSV)
        self.assertEqual(again["succeeded"], 0)
        self.assertEqual(again["duplicates"], 2)  # 兩列 ORD-1001 都已存在

    def test_jobs_recorded_and_queryable(self):
        report = service.import_file(self.state, "orders.csv", "orders", ORDERS_CSV)
        jobs = service.list_jobs(self.state)
        self.assertEqual(jobs[0]["job_id"], report["job_id"])
        self.assertEqual(service.get_job(self.state, report["job_id"])["kind"], "orders")
        self.assertIsNone(service.get_job(self.state, "JOB-9999"))

    def test_chinese_headers_and_branch_alias(self):
        csv_text = ("訂單編號,日期,據點,品號,數量,單價,金額\n"
                    "ORD-2001,2026/12/01,A 據點,SKU-001,2,100,200\n").encode("utf-8")
        report = service.import_file(self.state, "訂單.csv", "orders", csv_text)
        self.assertEqual(report["succeeded"], 1, report["quarantined"])
        row = next(iter(self.state.imported["orders"].values()))
        self.assertEqual(row["branch"], "branch-a")
        self.assertEqual(row["date"], "2026-12-01")

    def test_unsupported_kind_and_format_fail_cleanly(self):
        bad_kind = service.import_file(self.state, "x.csv", "customers", b"a,b\n1,2")
        self.assertEqual(bad_kind["status"], "failed")
        bad_fmt = service.import_file(self.state, "x.txt", "orders", b"hello")
        self.assertEqual(bad_fmt["status"], "failed")

    def test_non_finite_values_quarantined_in_int_and_float_fields(self):
        non_finite = [
            "inf", "-inf", "+inf", "Infinity",
            "nan", "NaN", "1e999", "-1e999", "9" * 400,
        ]
        lines = [
            "order_id,date,branch,sku,qty,unit_price,amount",
            'ORD-3001,2026-12-01,branch-a,SKU-001,1,"NT$ 1,000",1000',
        ]
        seq = 3002
        for val in non_finite:
            lines.append(f"ORD-{seq},2026-12-01,branch-a,SKU-001,{val},100,")
            seq += 1
            lines.append(f"ORD-{seq},2026-12-01,branch-a,SKU-001,1,{val},")
            seq += 1
        lines.append("ORD-3999,2026-12-01,branch-a,SKU-002,2,100,200")

        report = service.import_file(
            self.state, "non_finite.csv", "orders", "\n".join(lines).encode("utf-8"))
        self.assertEqual(report["status"], "completed_with_quarantine")
        self.assertEqual(report["succeeded"], 2)
        self.assertEqual(report["quarantined_count"], len(non_finite) * 2)
        self.assertEqual(len(self.state.imported["orders"]), 2)
        for q in report["quarantined"]:
            self.assertTrue(any("不是有限數字" in r for r in q["reasons"]), q)

    def test_fullwidth_digits_and_underscores_quarantined(self):
        csv_text = (
            "order_id,date,branch,sku,qty,unit_price,amount\n"
            "ORD-4001,2026-12-01,branch-a,SKU-001,１２３,100,\n"
            "ORD-4002,2026-12-01,branch-a,SKU-001,1,１２３.５,\n"
            "ORD-4003,2026-12-01,branch-a,SKU-001,1_000,100,\n"
            "ORD-4004,2026-12-01,branch-a,SKU-001,1,1_000.5,\n"
            'ORD-4005,2026-12-01,branch-a,SKU-001,2,"NT$ 12,000",24000\n'
        ).encode("utf-8")
        report = service.import_file(self.state, "edge_nums.csv", "orders", csv_text)
        self.assertEqual(report["status"], "completed_with_quarantine")
        self.assertEqual(report["succeeded"], 1)
        self.assertEqual(report["quarantined_count"], 4)
        for q in report["quarantined"]:
            self.assertTrue(any("不是數字" in r for r in q["reasons"]), q)

    def test_row_exception_isolated_without_aborting_batch(self):
        csv_text = (
            "order_id,date,branch,sku,qty,unit_price,amount\n"
            "ORD-5001,2026-12-01,branch-a,SKU-001,1,100,100\n"
            "ORD-5002,2026-12-01,branch-a,SKU-001,2,100,200\n"
            "ORD-5003,2026-12-01,branch-a,SKU-002,3,100,300\n"
        ).encode("utf-8")
        real_validate = schemas.validate_row

        def flaky_validate(kind, raw_row):
            if raw_row.get("order_id") == "ORD-5002":
                raise RuntimeError("boom")
            return real_validate(kind, raw_row)

        with mock.patch.object(service, "validate_row", side_effect=flaky_validate):
            report = service.import_file(self.state, "flaky.csv", "orders", csv_text)

        self.assertEqual(report["status"], "completed_with_quarantine")
        self.assertEqual(report["succeeded"], 2)
        self.assertEqual(report["quarantined_count"], 1)
        q = report["quarantined"][0]
        self.assertEqual(q["row"], 3)
        self.assertEqual(q["reasons"], ["列處理例外：RuntimeError"])
        self.assertEqual(q["raw"]["order_id"], "ORD-5002")
        self.assertEqual(len(self.state.imported["orders"]), 2)

    def test_file_level_failure_leaves_state_empty(self):
        def failing_rows(_data):
            yield {"order_id": "ORD-6001", "date": "2026-12-01", "branch": "branch-a",
                   "sku": "SKU-001", "qty": "1", "unit_price": "100", "amount": "100"}
            raise ValueError("file truncated mid-stream")

        with mock.patch.object(parsers, "parse_csv", side_effect=failing_rows):
            report = service.import_file(self.state, "broken.csv", "orders", b"x")

        self.assertEqual(report["status"], "failed")
        self.assertEqual(self.state.imported["orders"], {})
        self.assertIn(report["job_id"], self.state.import_jobs)

    def test_sample_orders_csv_counts_preserved(self):
        sample = Path(__file__).resolve().parent.parent / "samples" / "orders.csv"
        report = service.import_file(
            self.state, "orders.csv", "orders", sample.read_bytes())
        self.assertEqual(report["status"], "completed_with_quarantine")
        self.assertEqual(report["succeeded"], 4)
        self.assertEqual(report["quarantined_count"], 4)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(len(self.state.imported["orders"]), 4)


class TestXlsxFallback(unittest.TestCase):
    def test_inline_str_fallback(self):
        sheet = (f'<worksheet {NS}><sheetData>'
                 '<row r="1">'
                 '<c r="A1" t="inlineStr"><is><t>date</t></is></c>'
                 '<c r="B1" t="inlineStr"><is><t>branch</t></is></c>'
                 '<c r="C1" t="inlineStr"><is><t>sku</t></is></c>'
                 '<c r="D1" t="inlineStr"><is><t>on_hand</t></is></c></row>'
                 '<row r="2">'
                 '<c r="A2" t="inlineStr"><is><t>2026-12-28</t></is></c>'
                 '<c r="B2" t="inlineStr"><is><t>branch-a</t></is></c>'
                 '<c r="C2" t="inlineStr"><is><t>SKU-001</t></is></c>'
                 '<c r="D2"><v>42</v></c></row>'
                 '</sheetData></worksheet>')
        rows, engine = parsers.parse_xlsx(_xlsx_bytes(sheet), force_fallback=True)
        self.assertEqual(engine, "stdlib-fallback")
        self.assertEqual(rows, [{"date": "2026-12-28", "branch": "branch-a",
                                 "sku": "SKU-001", "on_hand": "42"}])

    def test_shared_strings_fallback(self):
        shared = (f'<sst {NS} count="6" uniqueCount="6">'
                  '<si><t>date</t></si><si><t>branch</t></si><si><t>sku</t></si>'
                  '<si><t>on_hand</t></si><si><t>2026-12-28</t></si>'
                  '<si><r><t>branch-</t></r><r><t>b</t></r></si></sst>')
        sheet = (f'<worksheet {NS}><sheetData>'
                 '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
                 '<c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c></row>'
                 '<row r="2"><c r="A2" t="s"><v>4</v></c><c r="B2" t="s"><v>5</v></c>'
                 '<c r="C2" t="inlineStr"><is><t>SKU-003</t></is></c>'
                 '<c r="D2"><v>8</v></c></row>'
                 '</sheetData></worksheet>')
        rows = parsers.parse_xlsx_fallback(_xlsx_bytes(sheet, shared))
        self.assertEqual(rows[0]["branch"], "branch-b")  # rich text 串接
        self.assertEqual(rows[0]["sku"], "SKU-003")
        self.assertEqual(rows[0]["on_hand"], "8")

    def test_sample_inventory_imports(self):
        sample = Path(__file__).resolve().parent.parent / "samples" / "inventory.xlsx"
        if not sample.exists():
            self.skipTest("samples 未產生，先跑 scripts/make_samples.py")
        state = reset_state()
        report = service.import_file(state, "inventory.xlsx", "inventory",
                                     sample.read_bytes())
        self.assertEqual(report["succeeded"], 4, report)
        self.assertEqual(report["quarantined_count"], 0)

    def test_invalid_shared_strings_index_fails_file_cleanly(self):
        shared = (f'<sst {NS} count="2" uniqueCount="2">'
                  '<si><t>date</t></si><si><t>2026-12-28</t></si></sst>')
        for bad_idx in ("-1", "99", "1.5", "inf", "abc", "1_0", "１"):
            sheet = (f'<worksheet {NS}><sheetData>'
                     '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
                     f'<row r="2"><c r="A2" t="s"><v>{bad_idx}</v></c></row>'
                     '</sheetData></worksheet>')
            xlsx = _xlsx_bytes(sheet, shared)
            with self.subTest(bad_idx=bad_idx):
                with self.assertRaises(ValueError) as ctx:
                    parsers.parse_xlsx_fallback(xlsx)
                self.assertIn(bad_idx, str(ctx.exception))

                state = reset_state()
                report = service.import_file(state, "bad.xlsx", "inventory", xlsx)
                self.assertEqual(report["status"], "failed")
                self.assertIn(bad_idx, report["details"]["reason"])
                self.assertEqual(state.imported["inventory"], {})
                self.assertIn(report["job_id"], state.import_jobs)


class TestKnowledgeImport(unittest.TestCase):
    def setUp(self):
        self.state = reset_state()

    def test_import_then_chat_answers_new_doc(self):
        md = "# 延長保固方案\n延長保固一年費用為新台幣 3,600 元。".encode("utf-8")
        report = service.import_file(self.state, "延長保固方案.md", "knowledge", md)
        self.assertEqual(report["succeeded"], 1)
        answer = rag.answer("延長保固一年多少錢？",
                            docs=self.state.active_knowledge_docs())
        self.assertEqual(answer["action"], "answer")
        self.assertIn("3,600", answer["answer"])
        self.assertEqual(answer["sources"][0]["title"], "延長保固方案")

    def test_same_title_replaces_old_version(self):
        service.import_file(self.state, "延長保固方案.md", "knowledge",
                            "# 延長保固方案\n延長保固一年費用為新台幣 3,600 元。".encode())
        report = service.import_file(
            self.state, "延長保固方案.md", "knowledge",
            "# 延長保固方案\n延長保固一年費用為新台幣 3,800 元。".encode())
        self.assertEqual(report["details"]["version"], 2)
        self.assertIsNotNone(report["details"]["replaced_doc_id"])
        docs = [d for d in self.state.knowledge_docs if d["title"] == "延長保固方案"]
        self.assertEqual([(d["version"], d["active"]) for d in docs],
                         [(1, False), (2, True)])
        answer = rag.answer("延長保固一年多少錢？",
                            docs=self.state.active_knowledge_docs())
        self.assertIn("3,800", answer["answer"])
        self.assertNotIn("3,600", answer["answer"])

    def test_pdf_without_text_needs_ocr(self):
        scanned = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF"
        report = service.import_file(self.state, "scan.pdf", "knowledge", scanned)
        self.assertEqual(report["status"], "needs_ocr")
        self.assertEqual(report["succeeded"], 0)

    def test_pdf_with_text_imports(self):
        pdf = (b"%PDF-1.4\n1 0 obj<</Length 60>>stream\n"
               b"BT (Extended warranty one year NT 3600) Tj ET\n"
               b"endstream endobj\n%%EOF")
        text, engine = parsers.parse_pdf(pdf)
        self.assertIn("3600", text)
        report = service.import_file(self.state, "warranty.pdf", "knowledge", pdf)
        self.assertEqual(report["succeeded"], 1, report)

    def test_knowledge_csv_does_not_skip_job_ids(self):
        kb_csv = "title,content\n甲,甲內容\n乙,乙內容\n".encode("utf-8")
        r1 = service.import_file(self.state, "kb.csv", "knowledge", kb_csv)
        r2 = service.import_file(self.state, "o.csv", "orders", b"order_id\n")
        self.assertEqual(r1["job_id"], "JOB-0001")
        self.assertEqual(r1["succeeded"], 2)
        self.assertEqual(r2["job_id"], "JOB-0002")


REPAIR_TEXT = """維修報告
維修單號：RPT-20261201
維修日期：2026-12-20
據點：A 據點
品號：SKU-001
故障描述：馬達異音
處理結果：修復完成
工時：2.5 小時
零件費：NT$ 3,200
總金額：NT$ 5,200
"""

INVOICE_TEXT = """統一發票
發票號碼：AB-12345678
開立日期：2026-12-21
據點：branch-b
品號：SKU-003
數量：2
單價：NT$ 42,500
小計：NT$ 85,000
稅額：NT$ 4,250
總計：NT$ 89,250
"""


class TestExtraction(unittest.TestCase):
    def setUp(self):
        self.state = reset_state()

    def test_repair_report_fields(self):
        result = extractor.extract_document(REPAIR_TEXT, "repair_report",
                                            state=self.state)
        self.assertFalse(result["needs_review"], result)
        self.assertEqual(result["fields"]["report_id"], "RPT-20261201")
        self.assertEqual(result["fields"]["branch"], "branch-a")
        self.assertEqual(result["fields"]["labor_hours"], 2.5)
        self.assertEqual(result["fields"]["total_amount"], 5200.0)
        self.assertGreaterEqual(result["overall_confidence"], 0.75)
        self.assertEqual(self.state.extract_queue, [])

    def test_invoice_fields_and_consistency(self):
        result = extractor.extract_document(INVOICE_TEXT, "invoice", state=self.state)
        self.assertFalse(result["needs_review"], result)
        self.assertEqual(result["fields"]["invoice_no"], "AB-12345678")
        self.assertEqual(result["fields"]["qty"], 2)
        self.assertEqual(result["fields"]["total_amount"], 89250.0)

    def test_missing_required_goes_to_queue(self):
        result = extractor.extract_document(
            "維修報告\n故障描述：無法開機\n", "repair_report", state=self.state)
        self.assertTrue(result["needs_review"])
        self.assertIsNotNone(result["queue_id"])
        self.assertEqual(len(self.state.extract_queue), 1)
        item = self.state.extract_queue[0]
        self.assertEqual(item["status"], "pending_review")
        self.assertIn("無法開機", item["raw_excerpt"])

    def test_inconsistent_invoice_total_flagged_not_dropped(self):
        bad = INVOICE_TEXT.replace("89,250", "99,999")
        result = extractor.extract_document(bad, "invoice", state=self.state)
        self.assertTrue(result["needs_review"])
        self.assertIn("total_amount", result["field_errors"])
        self.assertEqual(result["fields"]["total_amount"], 99999.0)  # 標記不丟棄

    def test_invalid_doc_type(self):
        with self.assertRaises(ValueError):
            extractor.extract_document("x", "contract", state=self.state)

    def test_invoice_400_digit_amount_and_qty_go_to_review_queue(self):
        huge = "9" * 400
        bad_amount = INVOICE_TEXT.replace("89,250", huge)
        result = extractor.extract_document(bad_amount, "invoice", state=self.state)
        self.assertTrue(result["needs_review"])
        self.assertIn("total_amount", result["field_errors"])
        self.assertIn("不是有限數字", result["field_errors"]["total_amount"])
        self.assertNotIn("total_amount", result["fields"])
        self.assertEqual(len(self.state.extract_queue), 1)

        bad_qty = INVOICE_TEXT.replace("數量：2", f"數量：{huge}")
        result2 = extractor.extract_document(bad_qty, "invoice", state=self.state)
        self.assertTrue(result2["needs_review"])
        self.assertIn("qty", result2["field_errors"])
        self.assertIn("不是有限數字", result2["field_errors"]["qty"])

    def test_extractor_rejects_non_finite_fullwidth_and_underscores(self):
        non_finite = [
            "inf", "-inf", "+inf", "Infinity",
            "nan", "NaN", "1e999", "-1e999", "9" * 400,
        ]
        for kind in ("int", "float", "money"):
            spec = {"type": kind}
            for val in non_finite:
                with self.subTest(kind=kind, val=val):
                    converted, err = extractor._convert(spec, val)
                    self.assertIsNone(converted)
                    self.assertIn("不是有限數字", err)
            for bad in ("１２３", "1_000", "NT$ １２３", "NT$ 1_000"):
                with self.subTest(kind=kind, bad=bad):
                    converted, err = extractor._convert(spec, bad)
                    self.assertIsNone(converted)
                    self.assertIn("不是數字", err)


if __name__ == "__main__":
    unittest.main()
