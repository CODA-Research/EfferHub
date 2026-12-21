"""Utility functions for splitting documents into chunks."""

from __future__ import annotations

from typing import List


def split_text(text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
    if chunk_size <= overlap:
        raise ValueError("chunk_size must be greater than overlap")

    words = text.split()
    chunks: List[str] = []
    start = 0
    total_words = len(words)
    if total_words == 0:
        return chunks

    step = max(chunk_size - overlap, 1)
    while start < total_words:
        end = min(start + chunk_size, total_words)
        chunk = " ".join(words[start:end])
        if chunk:
            chunks.append(chunk)
        if end >= total_words:
            break
        start += step
    return chunks

