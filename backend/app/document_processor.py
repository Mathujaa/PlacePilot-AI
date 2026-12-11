import hashlib
import fitz  # PyMuPDF


MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_EXTENSIONS = {".pdf", ".txt"}


class DocumentProcessingError(ValueError):
    """Raised when an uploaded notice cannot be validated or extracted."""


def extract_text_from_upload(filename: str, file_bytes: bytes) -> str:
    lower_name = (filename or "").lower().strip()
    if not any(lower_name.endswith(ext) for ext in ALLOWED_EXTENSIONS):
        raise DocumentProcessingError("Unsupported file type. Only .pdf and .txt are allowed.")

    if not file_bytes:
        raise DocumentProcessingError("Uploaded file is empty.")

    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise DocumentProcessingError("Uploaded file exceeds the 5 MB size limit.")

    if lower_name.endswith(".txt"):
        try:
            text = file_bytes.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise DocumentProcessingError("Text file must be valid UTF-8.") from exc
    else:
        try:
            with fitz.open(stream=file_bytes, filetype="pdf") as doc:
                pages = [page.get_text("text") for page in doc]
                text = "\n".join(pages).strip()
        except Exception as exc:
            raise DocumentProcessingError("Unable to read PDF document.") from exc

    if len(text) < 10:
        raise DocumentProcessingError("Extracted document text is empty or too short.")

    return text


def compute_notice_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
