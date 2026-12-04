# DocuPress (KompresDokumen Web)

Aplikasi web berbasis **FastAPI** untuk mengompres ukuran file dokumen (**PDF**, **Word**, **Excel**, dan **PowerPoint**) secara cepat melalui antarmuka web maupun REST API.

## Fitur Utama

- **Format yang Didukung:**
  - **PDF:** `.pdf`
  - **Word:** `.docx`, `.doc`
  - **Excel:** `.xlsx`, `.xls`
  - **PowerPoint:** `.pptx`, `.ppt`
- **3 Mode Kompresi:**
  - **Preset:** Pilihan cepat `light` (kualitas 85, 200 DPI), `standard` (kualitas 68, 144 DPI), dan `extreme` (kualitas 38, 90 DPI).
  - **Target Ukuran:** Tentukan batas ukuran file yang diinginkan dalam `KB` atau `MB`.
  - **Manual:** Atur sendiri kualitas gambar (`10`–`95`) dan batas DPI (`36`–`300`).
- **Opsi Tambahan:**
  - Konversi gambar ke **Grayscale** (hitam putih).
  - Hapus metadata dokumen (**Strip Metadata**).
  - Opsi **Rasterize PDF** untuk kompresi PDF yang lebih agresif.
  - **Sensor Data Kredensial:** Pindai otomatis data sensitif (Email, NIK/KTP, NPWP, Telepon/HP, API Key/Token, Password, Nomor Kartu) dan kustomisasi kata/data yang ingin disensor langsung per file setelah diunggah.
- **Unduh Satuan & Massal:** Unduh file hasil kompresi satu per satu atau sekaligus dalam satu arsip `.zip`.
- **Pembersihan Otomatis:** File hasil kompresi disimpan di direktori sementara dan otomatis dihapus setelah **2 jam** (7200 detik).

---

## Cara Menjalankan

### Opsi 1: Menggunakan Docker Compose (Disarankan)

Docker sudah menyertakan **LibreOffice** secara otomatis sehingga konversi dan kompresi format Office lawas (`.doc`, `.xls`, `.ppt`) langsung siap pakai.

1. Pastikan [Docker](https://www.docker.com/) sudah terpasang dan berjalan.
2. Jalankan perintah berikut di direktori proyek:
   ```bash
   docker compose up -d --build
   ```
3. Buka browser dan akses:
   ```
   http://localhost:8000
   ```
   > Untuk menggunakan port lain, atur variabel lingkungan `PORT`, misalnya:
   > ```bash
   > PORT=8080 docker compose up -d --build
   > ```
4. Untuk menghentikan layanan:
   ```bash
   docker compose down
   ```

### Opsi 2: Menjalankan Secara Lokal (Python)

1. Pastikan **Python 3.10+** sudah terpasang.
2. *(Opsional)* Buat dan aktifkan virtual environment:
   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # Linux / macOS
   source .venv/bin/activate
   ```
3. Install dependensi:
   ```bash
   pip install -r requirements.txt
   ```
4. Jalankan aplikasi:
   - **Windows:** klik dua kali file `run.bat`, atau jalankan di terminal:
     ```bash
     run.bat
     ```
   - **Manual (Windows / Linux / macOS):**
     ```bash
     python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
     ```
5. Buka `http://127.0.0.1:8000` di browser.

> **Catatan:** Untuk memproses format Office lawas (`.doc`, `.xls`, `.ppt`) secara lokal tanpa Docker, pastikan **LibreOffice** sudah terpasang dan tersedia di `PATH` sistem.

---

## Cara Penggunaan (Antarmuka Web)

1. Buka aplikasi di `http://127.0.0.1:8000` (atau `http://localhost:8000` jika menggunakan Docker).
2. Unggah satu atau beberapa file dokumen yang didukung (drag & drop atau klik area unggah).
3. Pilih mode kompresi:
   - **Preset:** pilih `Light`, `Standard`, atau `Extreme`.
   - **Target Ukuran:** masukkan angka target dan pilih satuan `KB` atau `MB`.
   - **Manual:** sesuaikan nilai kualitas gambar dan maksimal DPI.
4. Aktifkan opsi tambahan jika diperlukan (*Grayscale*, *Hapus Metadata*, atau *Rasterize PDF*).
5. Klik tombol kompres dan tunggu hingga proses selesai.
6. Lihat persentase pengurangan ukuran, lalu klik **Unduh** untuk masing-masing file atau **Unduh ZIP** untuk mengunduh semua hasil sekaligus.

---

## Dokumentasi REST API

| Method | Endpoint | Deskripsi |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Cek status server dan daftar ekstensi yang didukung |
| `POST` | `/api/scan-credentials` | Pindai otomatis data kredensial yang terdeteksi di dalam dokumen |
| `POST` | `/api/compress` | Unggah dan kompres satu dokumen (`multipart/form-data`) |
| `GET` | `/api/download/{file_id}` | Unduh file hasil kompresi berdasarkan `file_id` |
| `POST` | `/api/download-zip` | Unduh beberapa file hasil kompresi dalam satu file `.zip` |
| `DELETE` | `/api/files/{file_id}` | Hapus satu file hasil kompresi dari penyimpanan sementara |
| `DELETE` | `/api/clear` | Hapus semua file hasil kompresi dari penyimpanan sementara |

### Parameter `POST /api/compress`

| Field | Tipe | Default | Keterangan |
| :--- | :--- | :--- | :--- |
| `file` | File | *(wajib)* | File dokumen yang akan dikompres |
| `mode` | string | `"preset"` | Pilihan: `"preset"`, `"target"`, `"manual"` |
| `preset` | string | `"standard"` | Pilihan: `"light"`, `"standard"`, `"extreme"` (khusus mode `preset`) |
| `target_value` | float | `null` | Nilai target ukuran (wajib jika `mode="target"`) |
| `target_unit` | string | `"MB"` | Satuan target: `"KB"` atau `"MB"` |
| `image_quality` | int | `68` | Kualitas gambar `10`–`95` (khusus mode `manual`) |
| `max_dpi` | int | `144` | Resolusi maksimal `36`–`300` DPI (khusus mode `manual`) |
| `grayscale` | bool | `false` | Ubah gambar menjadi hitam putih |
| `strip_metadata` | bool | `true` | Hapus metadata dokumen |
| `allow_pdf_rasterize` | bool | `false` | Izinkan rasterisasi halaman PDF |
| `redact_terms` | string (JSON array) | `null` | Daftar kata/data kredensial yang akan disensor (contoh: `["user@mail.com", "rahasia123"]`) |

### Contoh Request dengan `curl`

**Kompres dengan preset `standard`:**
```bash
curl -X POST http://127.0.0.1:8000/api/compress \
  -F "file=@dokumen.pdf" \
  -F "mode=preset" \
  -F "preset=standard"
```

**Kompres dengan target ukuran maksimal 2 MB:**
```bash
curl -X POST http://127.0.0.1:8000/api/compress \
  -F "file=@presentasi.pptx" \
  -F "mode=target" \
  -F "target_value=2" \
  -F "target_unit=MB"
```

**Unduh beberapa file sebagai ZIP:**
```bash
curl -X POST http://127.0.0.1:8000/api/download-zip \
  -H "Content-Type: application/json" \
  -d '{"file_ids": ["<file_id_1>", "<file_id_2>"]}' \
  --output Hasil_Kompresi_Dokumen.zip
```

---

## Struktur Proyek

```text
.
├── app/
│   ├── main.py                  # Entry point FastAPI & definisi endpoint
│   ├── compressor/
│   │   ├── dispatcher.py        # Router kompresi berdasarkan ekstensi file
│   │   ├── models.py            # Konfigurasi preset, opsi, dan hasil kompresi
│   │   ├── pdf_engine.py        # Engine kompresi PDF (PyMuPDF & Pillow)
│   │   └── office_engine.py     # Engine kompresi Word, Excel, PowerPoint
│   └── static/
│       ├── index.html           # Antarmuka web
│       ├── app.js               # Logika frontend
│       └── styles.css           # Styling antarmuka
├── Dockerfile                   # Konfigurasi image Docker (Python + LibreOffice)
├── docker-compose.yml           # Konfigurasi Docker Compose
├── requirements.txt             # Daftar dependensi Python
└── run.bat                      # Script cepat menjalankan aplikasi di Windows
```
