import io
import os
import posixpath
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
import zipfile
from lxml import etree
from PIL import Image, ImageOps
from .models import CompressionOptions, CompressionResult, SUPPORTED_EXTENSIONS
from .redactor import redact_openxml_entries


_COM_LOCK = threading.Lock()
_RASTER_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _has_transparency(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA"):
        rgba = img.convert("RGBA")
        alpha_min, _ = rgba.getchannel("A").getextrema()
        return alpha_min < 250
    if img.mode == "P" and "transparency" in img.info:
        rgba = img.convert("RGBA")
        alpha_min, _ = rgba.getchannel("A").getextrema()
        return alpha_min < 250
    return False


def _convert_legacy_via_libreoffice(raw_bytes: bytes, ext: str, soffice_bin: str) -> tuple[bytes, str]:
    out_ext = f"{ext}x"
    target_fmt = out_ext.lstrip(".")
    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.abspath(os.path.join(tmpdir, f"input{ext}"))
        out_path = os.path.abspath(os.path.join(tmpdir, f"input{out_ext}"))
        profile_dir = os.path.abspath(os.path.join(tmpdir, "lo_profile"))
        os.makedirs(profile_dir, exist_ok=True)
        with open(in_path, "wb") as f:
            f.write(raw_bytes)

        profile_uri = "file:///" + profile_dir.replace("\\", "/").lstrip("/")
        cmd = [
            soffice_bin,
            "--headless",
            "--nologo",
            "--nofirststartwizard",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            target_fmt,
            "--outdir",
            tmpdir,
            in_path,
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except Exception as exc:
            raise ValueError(
                f"Gagal mengonversi file {ext} melalui LibreOffice. Pastikan file tidak rusak atau terkunci sandi."
            ) from exc

        if not os.path.exists(out_path):
            raise ValueError(f"Gagal mengonversi file {ext} ke {out_ext}.")

        with open(out_path, "rb") as f:
            return f.read(), out_ext


def _convert_legacy_to_openxml(raw_bytes: bytes, ext: str) -> tuple[bytes, str]:
    soffice_bin = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice_bin:
        return _convert_legacy_via_libreoffice(raw_bytes, ext, soffice_bin)

    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise ValueError(
            f"Format {ext} memerlukan LibreOffice atau Microsoft Office, atau simpan sebagai {ext}x terlebih dahulu."
        ) from exc

    with _COM_LOCK:
        pythoncom.CoInitialize()
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                in_path = os.path.abspath(os.path.join(tmpdir, f"input{ext}"))
                out_ext = f"{ext}x"
                out_path = os.path.abspath(os.path.join(tmpdir, f"output{out_ext}"))
                with open(in_path, "wb") as f:
                    f.write(raw_bytes)

                if ext == ".doc":
                    app = win32com.client.DispatchEx("Word.Application")
                    app.Visible = False
                    app.DisplayAlerts = 0
                    doc = None
                    try:
                        doc = app.Documents.Open(
                            in_path,
                            ConfirmConversions=False,
                            ReadOnly=True,
                            AddToRecentFiles=False,
                        )
                        doc.SaveAs2(out_path, FileFormat=16)
                    finally:
                        if doc is not None:
                            doc.Close(False)
                        app.Quit()

                elif ext == ".xls":
                    app = win32com.client.DispatchEx("Excel.Application")
                    app.Visible = False
                    app.DisplayAlerts = False
                    wb = None
                    try:
                        wb = app.Workbooks.Open(in_path, UpdateLinks=0, ReadOnly=True)
                        wb.SaveAs(out_path, FileFormat=51)
                    finally:
                        if wb is not None:
                            wb.Close(False)
                        app.Quit()

                elif ext == ".ppt":
                    app = win32com.client.DispatchEx("PowerPoint.Application")
                    app.DisplayAlerts = 1
                    pres = None
                    try:
                        pres = app.Presentations.Open(in_path, ReadOnly=1, Untitled=0, WithWindow=0)
                        pres.SaveAs(out_path, FileFormat=24)
                    finally:
                        if pres is not None:
                            pres.Close()
                        app.Quit()
                else:
                    raise ValueError(f"Format {ext} tidak didukung.")

                if not os.path.exists(out_path):
                    raise ValueError(f"Gagal mengonversi file {ext} ke {out_ext}.")

                with open(out_path, "rb") as f:
                    return f.read(), out_ext
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(
                f"Gagal memproses file lawas ({ext}). Pastikan file tidak terkunci sandi atau simpan sebagai {ext}x."
            ) from exc
        finally:
            pythoncom.CoUninitialize()


def _resolve_owner_dir(rels_arcname: str) -> str:
    parent = posixpath.dirname(rels_arcname)
    if posixpath.basename(parent) == "_rels":
        return posixpath.dirname(parent)
    return parent


def _update_rels_bytes(rels_bytes: bytes, rels_arcname: str, renamed_map: dict[str, str]) -> bytes:
    try:
        parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False)
        root = etree.fromstring(rels_bytes, parser=parser)
    except Exception:
        return rels_bytes

    owner_dir = _resolve_owner_dir(rels_arcname)
    changed = False

    for elem in root.iter():
        if not str(elem.tag).endswith("Relationship"):
            continue
        if elem.get("TargetMode", "").lower() == "external":
            continue
        target = elem.get("Target")
        if not target:
            continue

        frag = ""
        base_target = target
        if "#" in target:
            base_target, frag_part = target.split("#", 1)
            frag = "#" + frag_part

        unquoted = urllib.parse.unquote(base_target)
        if unquoted.startswith("/"):
            resolved = posixpath.normpath(unquoted.lstrip("/"))
        else:
            resolved = posixpath.normpath(posixpath.join(owner_dir, unquoted))

        if resolved in renamed_map:
            new_arc = renamed_map[resolved]
            new_basename = posixpath.basename(new_arc)
            target_dir = posixpath.dirname(unquoted)
            if unquoted.startswith("/"):
                updated_target = "/" + new_arc
            elif target_dir:
                updated_target = f"{target_dir}/{new_basename}"
            else:
                updated_target = new_basename
            elem.set("Target", updated_target + frag)
            changed = True

    if not changed:
        return rels_bytes

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _update_content_types(
    ct_bytes: bytes,
    renamed_map: dict[str, str],
    needed_defaults: set[tuple[str, str]],
) -> bytes:
    try:
        parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False)
        root = etree.fromstring(ct_bytes, parser=parser)
    except Exception:
        return ct_bytes

    existing_exts: set[str] = set()
    changed = False

    for elem in root:
        tag_local = etree.QName(elem.tag).localname
        if tag_local == "Default":
            ext_attr = (elem.get("Extension") or "").lower()
            if ext_attr:
                existing_exts.add(ext_attr)
        elif tag_local == "Override":
            part_name = elem.get("PartName") or ""
            stripped = part_name.lstrip("/")
            if stripped in renamed_map:
                new_arc = renamed_map[stripped]
                new_ext = posixpath.splitext(new_arc)[1].lower()
                elem.set("PartName", "/" + new_arc)
                if new_ext == ".jpg":
                    elem.set("ContentType", "image/jpeg")
                elif new_ext == ".png":
                    elem.set("ContentType", "image/png")
                changed = True

    for req_ext, mime_type in needed_defaults:
        if req_ext.lower() not in existing_exts:
            default_elem = etree.SubElement(root, f"{{{_CT_NS}}}Default")
            default_elem.set("Extension", req_ext)
            default_elem.set("ContentType", mime_type)
            existing_exts.add(req_ext.lower())
            changed = True

    if not changed:
        return ct_bytes

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _compress_thumbnail(data: bytes, ext: str) -> bytes:
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((96, 96), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            if ext in (".jpg", ".jpeg"):
                img.convert("RGB").save(buf, format="JPEG", quality=45, optimize=True)
            elif ext == ".png":
                img.save(buf, format="PNG", optimize=True, compress_level=9)
            else:
                return data
            out = buf.getvalue()
            return out if len(out) < len(data) else data
    except Exception:
        return data


def _compress_media_image(
    data: bytes,
    orig_ext: str,
    quality: int,
    max_dim: int,
    grayscale: bool,
) -> tuple[bytes, str] | None:
    try:
        with Image.open(io.BytesIO(data)) as raw_img:
            if getattr(raw_img, "is_animated", False) and getattr(raw_img, "n_frames", 1) > 1:
                return None

            img = ImageOps.exif_transpose(raw_img)
            w, h = img.size
            if max(w, h) > max_dim:
                scale = max_dim / float(max(w, h))
                new_w = max(1, int(round(w * scale)))
                new_h = max(1, int(round(h * scale)))
                img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

            has_alpha = _has_transparency(img)
            clamped_q = max(10, min(95, int(quality)))

            if has_alpha:
                rgba = img.convert("RGBA")
                if grayscale:
                    gray_alpha = rgba.convert("LA").convert("RGBA")
                    rgba = gray_alpha
                colors = (
                    256 if clamped_q >= 80
                    else 192 if clamped_q >= 60
                    else 128 if clamped_q >= 40
                    else 64
                )
                quantized = rgba.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
                buf = io.BytesIO()
                quantized.save(buf, format="PNG", optimize=True, compress_level=9)
                out = buf.getvalue()
                if len(out) < len(data):
                    return out, ".png"
                return None

            target_mode = "L" if grayscale else "RGB"
            converted = img.convert(target_mode)
            buf = io.BytesIO()
            subsampling = 0 if clamped_q >= 82 else 2
            converted.save(
                buf,
                format="JPEG",
                quality=clamped_q,
                optimize=True,
                progressive=True,
                subsampling=subsampling,
            )
            jpg_bytes = buf.getvalue()

            if orig_ext == ".png":
                png_buf = io.BytesIO()
                colors = 256 if clamped_q >= 70 else 128
                pal = converted.convert("RGB").quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
                pal.save(png_buf, format="PNG", optimize=True, compress_level=9)
                png_bytes = png_buf.getvalue()
                if len(png_bytes) <= len(jpg_bytes) and len(png_bytes) < len(data):
                    return png_bytes, ".png"

            if len(jpg_bytes) < len(data):
                return jpg_bytes, ".jpg"
            return None
    except Exception:
        return None


def _compress_openxml_once(
    raw_bytes: bytes,
    ext: str,
    quality: int,
    max_dpi: int,
    grayscale: bool,
    strip_metadata: bool,
    depth: int = 0,
    redact_terms: list[str] | None = None,
) -> tuple[bytes, int]:
    if not zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        raise ValueError("File dokumen Office rusak, terenkripsi sandi, atau format tidak valid.")

    ordered_names: list[str] = []
    entries: dict[str, bytes] = {}

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zin:
        for info in zin.infolist():
            if info.is_dir():
                continue
            ordered_names.append(info.filename)
            entries[info.filename] = zin.read(info.filename)

    multiplier = 12.0 if ext == ".pptx" else 10.5
    max_dim = max(420, int(round(max_dpi * multiplier)))

    existing_names = set(ordered_names)
    renamed_map: dict[str, str] = {}
    needed_defaults: set[tuple[str, str]] = set()
    opt_counter = 1

    for arcname in list(ordered_names):
        lower_arc = arcname.lower()
        item_ext = posixpath.splitext(lower_arc)[1]
        data = entries[arcname]

        if strip_metadata and lower_arc.startswith("docprops/thumbnail") and item_ext in (".jpg", ".jpeg", ".png"):
            entries[arcname] = _compress_thumbnail(data, item_ext)
            continue

        if depth < 2 and "/embeddings/" in f"/{lower_arc}" and item_ext in (".docx", ".xlsx", ".pptx"):
            try:
                emb_comp, _ = _compress_openxml_once(
                    data,
                    ext=item_ext,
                    quality=quality,
                    max_dpi=max_dpi,
                    grayscale=grayscale,
                    strip_metadata=strip_metadata,
                    depth=depth + 1,
                    redact_terms=redact_terms,
                )
                if len(emb_comp) < len(data) or redact_terms:
                    entries[arcname] = emb_comp
            except Exception:
                pass
            continue

        if "/media/" in f"/{lower_arc}" and item_ext in _RASTER_EXTS:
            res = _compress_media_image(
                data=data,
                orig_ext=item_ext,
                quality=quality,
                max_dim=max_dim,
                grayscale=grayscale,
            )
            if res is None:
                continue
            new_bytes, new_ext = res
            same_format = (
                item_ext == new_ext
                or (item_ext in (".jpg", ".jpeg") and new_ext in (".jpg", ".jpeg"))
            )
            if same_format:
                entries[arcname] = new_bytes
            else:
                folder = posixpath.dirname(arcname)
                while True:
                    cand_name = f"{folder}/opt_{opt_counter}{new_ext}" if folder else f"opt_{opt_counter}{new_ext}"
                    opt_counter += 1
                    if cand_name not in existing_names:
                        break
                existing_names.add(cand_name)
                renamed_map[arcname] = cand_name
                entries[cand_name] = new_bytes
                del entries[arcname]
                idx = ordered_names.index(arcname)
                ordered_names[idx] = cand_name
                if new_ext == ".jpg":
                    needed_defaults.add(("jpg", "image/jpeg"))
                elif new_ext == ".png":
                    needed_defaults.add(("png", "image/png"))

    if renamed_map:
        for arcname in list(ordered_names):
            if arcname.lower().endswith(".rels"):
                entries[arcname] = _update_rels_bytes(entries[arcname], arcname, renamed_map)
        if "[Content_Types].xml" in entries:
            entries["[Content_Types].xml"] = _update_content_types(
                entries["[Content_Types].xml"],
                renamed_map,
                needed_defaults,
            )

    redacted_hits = redact_openxml_entries(entries, redact_terms) if redact_terms else 0

    priority = ["[Content_Types].xml", "_rels/.rels"]
    final_order = [n for n in priority if n in entries] + [n for n in ordered_names if n not in priority and n in entries]

    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for name in final_order:
            zout.writestr(name, entries[name])

    return out_buf.getvalue(), redacted_hits


def compress_office(raw_bytes: bytes, ext: str, options: CompressionOptions) -> CompressionResult:
    orig_size = len(raw_bytes)
    ext = ext.lower()
    category = SUPPORTED_EXTENSIONS.get(ext, "office")
    notes: list[str] = []

    converted_legacy = False
    working_bytes = raw_bytes
    working_ext = ext

    if ext in (".doc", ".xls", ".ppt"):
        working_bytes, working_ext = _convert_legacy_to_openxml(raw_bytes, ext)
        converted_legacy = True
        notes.append(f"Format lawas ({ext}) dikonversi otomatis ke format OpenXML ({working_ext}) agar jauh lebih hemat ruang.")

    def _finalize(
        candidate: bytes,
        iters: int,
        target_reached: bool | None,
        q: int,
        dpi: int,
        redacted_count: int = 0,
    ) -> CompressionResult:
        if redacted_count > 0:
            notes.append(f"{redacted_count} bagian data kredensial berhasil disensor.")
        if not converted_legacy and redacted_count == 0 and len(candidate) >= orig_size:
            final_b = raw_bytes
            final_ext = ext
            notes.append("Dokumen sudah berada pada kompresi optimal sehingga ukuran asli dipertahankan.")
        else:
            final_b = candidate
            final_ext = working_ext

        comp_size = len(final_b)
        saved = max(0, orig_size - comp_size)
        pct = round((saved / orig_size) * 100, 2) if orig_size > 0 else 0.0
        return CompressionResult(
            output_bytes=final_b,
            output_extension=final_ext,
            category=category,
            original_size=orig_size,
            compressed_size=comp_size,
            saved_bytes=saved,
            reduction_percent=pct,
            iterations=iters,
            target_reached=target_reached,
            applied_quality=q,
            applied_dpi=dpi,
            redacted_count=redacted_count,
            notes=notes,
        )

    if options.mode != "target" or not options.target_size_kb:
        quality, dpi = options.resolved_quality_and_dpi()
        comp_bytes, red_hits = _compress_openxml_once(
            working_bytes,
            ext=working_ext,
            quality=quality,
            max_dpi=dpi,
            grayscale=options.grayscale,
            strip_metadata=options.strip_metadata,
            redact_terms=options.redact_terms,
        )
        return _finalize(comp_bytes, 1, None, quality, dpi, red_hits)

    target_bytes = max(1024, int(round(options.target_size_kb * 1024)))
    iterations = 0

    gentle_q, gentle_dpi = 85, 210
    gentle_out, gentle_hits = _compress_openxml_once(
        working_bytes,
        ext=working_ext,
        quality=gentle_q,
        max_dpi=gentle_dpi,
        grayscale=options.grayscale,
        strip_metadata=options.strip_metadata,
        redact_terms=options.redact_terms,
    )
    iterations += 1

    if len(gentle_out) <= target_bytes:
        return _finalize(gentle_out, iterations, True, gentle_q, gentle_dpi, gentle_hits)

    min_q, min_dpi = 12, 42
    min_out, min_hits = _compress_openxml_once(
        working_bytes,
        ext=working_ext,
        quality=min_q,
        max_dpi=min_dpi,
        grayscale=options.grayscale,
        strip_metadata=True,
        redact_terms=options.redact_terms,
    )
    iterations += 1

    if len(min_out) > target_bytes:
        notes.append("Seluruh gambar dan XML telah dikompres maksimal namun konten teks/struktur melebihi batas target.")
        return _finalize(min_out, iterations, False, min_q, min_dpi, min_hits)

    best_bytes = min_out
    best_hits = min_hits
    best_q, best_dpi = min_q, min_dpi
    low, high = 0.0, 1.0
    for _ in range(5):
        mid = (low + high) / 2.0
        cand_q = int(round(min_q + mid * (gentle_q - min_q)))
        cand_dpi = int(round(min_dpi + mid * (gentle_dpi - min_dpi)))
        cand_out, cand_hits = _compress_openxml_once(
            working_bytes,
            ext=working_ext,
            quality=cand_q,
            max_dpi=cand_dpi,
            grayscale=options.grayscale,
            strip_metadata=True,
            redact_terms=options.redact_terms,
        )
        iterations += 1
        if len(cand_out) <= target_bytes:
            best_bytes = cand_out
            best_hits = cand_hits
            best_q, best_dpi = cand_q, cand_dpi
            low = mid
        else:
            high = mid

    return _finalize(best_bytes, iterations, True, best_q, best_dpi, best_hits)
