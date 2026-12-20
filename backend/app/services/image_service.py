"""Validate and prepare uploaded label images entirely in memory (nothing is written to disk)."""

import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import AppError

# Detected from the file content by Pillow, never from the filename or the client's Content-Type.
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
# Gemini scales images internally; above this, extra pixels cost upload time without helping small text.
MAX_LONG_SIDE = 3072
MAX_PIXELS = 50_000_000  # decompression-bomb guard


@dataclass(frozen=True)
class ProcessedImage:
    data: bytes
    mime_type: str
    width: int
    height: int
    source_format: str


def _invalid(message: str, status: int = 422) -> AppError:
    return AppError(status, "invalid_image", message)


def process_image(raw: bytes, max_bytes: int) -> ProcessedImage:
    if not raw:
        raise _invalid("The uploaded file is empty.", 400)
    if len(raw) > max_bytes:
        raise _invalid(f"Image exceeds the {max_bytes // (1024 * 1024)} MB upload limit.", 413)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as probe:
                source_format = probe.format or ""
                if source_format not in ALLOWED_FORMATS:
                    raise _invalid("Unsupported image type. Upload a JPEG, PNG or WEBP image.", 415)
                if probe.width * probe.height > MAX_PIXELS:
                    raise _invalid("Image dimensions are too large.", 413)
                probe.verify()  # structural integrity check; the image must be reopened afterwards
            image = Image.open(io.BytesIO(raw))
            image.load()  # fully decode: catches truncated/corrupt pixel data
    except AppError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise _invalid("The file is not a readable image or is corrupted.") from exc

    image = ImageOps.exif_transpose(image)  # phone photos are often stored sideways with an EXIF flag
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel("A"))
        image = background
    elif image.mode != "RGB":
        image = image.convert("RGB")

    if max(image.size) > MAX_LONG_SIDE:
        image.thumbnail((MAX_LONG_SIDE, MAX_LONG_SIDE), Image.Resampling.LANCZOS)  # never enlarges

    # Re-encoding also strips EXIF metadata (e.g. GPS location) before the image leaves the server.
    # quality=95 with no chroma subsampling keeps small label text sharp.
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=95, subsampling=0, optimize=True)
    return ProcessedImage(out.getvalue(), "image/jpeg", image.width, image.height, source_format)
