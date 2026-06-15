"""Pure-Python structure-aware Markdown and plain-text chunking."""

import re

DEFAULT_CHUNK_SIZE = 1200
DEFAULT_CHUNK_OVERLAP = 150
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def chunk_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split plain text into overlapping character chunks."""
    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size - chunk_overlap)
    while start < len(text):
        chunk = text[start : start + chunk_size].strip()
        if chunk:
            chunks.append(chunk)
        start += step
    return chunks


def _split_oversized(section: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split an oversized Markdown section on paragraph boundaries first, then char overlap."""
    if len(section) <= chunk_size:
        return [section.strip()] if section.strip() else []

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", section) if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= chunk_size:
            current = candidate
            continue

        if current:
            chunks.append(current)
            current = ""

        if len(para) <= chunk_size:
            current = para
        else:
            chunks.extend(chunk_text(para, chunk_size, chunk_overlap))

    if current:
        chunks.append(current)
    return chunks


def chunk_markdown(
    markdown: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split Markdown on heading boundaries so tables and sections stay together."""
    if not markdown or not markdown.strip():
        return []

    matches = list(_HEADING_RE.finditer(markdown))
    if not matches:
        return _split_oversized(markdown, chunk_size, chunk_overlap)

    sections: list[str] = []
    preamble = markdown[: matches[0].start()].strip()
    if preamble:
        sections.append(preamble)

    for idx, match in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        sec = markdown[match.start() : end].strip()
        if sec:
            sections.append(sec)

    chunks: list[str] = []
    for sec in sections:
        chunks.extend(_split_oversized(sec, chunk_size, chunk_overlap))
    return chunks
