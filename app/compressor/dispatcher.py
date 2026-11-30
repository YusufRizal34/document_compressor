import os
from .models import CompressionOptions, CompressionResult, SUPPORTED_EXTENSIONS
from .office_engine import compress_office
from .pdf_engine import compress_pdf


def compress_document(filename: str, raw_bytes: bytes, options: CompressionOptions) -> CompressionResult:
    if not raw_bytes:
        raise ValueError("File kosong dan tidak dapat diproses.")

    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS.keys()))
        raise ValueError(f"Format '{ext or 'tanpa ekstensi'}' belum didukung. Gunakan: {allowed}")

    if ext == ".pdf":
        return compress_pdf(raw_bytes, options)
    return compress_office(raw_bytes, ext, options)
