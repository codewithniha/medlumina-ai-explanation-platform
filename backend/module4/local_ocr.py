"""Extract selectable PDF text or run English OCR inside the workspace."""
import io
import os
import shutil
import subprocess
import time
from contextlib import closing

from PIL import Image, ImageOps

PAGE_LIMIT = 5
PIXEL_LIMIT = 18_000_000
TEXT_LIMIT = 12_000


def _ocr(image, deadline):
    executable = os.getenv("MEDLUMINA_TESSERACT") or shutil.which("tesseract")
    if not executable:
        raise RuntimeError("Local OCR is unavailable. Paste the report text or use a selectable PDF.")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Report OCR timed out. Upload fewer pages or a smaller image.")
    if image.width * image.height > PIXEL_LIMIT:
        raise ValueError("The report image is too large for OCR.")
    with io.BytesIO() as buffer:
        ImageOps.exif_transpose(image).convert("L").save(buffer, format="PNG")
        env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
        library = os.getenv("MEDLUMINA_TESSERACT_LIB")
        if library:
            env["LD_LIBRARY_PATH"] = library
        command = [executable, "stdin", "stdout", "-l", "eng"]
        if os.getenv("MEDLUMINA_TESSDATA"):
            command.extend(["--tessdata-dir", os.environ["MEDLUMINA_TESSDATA"]])
        try:
            result = subprocess.run(
                command, input=buffer.getvalue(), capture_output=True,
                timeout=remaining, env=env, check=True,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("Report OCR timed out. Upload fewer pages or a smaller image.") from error
        except (subprocess.CalledProcessError, OSError) as error:
            raise RuntimeError("Local OCR is unavailable. Paste the report text or use a selectable PDF.") from error
    return result.stdout.decode("utf-8", errors="replace").strip()


def transcribe(data, is_pdf):
    deadline = time.monotonic() + 35
    if not is_pdf:
        try:
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
                return _ocr(image, deadline)[:TEXT_LIMIT]
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError("The report image could not be read.") from error

    import pypdfium2 as pdfium

    text = []
    try:
        with pdfium.PdfDocument(data) as document:
            for page_no in range(min(PAGE_LIMIT, len(document))):
                with closing(document[page_no]) as page:
                    with closing(page.get_textpage()) as textpage:
                        page_text = textpage.get_text_bounded().strip()
                    if not page_text:
                        width, height = page.get_size()
                        if width <= 0 or height <= 0 or width * height * 4 > PIXEL_LIMIT:
                            raise ValueError("A scanned report page is too large for OCR.")
                        with closing(page.render(scale=2)) as bitmap:
                            page_text = _ocr(bitmap.to_pil(), deadline)
                    text.append(page_text)
    except pdfium.PdfiumError as error:
        raise ValueError("The PDF could not be read.") from error
    return "\n\n".join(text).strip()[:TEXT_LIMIT]
