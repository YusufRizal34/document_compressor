import io
import os
import re
import zipfile
from lxml import etree
import pymupdf
from .models import SUPPORTED_EXTENSIONS

STANDALONE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Email", re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")),
    ("API Key / Token", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z\-_]{35}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|Bearer\s+[A-Za-z0-9\-_\.=]{16,})\b")),
    ("IP Address", re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?::\d{2,5})?\b")),
    ("NPWP", re.compile(r"\b\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}\b")),
    ("NIK / KTP", re.compile(r"\b\d{16}\b")),
    ("Telepon / HP", re.compile(r"(?<!\d)(?:(?:\+62|62|0)[\s.-]?8[1-9][0-9\-\.\s]{6,13}|\(0\d{2,3}\)\s?\d{5,9})(?!\d)")),
    ("Kartu / Rekening", re.compile(r"\b(?:\d{4}[-\s]){3}\d{4}\b")),
]

LABELED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Password / Secret",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|pass|kata\s+sandi|sandi|secret|api[\s_-]?key|access[\s_-]?token|auth[\s_-]?token|client[\s_-]?secret|private[\s_-]?key|pin|otp)\s*(?:[:=\t|]+\s*|\r?\n\s*)([^\s,;\"'|\r\n]{3,})"
        ),
    ),
    (
        "Username / Login",
        re.compile(
            r"(?i)\b(?:username|user[\s_-]?name|user[\s_-]?id|login|akun|id\s+pengguna)\s*(?:[:=\t|]+\s*|\r?\n\s*)([^\s,;\"'|\r\n]{3,})"
        ),
    ),
    (
        "No. Rekening / ID",
        re.compile(
            r"(?i)\b(?:no\.?\s*rek(?:ening)?|rekening|account\s*(?:no\.?|number)|nip|nim|no\.?\s*ktp|no\.?\s*sim|no\.?\s*hp|no\.?\s*telp(?:on)?|telepon)\s*(?:[:=#\t|]+\s*|\r?\n\s*)([A-Za-z0-9\-\.\+]{5,28})"
        ),
    ),
    (
        "Host / Database URL",
        re.compile(
            r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp|mssql)://[^\s,;\"'\r\n]+"
        ),
    ),
]

_IGNORED_LABELED_VALUES = {
    ":", "=", "-", "--", "n/a", "na", "null", "none", "true", "false",
    "password", "username", "email", "secret", "token", "rekening", "nik", "ktp",
}

_OFFICE_TEXT_PREFIXES = (
    "word/document.xml",
    "word/header",
    "word/footer",
    "xl/sharedstrings.xml",
    "xl/worksheets/",
    "ppt/slides/",
    "ppt/notesslides/",
)

_PREVIEW_CHAR_LIMIT = 20000


def _is_office_text_part(arcname: str) -> bool:
    low = arcname.lower()
    if not low.endswith(".xml"):
        return False
    return any(low.startswith(p) for p in _OFFICE_TEXT_PREFIXES)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("File PDF terkunci kata sandi dan tidak dapat dipindai.")
        pages = []
        for idx, page in enumerate(doc, start=1):
            page_txt = page.get_text("text").strip()
            if page_txt:
                pages.append(f"--- Halaman {idx} ---\n{page_txt}")
        return "\n\n".join(pages)
    finally:
        doc.close()


def _extract_xlsx_text(zin: zipfile.ZipFile, parser: etree.XMLParser) -> str:
    shared_strings: list[str] = []
    for info in zin.infolist():
        if info.filename.lower() == "xl/sharedstrings.xml":
            try:
                root = etree.fromstring(zin.read(info.filename), parser=parser)
                for si in root.iter():
                    if etree.QName(si.tag).localname == "si":
                        txt = "".join(
                            t.text for t in si.iter()
                            if etree.QName(t.tag).localname == "t" and t.text
                        )
                        shared_strings.append(txt)
            except Exception:
                pass
            break

    lines: list[str] = []
    sheet_names = sorted(
        info.filename for info in zin.infolist()
        if not info.is_dir() and info.filename.lower().startswith("xl/worksheets/") and info.filename.lower().endswith(".xml")
    )
    for sheet_idx, sname in enumerate(sheet_names, start=1):
        try:
            root = etree.fromstring(zin.read(sname), parser=parser)
        except Exception:
            continue
        sheet_lines: list[str] = []
        for row in root.iter():
            if etree.QName(row.tag).localname != "row":
                continue
            cell_vals: list[str] = []
            for c in row:
                if etree.QName(c.tag).localname != "c":
                    continue
                ctype = c.get("t", "")
                val = ""
                if ctype == "s":
                    for child in c:
                        if etree.QName(child.tag).localname == "v" and child.text:
                            try:
                                idx = int(child.text.strip())
                                if 0 <= idx < len(shared_strings):
                                    val = shared_strings[idx]
                            except ValueError:
                                val = child.text
                elif ctype == "inlineStr":
                    val = "".join(
                        t.text for t in c.iter()
                        if etree.QName(t.tag).localname == "t" and t.text
                    )
                else:
                    for child in c:
                        if etree.QName(child.tag).localname == "v" and child.text:
                            val = child.text
                val = val.strip()
                if val:
                    cell_vals.append(val)
            if cell_vals:
                sheet_lines.append(" | ".join(cell_vals))
        if sheet_lines:
            lines.append(f"--- Sheet {sheet_idx} ---\n" + "\n".join(sheet_lines))

    return "\n\n".join(lines)


def _extract_openxml_text(raw_bytes: bytes, ext: str) -> str:
    if not zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        raise ValueError("File dokumen Office rusak atau terenkripsi sandi.")
    parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False)
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zin:
        if ext == ".xlsx":
            return _extract_xlsx_text(zin, parser)

        lines: list[str] = []
        for info in zin.infolist():
            if info.is_dir() or not _is_office_text_part(info.filename):
                continue
            try:
                root = etree.fromstring(zin.read(info.filename), parser=parser)
                visited_p: set[int] = set()
                for elem in root.iter():
                    local = etree.QName(elem.tag).localname
                    if local == "tr":
                        row_cells: list[str] = []
                        for tc in elem:
                            if etree.QName(tc.tag).localname != "tc":
                                continue
                            cell_parts: list[str] = []
                            for p in tc.iter():
                                if etree.QName(p.tag).localname == "p":
                                    visited_p.add(id(p))
                                    joined = "".join(
                                        t.text for t in p.iter()
                                        if etree.QName(t.tag).localname == "t" and t.text
                                    ).strip()
                                    if joined:
                                        cell_parts.append(joined)
                            if cell_parts:
                                row_cells.append(" ".join(cell_parts))
                        if row_cells:
                            lines.append(" | ".join(row_cells))
                    elif local == "p" and id(elem) not in visited_p:
                        joined = "".join(
                            t.text for t in elem.iter()
                            if etree.QName(t.tag).localname == "t" and t.text
                        ).strip()
                        if joined:
                            lines.append(joined)
            except Exception:
                continue
        return "\n".join(lines)


def scan_credentials(filename: str, raw_bytes: bytes) -> dict:
    from .office_engine import _convert_legacy_to_openxml

    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return {"matches": [], "preview_text": "", "truncated": False}

    if ext == ".pdf":
        text = _extract_pdf_text(raw_bytes)
    else:
        working = raw_bytes
        working_ext = ext
        if ext in (".doc", ".xls", ".ppt"):
            working, working_ext = _convert_legacy_to_openxml(raw_bytes, ext)
        text = _extract_openxml_text(working, working_ext)

    found: dict[str, dict] = {}

    def _add_match(val: str, category: str) -> None:
        cleaned = val.strip()
        if not cleaned or len(cleaned) < 3:
            return
        key = cleaned.lower()
        if key in found:
            found[key]["count"] += 1
        else:
            found[key] = {
                "text": cleaned,
                "category": category,
                "count": 1,
            }

    for category, pattern in STANDALONE_PATTERNS:
        for match in pattern.finditer(text):
            _add_match(match.group(0), category)

    for category, pattern in LABELED_PATTERNS:
        for match in pattern.finditer(text):
            val = match.group(1) if match.lastindex else match.group(0)
            val = val.strip().strip(":=|,;")
            if not val or val.lower() in _IGNORED_LABELED_VALUES:
                continue
            _add_match(val, category)

    matches = sorted(found.values(), key=lambda x: (x["category"], x["text"].lower()))
    truncated = len(text) > _PREVIEW_CHAR_LIMIT
    preview_text = text[:_PREVIEW_CHAR_LIMIT]
    return {
        "matches": matches,
        "preview_text": preview_text,
        "truncated": truncated,
    }


def normalize_redact_terms(terms: list[str] | None) -> list[str]:
    if not terms:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in terms:
        raw_str = (raw or "").strip()
        if not raw_str:
            continue
        parts = [p.strip() for p in raw_str.splitlines() if p.strip()]
        candidates = [raw_str] + parts if len(parts) > 1 else [raw_str]
        for val in candidates:
            key = val.lower()
            if key not in seen:
                seen.add(key)
                cleaned.append(val)
    cleaned.sort(key=len, reverse=True)
    return cleaned


def redact_pdf_bytes(pdf_bytes: bytes, terms: list[str]) -> tuple[bytes, int]:
    cleaned = normalize_redact_terms(terms)
    if not cleaned:
        return pdf_bytes, 0

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    total_hits = 0
    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("File PDF terkunci kata sandi dan tidak dapat disensor.")

        for page in doc:
            page_hits = 0
            for term in cleaned:
                rects = page.search_for(term)
                if not rects and " " in term:
                    compact = " ".join(term.split())
                    if compact != term:
                        rects = page.search_for(compact)
                for rect in rects:
                    page.add_redact_annot(rect, fill=(0, 0, 0))
                    page_hits += 1
            if page_hits > 0:
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
                total_hits += page_hits

        if total_hits == 0:
            return pdf_bytes, 0

        out = doc.tobytes(garbage=3, deflate=True)
        return out, total_hits
    finally:
        doc.close()


def _mask_match(m: re.Match[str]) -> str:
    return "█" * min(max(len(m.group(0)), 4), 16)


def _redact_paragraph_runs(container: etree._Element, pattern: re.Pattern[str]) -> int:
    t_nodes = [el for el in container.iter() if etree.QName(el.tag).localname == "t" and el.text]
    if not t_nodes:
        return 0
    full_text = "".join(el.text for el in t_nodes)
    new_text, count = pattern.subn(_mask_match, full_text)
    if count == 0:
        return 0
    t_nodes[0].text = new_text
    for el in t_nodes[1:]:
        el.text = ""
    return count


def _redact_xlsx_worksheet(root: etree._Element, pattern: re.Pattern[str]) -> int:
    hits = 0
    ns = etree.QName(root.tag).namespace
    ns_prefix = f"{{{ns}}}" if ns else ""

    for c in list(root.iter()):
        if etree.QName(c.tag).localname != "c":
            continue
        ctype = c.get("t", "")
        if ctype == "s":
            continue
        if ctype == "inlineStr":
            hits += _redact_paragraph_runs(c, pattern)
            continue
        v_elem = None
        for child in c:
            if etree.QName(child.tag).localname == "v":
                v_elem = child
                break
        if v_elem is None or not v_elem.text:
            continue
        new_text, count = pattern.subn(_mask_match, v_elem.text)
        if count > 0:
            hits += count
            c.set("t", "inlineStr")
            c.remove(v_elem)
            is_elem = etree.SubElement(c, f"{ns_prefix}is")
            t_elem = etree.SubElement(is_elem, f"{ns_prefix}t")
            t_elem.text = new_text
    return hits


def redact_openxml_entries(entries: dict[str, bytes], terms: list[str]) -> int:
    cleaned = normalize_redact_terms(terms)
    if not cleaned:
        return 0

    pattern = re.compile("|".join(re.escape(t) for t in cleaned), re.IGNORECASE)
    parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False)
    total_hits = 0

    for arcname, data in list(entries.items()):
        if not _is_office_text_part(arcname):
            continue
        try:
            root = etree.fromstring(data, parser=parser)
        except Exception:
            continue

        changed = False
        low = arcname.lower()
        if low.startswith("xl/worksheets/"):
            hits = _redact_xlsx_worksheet(root, pattern)
            if hits > 0:
                total_hits += hits
                changed = True
        else:
            for elem in root.iter():
                local = etree.QName(elem.tag).localname
                if local in ("p", "si"):
                    hits = _redact_paragraph_runs(elem, pattern)
                    if hits > 0:
                        total_hits += hits
                        changed = True

        if changed:
            entries[arcname] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    return total_hits
