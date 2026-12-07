"""Turns an uploaded file into plain text the LLM can read as context.

Only text-shaped formats are supported on purpose: the local model this
project talks to (llama3.2 via Ollama) is text-only, so a .png or .mp3
upload has nothing useful to extract. Rejecting those clearly up front is
better than silently sending garbage to the model.
"""
from pathlib import Path

from docx import Document
from pypdf import PdfReader

# Keep attachments from blowing up the model's context window. ~12,000
# characters is roughly 3,000-4,000 tokens, which leaves plenty of room
# for the system prompt, the conversation so far, and the reply.
MAX_CHARS = 12000

SUPPORTED_EXTENSIONS = {".txt", ".md", ".csv", ".log", ".json", ".pdf", ".docx"}


class UnsupportedFileError(ValueError):
    """Raised when the upload's extension isn't one we know how to read."""


def extract_text(file_path, original_filename):
    """Returns (text, was_truncated). Raises UnsupportedFileError for a file
    type we can't read as text.
    """
    extension = Path(original_filename).suffix.lower()

    if extension == ".pdf":
        text = _read_pdf(file_path)
    elif extension == ".docx":
        text = _read_docx(file_path)
    elif extension in SUPPORTED_EXTENSIONS:
        text = _read_plain_text(file_path)
    else:
        raise UnsupportedFileError(
            f"Can't read {extension or 'this file type'} yet. "
            "Supported: .txt, .md, .csv, .log, .json, .pdf, .docx"
        )

    text = text.strip()
    was_truncated = len(text) > MAX_CHARS
    if was_truncated:
        text = text[:MAX_CHARS]
    return text, was_truncated


def _read_plain_text(file_path):
    with open(file_path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _read_pdf(file_path):
    reader = PdfReader(file_path)
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(pages)


def _read_docx(file_path):
    document = Document(file_path)
    return "\n".join(paragraph.text for paragraph in document.paragraphs)
