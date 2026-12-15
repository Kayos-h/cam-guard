"""Upload signature and archive-safety validation.

Extensions alone are not a security boundary: a file can masquerade as a PDF or
an XLSX. These checks verify magic bytes and reject zip bombs before the
parsers (PyMuPDF/openpyxl) touch the payload.
"""

from __future__ import annotations

from io import BytesIO
import zipfile

from app.config import settings

PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"


class FileValidationError(ValueError):
    """Raised when an uploaded file fails signature or safety checks."""


def validate_upload_bytes(suffix: str, data: bytes) -> None:
    """Validate the declared suffix against the actual bytes."""
    suffix = suffix.lower()
    if not data:
        raise FileValidationError("The uploaded file is empty.")

    if suffix == ".pdf":
        # The PDF header may legally appear within the first 1024 bytes.
        if PDF_MAGIC not in data[:1024]:
            raise FileValidationError(
                "The file is not a valid PDF (missing the %PDF header)."
            )
        return

    if suffix in {".xlsx", ".xlsm"}:
        if not data.startswith(ZIP_MAGIC):
            raise FileValidationError("The file is not a valid XLSX/XLSM archive.")
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                names = set(archive.namelist())
                total_uncompressed = sum(
                    info.file_size for info in archive.infolist()
                )
        except zipfile.BadZipFile as exc:
            raise FileValidationError("The spreadsheet archive is corrupt.") from exc
        if "xl/workbook.xml" not in names:
            raise FileValidationError(
                "The file does not contain an Excel workbook."
            )
        limit = settings.max_tabular_uncompressed_mb * 1024 * 1024
        if total_uncompressed > limit:
            raise FileValidationError(
                "The spreadsheet expands beyond the "
                f"{settings.max_tabular_uncompressed_mb} MB safety limit."
            )
        return

    if suffix == ".csv":
        if b"\x00" in data[:4096]:
            raise FileValidationError("The CSV file contains binary data.")
        if len(data) > settings.max_csv_bytes:
            raise FileValidationError("The CSV file exceeds the size limit.")
        return

    raise FileValidationError(f"Unsupported file type: {suffix or 'none'}.")
