import io
import pymupdf
from PIL import Image
from .models import CompressionOptions, CompressionResult
from .redactor import redact_pdf_bytes


def _compress_pdf_vector(
    pdf_bytes: bytes,
    quality: int,
    max_dpi: int,
    grayscale: bool,
    strip_metadata: bool,
) -> bytes:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("File PDF terkunci kata sandi dan tidak dapat dikompres.")

        if strip_metadata:
            doc.set_metadata({})
            try:
                doc.scrub(
                    attached_files=False,
                    clean_pages=True,
                    embedded_files=False,
                    hidden_text=False,
                    javascript=False,
                    metadata=True,
                    redactions=False,
                    remove_links=False,
                    reset_fields=False,
                    reset_responses=False,
                    thumbnails=True,
                    xml_metadata=True,
                )
            except Exception:
                pass

        dpi_target = max(36, min(300, int(max_dpi)))
        dpi_threshold = max(dpi_target + 5, int(dpi_target * 1.08))
        clamped_quality = max(10, min(95, int(quality)))

        try:
            doc.rewrite_images(
                dpi_threshold=dpi_threshold,
                dpi_target=dpi_target,
                quality=clamped_quality,
                lossy=True,
                lossless=True,
                bitonal=True,
                color=True,
                gray=True,
                set_to_gray=bool(grayscale),
            )
        except Exception:
            pass

        try:
            doc.subset_fonts()
        except Exception:
            pass

        return doc.tobytes(
            garbage=4,
            clean=True,
            deflate=True,
            deflate_images=True,
            deflate_fonts=True,
            use_objstms=1,
            compression_effort=100,
        )
    finally:
        doc.close()


def _compress_pdf_raster(
    pdf_bytes: bytes,
    quality: int,
    max_dpi: int,
    grayscale: bool,
) -> bytes:
    src = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    if src.is_encrypted and not src.authenticate(""):
        src.close()
        raise ValueError("File PDF terkunci kata sandi dan tidak dapat dikompres.")

    out_doc = pymupdf.open()
    dpi = max(42, min(200, int(max_dpi)))
    clamped_quality = max(10, min(90, int(quality)))
    colorspace = pymupdf.csGRAY if grayscale else pymupdf.csRGB

    try:
        for page in src:
            rect = page.rect
            pix = page.get_pixmap(dpi=dpi, colorspace=colorspace, alpha=False)
            mode = "L" if grayscale else "RGB"
            img = Image.frombytes(mode, (pix.width, pix.height), pix.samples)
            img_buf = io.BytesIO()
            img.save(
                img_buf,
                format="JPEG",
                quality=clamped_quality,
                optimize=True,
                progressive=True,
            )
            new_page = out_doc.new_page(width=rect.width, height=rect.height)
            new_page.insert_image(rect, stream=img_buf.getvalue())

        out_doc.set_metadata({})
        return out_doc.tobytes(
            garbage=4,
            clean=True,
            deflate=True,
            deflate_images=True,
            use_objstms=1,
            compression_effort=100,
        )
    finally:
        out_doc.close()
        src.close()


def _build_result(
    original_bytes: bytes,
    candidate_bytes: bytes,
    iterations: int,
    target_reached: bool | None,
    applied_quality: int,
    applied_dpi: int,
    notes: list[str],
    redacted_count: int = 0,
    allow_keep_original: bool = True,
) -> CompressionResult:
    orig_size = len(original_bytes)
    if allow_keep_original and len(candidate_bytes) >= orig_size:
        final_bytes = original_bytes
        notes.append("File asli sudah sangat optimal sehingga ukuran asli dipertahankan.")
    else:
        final_bytes = candidate_bytes

    comp_size = len(final_bytes)
    saved = max(0, orig_size - comp_size)
    pct = round((saved / orig_size) * 100, 2) if orig_size > 0 else 0.0
    return CompressionResult(
        output_bytes=final_bytes,
        output_extension=".pdf",
        category="pdf",
        original_size=orig_size,
        compressed_size=comp_size,
        saved_bytes=saved,
        reduction_percent=pct,
        iterations=iterations,
        target_reached=target_reached,
        applied_quality=applied_quality,
        applied_dpi=applied_dpi,
        redacted_count=redacted_count,
        notes=notes,
    )


def compress_pdf(pdf_bytes: bytes, options: CompressionOptions) -> CompressionResult:
    orig_bytes = pdf_bytes
    orig_size = len(orig_bytes)
    notes: list[str] = []
    redacted_count = 0

    if options.redact_terms:
        pdf_bytes, redacted_count = redact_pdf_bytes(pdf_bytes, options.redact_terms)
        if redacted_count > 0:
            notes.append(f"{redacted_count} bagian data kredensial berhasil disensor.")

    allow_keep_original = redacted_count == 0

    if options.mode != "target" or not options.target_size_kb:
        quality, dpi = options.resolved_quality_and_dpi()
        best = _compress_pdf_vector(
            pdf_bytes,
            quality=quality,
            max_dpi=dpi,
            grayscale=options.grayscale,
            strip_metadata=options.strip_metadata,
        )
        iters = 1
        if options.allow_pdf_rasterize:
            raster_candidate = _compress_pdf_raster(
                pdf_bytes,
                quality=quality,
                max_dpi=dpi,
                grayscale=options.grayscale,
            )
            iters += 1
            if len(raster_candidate) < len(best):
                best = raster_candidate
                notes.append("Halaman PDF dirasterisasi untuk mencapai ukuran lebih kecil.")

        return _build_result(
            original_bytes=orig_bytes,
            candidate_bytes=best,
            iterations=iters,
            target_reached=None,
            applied_quality=quality,
            applied_dpi=dpi,
            notes=notes,
            redacted_count=redacted_count,
            allow_keep_original=allow_keep_original,
        )

    target_bytes = max(1024, int(round(options.target_size_kb * 1024)))
    iterations = 0

    gentle_q, gentle_dpi = 85, 210
    gentle_out = _compress_pdf_vector(
        pdf_bytes,
        quality=gentle_q,
        max_dpi=gentle_dpi,
        grayscale=options.grayscale,
        strip_metadata=options.strip_metadata,
    )
    iterations += 1

    if len(gentle_out) <= target_bytes or (allow_keep_original and orig_size <= target_bytes):
        best_out = gentle_out if (not allow_keep_original or len(gentle_out) < orig_size) else orig_bytes
        return _build_result(
            original_bytes=orig_bytes,
            candidate_bytes=best_out,
            iterations=iterations,
            target_reached=True,
            applied_quality=gentle_q,
            applied_dpi=gentle_dpi,
            notes=notes,
            redacted_count=redacted_count,
            allow_keep_original=allow_keep_original,
        )

    min_q, min_dpi = 12, 48
    min_vector_out = _compress_pdf_vector(
        pdf_bytes,
        quality=min_q,
        max_dpi=min_dpi,
        grayscale=options.grayscale,
        strip_metadata=True,
    )
    iterations += 1

    if len(min_vector_out) <= target_bytes:
        best_bytes = min_vector_out
        best_q, best_dpi = min_q, min_dpi
        low, high = 0.0, 1.0
        for _ in range(5):
            mid = (low + high) / 2.0
            cand_q = int(round(min_q + mid * (gentle_q - min_q)))
            cand_dpi = int(round(min_dpi + mid * (gentle_dpi - min_dpi)))
            cand_out = _compress_pdf_vector(
                pdf_bytes,
                quality=cand_q,
                max_dpi=cand_dpi,
                grayscale=options.grayscale,
                strip_metadata=True,
            )
            iterations += 1
            if len(cand_out) <= target_bytes:
                best_bytes = cand_out
                best_q, best_dpi = cand_q, cand_dpi
                low = mid
            else:
                high = mid

        return _build_result(
            original_bytes=orig_bytes,
            candidate_bytes=best_bytes,
            iterations=iterations,
            target_reached=True,
            applied_quality=best_q,
            applied_dpi=best_dpi,
            notes=notes,
            redacted_count=redacted_count,
            allow_keep_original=allow_keep_original,
        )

    if options.allow_pdf_rasterize:
        r_min_q, r_min_dpi = 14, 48
        r_max_q, r_max_dpi = 78, 160
        r_min_out = _compress_pdf_raster(
            pdf_bytes,
            quality=r_min_q,
            max_dpi=r_min_dpi,
            grayscale=options.grayscale,
        )
        iterations += 1

        if len(r_min_out) <= target_bytes:
            best_bytes = r_min_out
            best_q, best_dpi = r_min_q, r_min_dpi
            low, high = 0.0, 1.0
            for _ in range(5):
                mid = (low + high) / 2.0
                cand_q = int(round(r_min_q + mid * (r_max_q - r_min_q)))
                cand_dpi = int(round(r_min_dpi + mid * (r_max_dpi - r_min_dpi)))
                cand_out = _compress_pdf_raster(
                    pdf_bytes,
                    quality=cand_q,
                    max_dpi=cand_dpi,
                    grayscale=options.grayscale,
                )
                iterations += 1
                if len(cand_out) <= target_bytes:
                    best_bytes = cand_out
                    best_q, best_dpi = cand_q, cand_dpi
                    low = mid
                else:
                    high = mid

            notes.append("Target ukuran tercapai menggunakan mode rasterisasi halaman PDF.")
            return _build_result(
                original_bytes=orig_bytes,
                candidate_bytes=best_bytes,
                iterations=iterations,
                target_reached=True,
                applied_quality=best_q,
                applied_dpi=best_dpi,
                notes=notes,
                redacted_count=redacted_count,
                allow_keep_original=allow_keep_original,
            )

        smallest = r_min_out if len(r_min_out) < len(min_vector_out) else min_vector_out
        notes.append("Batas minimum kompresi telah dicapai namun target sangat kecil.")
        return _build_result(
            original_bytes=orig_bytes,
            candidate_bytes=smallest,
            iterations=iterations,
            target_reached=False,
            applied_quality=r_min_q,
            applied_dpi=r_min_dpi,
            notes=notes,
            redacted_count=redacted_count,
            allow_keep_original=allow_keep_original,
        )

    notes.append("Target belum tercapai tanpa rasterisasi; aktifkan opsi Rasterisasi PDF untuk hasil lebih ekstrem.")
    return _build_result(
        original_bytes=orig_bytes,
        candidate_bytes=min_vector_out,
        iterations=iterations,
        target_reached=False,
        applied_quality=min_q,
        applied_dpi=min_dpi,
        notes=notes,
        redacted_count=redacted_count,
        allow_keep_original=allow_keep_original,
    )
