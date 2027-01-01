#!/usr/bin/env python3
"""產生 samples/ 示範檔（可重現，全部虛構資料）。

- orders.csv：含故意錯誤列（日期錯誤/數量負值/SKU 格式/金額不一致）與重複主鍵，
  用來示範隔離與去重。
- inventory.xlsx：以 inlineStr 格式寫出（stdlib zip+XML 手寫），
  示範解析器 fallback 路徑；交付前已實測可被自身解析器正確讀取。
- repair-report.txt / invoice.txt：文件抽取範例。
- knowledge-延長保固方案.md：知識文件匯入範例（匯入後 /chat 可答）。

用法：python3.12 scripts/make_samples.py
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"

ORDERS_CSV = """order_id,date,branch,sku,qty,unit_price,amount
ORD-1001,2026-12-01,branch-a,SKU-001,10,12000,120000
ORD-1002,2026-12-01,branch-b,SKU-003,5,8500,42500
ORD-1003,2026-12-02,branch-a,SKU-002,3,15000,45000
ORD-1004,2026-13-40,branch-a,SKU-001,2,12000,24000
ORD-1005,2026-12-03,branch-c,SKU-005,-4,6000,-24000
ORD-1006,2026-12-03,branch-b,SKU01,2,9000,18000
ORD-1007,2026-12-04,branch-a,SKU-004,2,20000,99999
ORD-1001,2026-12-01,branch-a,SKU-001,10,12000,120000
ORD-1008,2026-12-05,A 據點,SKU-006,7,4500,31500
"""

INVENTORY_ROWS = [
    ["date", "branch", "sku", "on_hand", "reorder_point"],
    ["2026-12-28", "branch-a", "SKU-001", "42", "20"],
    ["2026-12-28", "branch-b", "SKU-003", "8", "15"],
    ["2026-12-28", "branch-c", "SKU-005", "0", "10"],
    ["2026-12-28", "branch-a", "SKU-002", "25", "12"],
]

REPAIR_REPORT = """維修報告
維修單號：RPT-20261201
維修日期：2026-12-20
據點：A 據點
品號：SKU-001
故障描述：馬達異音，運轉時震動明顯
處理方式：更換馬達軸承並重新校正
處理結果：修復完成，試運轉正常
工時：2.5 小時
零件費：NT$ 3,200
總金額：NT$ 5,200
"""

INVOICE = """統一發票
發票號碼：AB-12345678
開立日期：2026-12-21
據點：branch-b
品號：SKU-003
品名：商用事務機
數量：2
單價：NT$ 42,500
小計：NT$ 85,000
稅額：NT$ 4,250
總計：NT$ 89,250
"""

KNOWLEDGE_MD = """# 延長保固方案
延長保固一年費用為新台幣 3,600 元，延長兩年費用為新台幣 6,500 元。
延長保固需於原保固到期前 30 天內申請，逾期不受理。
延長保固範圍與原保固相同，耗材仍不在保固範圍內。
"""


def _col_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def write_inline_str_xlsx(rows: list[list[str]]) -> bytes:
    """手寫最小 XLSX（inlineStr 字串儲存），不依賴 openpyxl。"""
    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{_col_letter(c)}{r}"
            try:
                float(value)
                cells.append(f'<c r="{ref}"><v>{escape(value)}</v></c>')
            except ValueError:
                cells.append(
                    f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="inventory" sheetId="1" r:id="rId1"/></sheets></workbook>')
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>')
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>')
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>')

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


def main() -> int:
    SAMPLES_DIR.mkdir(exist_ok=True)
    files = {
        "orders.csv": ORDERS_CSV.encode("utf-8"),
        "inventory.xlsx": write_inline_str_xlsx(INVENTORY_ROWS),
        "repair-report.txt": REPAIR_REPORT.encode("utf-8"),
        "invoice.txt": INVOICE.encode("utf-8"),
        "knowledge-延長保固方案.md": KNOWLEDGE_MD.encode("utf-8"),
    }
    for name, content in files.items():
        path = SAMPLES_DIR / name
        path.write_bytes(content)
        print(f"寫入 {path}（{len(content)} bytes）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
