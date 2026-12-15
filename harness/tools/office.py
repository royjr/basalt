"""Office files as text lines for Read: spreadsheets (xlsx, xlsm, and through LibreOffice xls, ods), documents (docx,
and through LibreOffice doc, odt, rtf) and slides (pptx, and through LibreOffice ppt, odp).

The modern formats are zip files of XML, read here with the standard library; older ones are converted once with
LibreOffice into a cache beside the session. A sheet comes out as one line per row, cells separated by tabs, with the
row number and the column letters on top, so the model can see headers and find rows the way the user names them."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SHEETS = {".xlsx", ".xlsm"}
DOCS = {".docx"}
SLIDES = {".pptx"}
CONVERT = {".xls": "xlsx", ".ods": "xlsx", ".doc": "docx", ".odt": "docx", ".rtf": "docx", ".ppt": "pptx", ".odp": "pptx"}
KINDS = SHEETS | DOCS | SLIDES | set(CONVERT)
MAX_CELL = 300

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
      "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
DATE_IDS = set(range(14, 23)) | set(range(45, 48))


class OfficeError(Exception):
    pass


def lines(p: Path) -> list[str]:
    suffix = p.suffix.lower()
    if suffix in CONVERT:
        p, suffix = _converted(p, CONVERT[suffix]), "." + CONVERT[suffix]
    try:
        z = zipfile.ZipFile(p)
    except zipfile.BadZipFile:
        raise OfficeError(f"{p.name} is not a valid {suffix[1:]} file (or it is password-protected)")
    with z:
        if suffix in SHEETS:
            return _sheets(z)
        if suffix in DOCS:
            return _doc(z)
        return _slides(z)


def _converted(p: Path, to: str) -> Path:
    tool = shutil.which("soffice") or shutil.which("libreoffice")
    if not tool:
        raise OfficeError(f"reading {p.suffix} files needs LibreOffice, which is not installed")
    key = hashlib.sha1(f"{p}:{p.stat().st_mtime_ns}".encode()).hexdigest()[:16]
    cache = Path(tempfile.gettempdir()) / "basalt-office" / key
    out = cache / (p.stem + "." + to)
    if out.exists():
        return out
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as profile:     # its own profile, so it never fights an open LibreOffice
        r = subprocess.run([tool, f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", to,
                            "--outdir", str(cache), str(p)], capture_output=True, text=True, timeout=120)
    if not out.exists():
        raise OfficeError(f"LibreOffice could not convert {p.name}: {(r.stderr or r.stdout).strip()[:300]}")
    return out


def _xml(z: zipfile.ZipFile, name: str):
    try:
        if z.getinfo(name).file_size > 200_000_000:   # a part that unpacks to more than this is a trap, not a document
            raise OfficeError(f"{name} in this file unpacks to over 200 MB: too large to read")
        return ET.fromstring(z.read(name))
    except KeyError:
        return None


def _rels(z: zipfile.ZipFile, name: str) -> dict:
    folder, base = name.rsplit("/", 1)
    root = _xml(z, f"{folder}/_rels/{base}.rels")
    out = {}
    for r in (root if root is not None else []):
        t = r.get("Target", "")
        out[r.get("Id")] = t.lstrip("/") if t.startswith("/") else f"{folder}/{t}"
    return out


# ---------- spreadsheets ----------

def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group():
        n = n * 26 + ord(ch) - 64
    return n


def _letters(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _date_styles(z) -> set[int]:
    root = _xml(z, "xl/styles.xml")
    if root is None:
        return set()
    custom = {int(f.get("numFmtId")) for f in root.iterfind("s:numFmts/s:numFmt", NS)
              if re.search(r"[dmy]", re.sub(r'"[^"]*"|\[[^\]]*\]', "", f.get("formatCode", "")), re.I)}
    xfs = root.find("s:cellXfs", NS)
    return {i for i, x in enumerate(xfs if xfs is not None else []) if int(x.get("numFmtId", 0)) in DATE_IDS | custom}


def _number(v: str, date: bool, epoch: dt.datetime) -> str:
    try:
        f = float(v)
    except ValueError:
        return v
    if date and 0 < f < 2958466:
        d = epoch + dt.timedelta(days=f)
        return d.strftime("%Y-%m-%d") if d.time() == dt.time() else d.strftime("%Y-%m-%d %H:%M")
    return str(int(f)) if f.is_integer() and abs(f) < 1e15 else repr(round(f, 10))


def _sheets(z) -> list[str]:
    book = _xml(z, "xl/workbook.xml")
    if book is None:
        raise OfficeError("this spreadsheet has no workbook inside")
    pr = book.find("s:workbookPr", NS)
    epoch = dt.datetime(1904, 1, 1) if pr is not None and pr.get("date1904") in ("1", "true") \
        else dt.datetime(1899, 12, 30)
    strings = []
    sst = _xml(z, "xl/sharedStrings.xml")
    for si in (sst if sst is not None else []):
        strings.append("".join(t.text or "" for t in si.iter(f"{{{NS['s']}}}t") if not _in_phonetic(si, t)))
    dates = _date_styles(z)
    rels = _rels(z, "xl/workbook.xml")
    sheets = book.findall("s:sheets/s:sheet", NS)
    out = [f"{len(sheets)} sheet{'s' * (len(sheets) != 1)}: " + ", ".join(s.get("name") for s in sheets)]
    for s in sheets:
        target = rels.get(s.get(f"{{{NS['r']}}}id"), "")
        root = _xml(z, target)
        if root is None:
            out += ["", f"## Sheet \"{s.get('name')}\" (not a worksheet: a chart or macro sheet)"]
            continue
        rows, width = [], 0
        for row in root.iterfind("s:sheetData/s:row", NS):
            cells = {}
            for c in row.iterfind("s:c", NS):
                t, v = c.get("t"), c.find("s:v", NS)
                if t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(f"{{{NS['s']}}}t"))
                elif v is None or v.text is None:
                    continue
                elif t == "s":
                    val = strings[int(v.text)] if int(v.text) < len(strings) else ""
                elif t == "b":
                    val = "TRUE" if v.text == "1" else "FALSE"
                elif t in ("str", "e"):
                    val = v.text
                else:
                    val = _number(v.text, int(c.get("s", 0)) in dates, epoch)
                val = val.replace("\t", " ").replace("\r", "").replace("\n", " ⏎ ")
                if len(val) > MAX_CELL:
                    val = val[:MAX_CELL] + "…"
                if val != "":
                    cells[_col(c.get("r") or _letters(len(cells) + 1))] = val
            if cells:
                width = max(width, max(cells))
                rows.append((int(row.get("r", len(rows) + 1)), cells))
        merged = len(root.findall("s:mergeCells/s:mergeCell", NS))
        out += ["", f"## Sheet \"{s.get('name')}\": {len(rows)} rows with data, columns A-{_letters(width) or 'A'}"
                + (f", {merged} merged ranges (a merged value shows only in its first cell)" if merged else "")]
        if rows:
            out.append("row\t" + "\t".join(_letters(i) for i in range(1, width + 1)))
            out += [f"{n}\t" + "\t".join(cells.get(i, "") for i in range(1, width + 1)).rstrip("\t")
                    for n, cells in rows]
    if len(out) > 200:                  # a long workbook: where each sheet starts, to jump there with offset
        starts = [f'"{l[10:l.index(chr(34), 10)]}" at line {i + 1}' for i, l in enumerate(out) if l.startswith("## Sheet ")]
        out[0] += f". {len(out)} lines in all; sheets start: " + ", ".join(starts)
    return out


def _in_phonetic(si, t) -> bool:
    rph = si.findall("s:rPh", NS)
    return any(t in list(r.iter()) for r in rph)


# ---------- documents ----------

def _doc(z) -> list[str]:
    root = _xml(z, "word/document.xml")
    if root is None:
        raise OfficeError("this document has no body inside")
    body = root.find("w:body", NS)
    out: list[str] = []
    for el in body:
        tag = el.tag.split("}")[1]
        if tag == "p":
            out.append(_para(el))
        elif tag == "tbl":
            out.append("")
            for tr in el.iterfind("w:tr", NS):
                cells = [" ".join(filter(None, (_para(p) for p in tc.iterfind(".//w:p", NS))))
                         for tc in tr.iterfind("w:tc", NS)]
                out.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
            out.append("")
    while out and not out[-1]:
        out.pop()
    return out or ["(the document has no text)"]


def _para(p) -> str:
    w = f"{{{NS['w']}}}"
    text = ""
    for el in p.iter():
        if el.tag == w + "t":
            text += el.text or ""
        elif el.tag == w + "tab":
            text += "\t"
        elif el.tag in (w + "br", w + "cr"):
            text += "\n"
    style = p.find("w:pPr/w:pStyle", NS)
    name = (style.get(w + "val") or "") if style is not None else ""
    m = re.match(r"(?i)heading\s*(\d)", name)
    if m and text.strip():
        return "#" * int(m.group(1)) + " " + text
    if p.find("w:pPr/w:numPr", NS) is not None and text.strip():
        return "- " + text.lstrip()
    return text


# ---------- slides ----------

def _slides(z) -> list[str]:
    pres = _xml(z, "ppt/presentation.xml")
    rels = _rels(z, "ppt/presentation.xml")
    order = [rels.get(s.get(f"{{{NS['r']}}}id")) for s in pres.iterfind(".//{*}sldId")] if pres is not None else []
    order = [o for o in order if o] or sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                                               key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group()))
    out = [f"{len(order)} slides"]
    for i, name in enumerate(order, 1):
        root = _xml(z, name)
        out += ["", f"## Slide {i}"]
        if root is None:
            continue
        for p in root.iter(f"{{{NS['a']}}}p"):
            t = "".join(x.text or "" for x in p.iter(f"{{{NS['a']}}}t"))
            if t.strip():
                out.append(t)
        notes = [v for k, v in _rels(z, name).items() if "notesSlide" in v]
        if notes and (nr := _xml(z, notes[0])) is not None:
            said = [t for p in nr.iter(f"{{{NS['a']}}}p")
                    if (t := "".join(x.text or "" for x in p.iter(f"{{{NS['a']}}}t"))).strip() and not t.strip().isdigit()]
            if said:
                out.append("Notes: " + " ".join(said))
    return out
