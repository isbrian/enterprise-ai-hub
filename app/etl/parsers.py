"""ETL 來源解析：CSV / XLSX / TXT / MD / PDF，統一輸出列或文字。

XLSX 優先 openpyxl；失敗或未安裝時走 stdlib zip+XML fallback，
同時支援 sharedStrings 與 inlineStr 兩種字串儲存格式——某些工具
（例如部分報表產生器）寫出的 inlineStr 檔會讓主流解析器失敗，
fallback 是正式路徑的一部分，不是裝飾（tests 有手寫 inlineStr 檔證明）。

PDF 優先 pypdf；未安裝時以 stdlib 嘗試抽取未壓縮文字串流。
抽不到文字（掃描檔/圖片型 PDF）回報 needs_ocr，絕不靜默匯入空內容。
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def parse_csv(data: bytes) -> list[dict]:
    """CSV → list[dict]（表頭為鍵）。容忍 UTF-8 BOM 與 Big5 舊檔。"""
    for encoding in ("utf-8-sig", "big5"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for raw in reader:
        if raw is None or all(v is None or str(v).strip() == "" for v in raw.values()):
            continue  # 跳過全空列，不算錯誤
        rows.append({(k or "").strip(): (v.strip() if isinstance(v, str) else v)
                     for k, v in raw.items() if k})
    return rows


def parse_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "big5"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- XLSX

def _col_index(cell_ref: str) -> int:
    letters = re.match(r"[A-Z]+", cell_ref or "")
    if not letters:
        return 0
    idx = 0
    for ch in letters.group(0):
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    strings = []
    for si in root.findall("m:si", NS):
        # rich text 可能拆多個 <t>，全部串起來
        strings.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    return strings


def _first_sheet_path(zf: zipfile.ZipFile) -> str:
    names = zf.namelist()
    # 依 workbook.xml.rels 找第一張 sheet；找不到就退回慣例路徑
    try:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.get("Id"): rel.get("Target") for rel in rels}
        sheet = wb.find("m:sheets/m:sheet", NS)
        target = rel_map.get(sheet.get(f"{{{NS['r']}}}id"), "") if sheet is not None else ""
        if target:
            path = target.lstrip("/")
            if not path.startswith("xl/"):
                path = f"xl/{path}"
            if path in names:
                return path
    except (KeyError, ET.ParseError):
        pass
    for candidate in ("xl/worksheets/sheet1.xml",):
        if candidate in names:
            return candidate
    sheets = [n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml")]
    if not sheets:
        raise ValueError("XLSX 內找不到 worksheet")
    return sorted(sheets)[0]


def parse_xlsx_fallback(data: bytes) -> list[dict]:
    """stdlib zip+XML 解析 XLSX 第一張表，支援 sharedStrings 與 inlineStr。"""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        shared = _shared_strings(zf)
        root = ET.fromstring(zf.read(_first_sheet_path(zf)))

    grid: list[list[str]] = []
    for row_el in root.iter(f"{{{NS['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row_el.findall("m:c", NS):
            idx = _col_index(c.get("r", ""))
            cell_type = c.get("t", "n")
            if cell_type == "inlineStr":
                value = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            else:
                v_el = c.find("m:v", NS)
                raw = v_el.text if v_el is not None and v_el.text is not None else ""
                if cell_type == "s" and raw != "":
                    raw_idx = raw.strip()
                    if not re.fullmatch(r"[0-9]+", raw_idx):
                        raise ValueError(f"XLSX sharedStrings 索引不是有效整數：{raw!r}")
                    try:
                        pos = int(raw_idx)
                    except ValueError as exc:
                        raise ValueError(f"XLSX sharedStrings 索引不是有效整數：{raw!r}") from exc
                    if not 0 <= pos < len(shared):
                        raise ValueError(
                            f"XLSX sharedStrings 索引超出範圍：{raw!r}"
                            f"（sharedStrings 共 {len(shared)} 筆）"
                        )
                    value = shared[pos]
                elif cell_type == "b":
                    value = "1" if raw in ("1", "true") else "0"
                else:  # n / str / e：原樣字串，型別轉換交給 schema 驗證
                    value = raw
            cells[idx] = value.strip() if isinstance(value, str) else value
        if cells:
            width = max(cells) + 1
            grid.append([cells.get(i, "") for i in range(width)])

    if not grid:
        return []
    headers = [h.strip() for h in grid[0]]
    rows = []
    for values in grid[1:]:
        if all(v == "" for v in values):
            continue
        rows.append({headers[i]: values[i] if i < len(values) else ""
                     for i in range(len(headers)) if headers[i]})
    return rows


def parse_xlsx(data: bytes, force_fallback: bool = False) -> tuple[list[dict], str]:
    """回傳 (rows, engine)。openpyxl 優先，失敗自動 fallback 並標示 engine。"""
    if not force_fallback:
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            ws = wb[wb.sheetnames[0]]
            grid = [[("" if v is None else str(v).strip()) for v in row]
                    for row in ws.iter_rows(values_only=True)]
            wb.close()
            grid = [r for r in grid if any(v != "" for v in r)]
            if not grid:
                return [], "openpyxl"
            headers = grid[0]
            rows = [{headers[i]: values[i] if i < len(values) else ""
                     for i in range(len(headers)) if headers[i]}
                    for values in grid[1:]]
            return rows, "openpyxl"
        except ImportError:
            pass  # 未安裝 → fallback
        except Exception:
            pass  # openpyxl 解析失敗（例如 inlineStr 異常檔）→ fallback
    return parse_xlsx_fallback(data), "stdlib-fallback"


# ---------------------------------------------------------------- PDF

def _pdf_text_stdlib(data: bytes) -> str:
    """未壓縮/FlateDecode 串流中的 Tj/TJ 文字抽取（pypdf 缺席時的降級路徑）。"""
    texts: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        chunk = match.group(1).strip(b"\r\n")
        try:
            chunk = zlib.decompress(chunk)
        except zlib.error:
            pass  # 未壓縮串流原樣處理
        for literal in re.findall(rb"\(((?:\\.|[^()\\])*)\)\s*(?:Tj|TJ|'|\")", chunk):
            texts.append(literal.decode("utf-8", errors="replace")
                         .replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\"))
        for array in re.findall(rb"\[(.*?)\]\s*TJ", chunk, re.S):
            parts = re.findall(rb"\(((?:\\.|[^()\\])*)\)", array)
            if parts:
                texts.append("".join(p.decode("utf-8", errors="replace") for p in parts))
    return "\n".join(t for t in texts if t.strip()).strip()


def parse_pdf(data: bytes) -> tuple[str, str]:
    """回傳 (text, engine)。text 為空代表抽不到文字，呼叫端須回報 needs_ocr。"""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
        return text, "pypdf"
    except ImportError:
        return _pdf_text_stdlib(data), "stdlib-fallback"
    except Exception:
        # pypdf 解析失敗也試 fallback；仍抽不到就由呼叫端標 needs_ocr
        return _pdf_text_stdlib(data), "stdlib-fallback"
