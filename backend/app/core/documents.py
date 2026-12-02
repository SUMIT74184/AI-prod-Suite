"""
core/documents.py
=================
Text extraction from uploaded documents. Used by the Research Assistant's
ingester and by the workflow engine's file trigger.
"""

import os


def parse_pdf(file_path: str) -> str:
    """Extract text from a PDF using PyMuPDF (fitz)."""
    import fitz  # pymupdf

    doc = fitz.open(file_path)
    pages = [page.get_text() for page in doc]
    doc.close()
    return "\n\n".join(pages)


def parse_docx(file_path: str) -> str:
    """Extract text from a Word document using python-docx."""
    import docx

    doc = docx.Document(file_path)
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    return "\n\n".join(paragraphs)


def parse_txt(file_path: str) -> str:
    """Read a plain text file (UTF-8, with fallback for encoding errors)."""
    with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


PARSERS = {".pdf": parse_pdf, ".docx": parse_docx, ".txt": parse_txt,
           ".md": parse_txt, ".csv": parse_txt, ".json": parse_txt}


def parse_file(file_path: str, allowed=(".pdf", ".docx", ".txt")) -> str:
    """Route to the parser for the file's extension."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in PARSERS or ext not in allowed:
        raise ValueError(f"Unsupported file type '{ext}'. Supported types: {', '.join(allowed)}")
    return PARSERS[ext](file_path)
