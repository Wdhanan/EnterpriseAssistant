from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

MAX_PDF_PAGES = 1000
MAX_EXTRACTED_TEXT_CHARS = 10_000_000


class PdfExtractionError(ValueError):
    """Raised when a PDF cannot be safely extracted by the current pipeline."""


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str


def extract_pdf_pages(path: Path) -> list[ExtractedPage]:
    try:
        reader = PdfReader(path, strict=True)
        if reader.is_encrypted:
            raise PdfExtractionError("Encrypted PDFs are not supported.")

        page_count = len(reader.pages)
        if page_count > MAX_PDF_PAGES:
            raise PdfExtractionError(
                f"PDF exceeds the {MAX_PDF_PAGES}-page extraction limit."
            )

        extracted_pages: list[ExtractedPage] = []
        total_characters = 0
        for page_number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            total_characters += len(text)
            if total_characters > MAX_EXTRACTED_TEXT_CHARS:
                raise PdfExtractionError(
                    "PDF exceeds the extracted-text size limit."
                )
            extracted_pages.append(
                ExtractedPage(page_number=page_number, text=text)
            )
        return extracted_pages
    except (FileNotDecryptedError, PdfReadError) as exc:
        raise PdfExtractionError("The uploaded file could not be parsed as a PDF.") from exc
