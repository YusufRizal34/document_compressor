from dataclasses import dataclass, field
from typing import Optional


PRESET_CONFIGS = {
    "light": {
        "image_quality": 85,
        "max_dpi": 200,
    },
    "standard": {
        "image_quality": 68,
        "max_dpi": 144,
    },
    "extreme": {
        "image_quality": 38,
        "max_dpi": 90,
    },
}


SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".docx": "word",
    ".doc": "word",
    ".xlsx": "excel",
    ".xls": "excel",
    ".pptx": "ppt",
    ".ppt": "ppt",
}


@dataclass
class CompressionOptions:
    mode: str = "preset"
    preset: str = "standard"
    target_size_kb: Optional[float] = None
    image_quality: int = 68
    max_dpi: int = 144
    grayscale: bool = False
    strip_metadata: bool = True
    allow_pdf_rasterize: bool = False
    redact_terms: list[str] = field(default_factory=list)

    def resolved_quality_and_dpi(self) -> tuple[int, int]:
        if self.mode == "preset":
            cfg = PRESET_CONFIGS.get(self.preset, PRESET_CONFIGS["standard"])
            return cfg["image_quality"], cfg["max_dpi"]
        q = max(10, min(95, int(self.image_quality)))
        dpi = max(36, min(300, int(self.max_dpi)))
        return q, dpi


@dataclass
class CompressionResult:
    output_bytes: bytes
    output_extension: str
    category: str
    original_size: int
    compressed_size: int
    saved_bytes: int
    reduction_percent: float
    iterations: int
    target_reached: Optional[bool]
    applied_quality: int
    applied_dpi: int
    redacted_count: int = 0
    notes: list[str] = field(default_factory=list)
