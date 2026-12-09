"""
Documents a visitor attaches to a question: PDF, Word or plain text.

The text is read here and never stored. Only the passages most relevant to the
question reach the language model: Groq's free plan allows about 8,000 tokens
a minute on the main model, and one question already uses about 5,000, so a
whole document cannot be sent. Relevance is judged with the embedding model the
search already uses, which costs no extra AI calls.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import config

DOC_TYPES = ("pdf", "docx", "txt", "md")
IMAGE_TYPES = ("png", "jpg", "jpeg", "webp")
FILE_TYPES = DOC_TYPES + (IMAGE_TYPES if config.VISION_ENABLED else ())
MAX_UPLOAD_MB = 5
MAX_PAGES = 150             # longer PDFs are read up to here
MAX_STORED_CHARS = 300_000  # kept in memory for follow-ups in the same chat
CHUNK_CHARS = 700


class AttachmentError(Exception):
    """A file that cannot be used. ``code`` picks the visitor's message."""

    def __init__(self, code: str, name: str) -> None:
        super().__init__(f"{code}: {name}")
        self.code = code   # "unsupported" | "unreadable" | "empty" | "arabic_image"
        self.name = name


@dataclass
class PendingFile:
    """An upload not read yet: images take seconds, so they are read while
    the progress steps are showing, not when the message is sent."""
    name: str
    data: bytes


def is_image(name: str) -> bool:
    return Path(name).suffix.lower().lstrip(".") in IMAGE_TYPES


@dataclass
class Attachment:
    name: str
    text: str
    truncated: bool = False   # True when only the first MAX_PAGES were read


def read(name: str, data: bytes) -> Attachment:
    """Extract the text of an uploaded file, or raise AttachmentError."""
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in FILE_TYPES:
        raise AttachmentError("unsupported", name)
    if ext in IMAGE_TYPES:
        return _read_image(name, data)
    truncated = False
    try:
        if ext == "pdf":
            text, truncated = _read_pdf(data)
        elif ext == "docx":
            text = _read_docx(data)
        else:
            text = data.decode("utf-8-sig", errors="replace")
    except AttachmentError:
        raise
    except Exception as exc:   # damaged, encrypted, not really that format
        raise AttachmentError("unreadable", name) from exc

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(re.findall(r"\w", text)) < 20:   # a scan with no text layer
        raise AttachmentError("empty", name)
    if len(text) > MAX_STORED_CHARS:
        text, truncated = text[:MAX_STORED_CHARS], True
    return Attachment(name=name, text=text, truncated=truncated)


_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")


def _mostly_arabic(text: str) -> bool:
    letters = re.findall(r"[^\W\d_]", text)
    return bool(letters) and sum(1 for c in letters if _ARABIC.match(c)) / len(letters) >= 0.2


def _read_image(name: str, data: bytes) -> Attachment:
    """The text in an image, plus a description when it has little text."""
    import vision

    try:
        text, caption = vision.read_image(data)
    except Exception as exc:
        raise AttachmentError("unreadable", name) from exc
    # The image reader invents Arabic-looking words for Arabic text. Refuse,
    # rather than hand made-up wording to the answer as if it were the case.
    if _mostly_arabic(text):
        raise AttachmentError("arabic_image", name)
    if len(re.findall(r"\w+", text)) < 3 and not caption:
        raise AttachmentError("empty", name)
    parts = ["(Read automatically from an image; the wording may contain small errors.)"]
    if text.strip():
        parts.append("Text in the image:\n" + text.strip())
    if caption:
        parts.append("Description of the image:\n" + caption)
    return Attachment(name=name, text="\n\n".join(parts))


def _read_pdf(data: bytes) -> tuple[str, bool]:
    import fitz  # PyMuPDF

    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("password-protected")
        pages = [doc[i].get_text() for i in range(min(len(doc), MAX_PAGES))]
        return "\n\n".join(pages), len(doc) > MAX_PAGES


def _read_docx(data: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def _chunks(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Paragraph-sized pieces, never split mid-paragraph unless one is huge."""
    out: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        while len(para) > size:
            out.append(para[:size])
            para = para[size:]
        if current and len(current) + len(para) + 2 > size:
            out.append(current)
            current = ""
        current = f"{current}\n\n{para}" if current else para
    if current:
        out.append(current)
    return [c for c in out if c.strip()]


def excerpt(
    attachment: Attachment,
    question: str,
    embed: Callable[[Sequence[str]], Sequence[Sequence[float]]] | None = None,
    budget: int | None = None,
) -> str:
    """
    The parts of the document most relevant to the question, in document
    order, within ``budget`` characters. A short document is used whole.
    Without an embedder, the start of the document is used.
    """
    budget = budget or config.ATTACH_EXCERPT_CHARS
    text = attachment.text
    if len(text) <= budget:
        return text
    chunks = _chunks(text)
    order = list(range(len(chunks)))
    if embed is not None:
        try:
            vecs = np.asarray(embed([question, *chunks]), dtype=float)
            vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-12
            scores = vecs[1:] @ vecs[0]
            order = [int(i) for i in np.argsort(-scores)]
        except Exception:
            order = list(range(len(chunks)))   # fall back to the opening

    picked: list[int] = []
    used = 0
    for i in order:
        if used + len(chunks[i]) > budget:
            continue
        picked.append(i)
        used += len(chunks[i]) + 7
    if not picked:
        return chunks[order[0]][:budget]
    return "\n[...]\n".join(chunks[i] for i in sorted(picked))
