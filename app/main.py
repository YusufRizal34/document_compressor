import asyncio
from contextlib import asynccontextmanager
import io
import json
import mimetypes
import os
from pathlib import Path
import shutil
import tempfile
import time
from typing import Optional
import uuid
import zipfile

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .compressor.dispatcher import compress_document
from .compressor.models import CompressionOptions, SUPPORTED_EXTENSIONS
from .compressor.redactor import scan_credentials


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STORAGE_DIR = Path(tempfile.mkdtemp(prefix="doc_compressor_"))
TTL_SECONDS = 7200

_STORE: dict[str, dict] = {}

MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
}


class ZipDownloadRequest(BaseModel):
    file_ids: list[str]


def _cleanup_expired() -> None:
    now = time.time()
    expired = [fid for fid, meta in _STORE.items() if now - meta["created_at"] > TTL_SECONDS]
    for fid in expired:
        meta = _STORE.pop(fid, None)
        if meta:
            path = Path(meta["path"])
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass


def _build_compressed_name(original_name: str, out_ext: str) -> str:
    stem = Path(original_name or "dokumen").stem.strip() or "dokumen"
    return f"{stem}_compressed{out_ext}"


@asynccontextmanager
async def lifespan(_: FastAPI):
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    yield
    shutil.rmtree(STORAGE_DIR, ignore_errors=True)


app = FastAPI(title="KompresDokumen Web", lifespan=lifespan)
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Halaman antarmuka belum tersedia.")
    return FileResponse(index_path)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "supported_extensions": sorted(SUPPORTED_EXTENSIONS.keys()),
    }


@app.post("/api/scan-credentials")
async def api_scan_credentials(file: UploadFile = File(...)):
    filename = file.filename or "dokumen"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS.keys()))
        raise HTTPException(
            status_code=400,
            detail=f"Format file '{ext or 'tidak dikenal'}' tidak didukung. Format yang didukung: {allowed}",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="File yang diunggah kosong (0 byte).")

    try:
        scan_result = await asyncio.to_thread(scan_credentials, filename, raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gagal memindai data kredensial: {exc}") from exc

    return scan_result


@app.post("/api/compress")
async def api_compress(
    file: UploadFile = File(...),
    mode: str = Form("preset"),
    preset: str = Form("standard"),
    target_value: Optional[float] = Form(None),
    target_unit: str = Form("MB"),
    image_quality: int = Form(68),
    max_dpi: int = Form(144),
    grayscale: bool = Form(False),
    strip_metadata: bool = Form(True),
    allow_pdf_rasterize: bool = Form(False),
    redact_terms: Optional[str] = Form(None),
):
    _cleanup_expired()

    filename = file.filename or "dokumen"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS.keys()))
        raise HTTPException(
            status_code=400,
            detail=f"Format file '{ext or 'tidak dikenal'}' tidak didukung. Format yang didukung: {allowed}",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="File yang diunggah kosong (0 byte).")

    normalized_mode = mode if mode in ("preset", "target", "manual") else "preset"
    normalized_preset = preset if preset in ("light", "standard", "extreme") else "standard"

    target_kb: Optional[float] = None
    if normalized_mode == "target":
        if target_value is None or target_value <= 0:
            raise HTTPException(status_code=400, detail="Masukkan nilai target ukuran file lebih dari 0.")
        unit = (target_unit or "MB").upper()
        target_kb = float(target_value) * 1024.0 if unit == "MB" else float(target_value)

    parsed_redact_terms: list[str] = []
    if redact_terms:
        try:
            loaded = json.loads(redact_terms)
            if isinstance(loaded, list):
                parsed_redact_terms = [str(x).strip() for x in loaded if str(x).strip()]
        except Exception:
            parsed_redact_terms = [line.strip() for line in redact_terms.splitlines() if line.strip()]

    options = CompressionOptions(
        mode=normalized_mode,
        preset=normalized_preset,
        target_size_kb=target_kb,
        image_quality=max(10, min(95, int(image_quality))),
        max_dpi=max(36, min(300, int(max_dpi))),
        grayscale=bool(grayscale),
        strip_metadata=bool(strip_metadata),
        allow_pdf_rasterize=bool(allow_pdf_rasterize),
        redact_terms=parsed_redact_terms,
    )

    try:
        result = await asyncio.to_thread(compress_document, filename, raw_bytes, options)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Terjadi kesalahan saat mengompres file: {exc}") from exc

    file_id = uuid.uuid4().hex
    out_path = STORAGE_DIR / f"{file_id}{result.output_extension}"
    out_path.write_bytes(result.output_bytes)

    compressed_filename = _build_compressed_name(filename, result.output_extension)
    _STORE[file_id] = {
        "id": file_id,
        "path": str(out_path),
        "original_filename": filename,
        "compressed_filename": compressed_filename,
        "extension": result.output_extension,
        "created_at": time.time(),
    }

    return {
        "id": file_id,
        "original_filename": filename,
        "compressed_filename": compressed_filename,
        "category": result.category,
        "original_size": result.original_size,
        "compressed_size": result.compressed_size,
        "saved_bytes": result.saved_bytes,
        "reduction_percent": result.reduction_percent,
        "iterations": result.iterations,
        "target_reached": result.target_reached,
        "applied_quality": result.applied_quality,
        "applied_dpi": result.applied_dpi,
        "redacted_count": result.redacted_count,
        "notes": result.notes,
        "download_url": f"/api/download/{file_id}",
    }


@app.get("/api/download/{file_id}")
async def api_download(file_id: str):
    _cleanup_expired()
    meta = _STORE.get(file_id)
    if not meta:
        raise HTTPException(status_code=404, detail="File hasil kompresi tidak ditemukan atau sudah kedaluwarsa.")

    path = Path(meta["path"])
    if not path.exists():
        _STORE.pop(file_id, None)
        raise HTTPException(status_code=404, detail="File hasil kompresi sudah tidak tersedia.")

    media_type = MIME_MAP.get(meta["extension"]) or mimetypes.guess_type(meta["compressed_filename"])[0] or "application/octet-stream"
    return FileResponse(
        path=path,
        media_type=media_type,
        filename=meta["compressed_filename"],
    )


@app.post("/api/download-zip")
async def api_download_zip(payload: ZipDownloadRequest):
    _cleanup_expired()
    if not payload.file_ids:
        raise HTTPException(status_code=400, detail="Tidak ada file yang dipilih untuk diunduh.")

    valid_items = []
    for fid in payload.file_ids:
        meta = _STORE.get(fid)
        if meta and Path(meta["path"]).exists():
            valid_items.append(meta)

    if not valid_items:
        raise HTTPException(status_code=404, detail="File hasil kompresi tidak ditemukan atau sudah kedaluwarsa.")

    buf = io.BytesIO()
    used_names: dict[str, int] = {}
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for meta in valid_items:
            raw_name = meta["compressed_filename"]
            if raw_name in used_names:
                used_names[raw_name] += 1
                stem = Path(raw_name).stem
                ext = Path(raw_name).suffix
                arc_name = f"{stem} ({used_names[raw_name]}){ext}"
            else:
                used_names[raw_name] = 1
                arc_name = raw_name
            zf.write(meta["path"], arcname=arc_name)

    buf.seek(0)
    headers = {
        "Content-Disposition": 'attachment; filename="Hasil_Kompresi_Dokumen.zip"',
    }
    return StreamingResponse(buf, media_type="application/zip", headers=headers)


@app.delete("/api/files/{file_id}")
async def api_delete_file(file_id: str):
    meta = _STORE.pop(file_id, None)
    if meta:
        p = Path(meta["path"])
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    return {"deleted": bool(meta)}


@app.delete("/api/clear")
async def api_clear_all():
    count = len(_STORE)
    for fid in list(_STORE.keys()):
        meta = _STORE.pop(fid, None)
        if meta:
            p = Path(meta["path"])
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
    return {"cleared": count}
