"""FAISS-backed retrieval store per bot."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

import faiss  # type: ignore
import numpy as np

from ..config import get_settings


EMBED_DIM = 384


def _bot_dir(bot_id: int) -> Path:
    base = Path(get_settings().rag_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"bot_{bot_id}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _metadata_path(bot_id: int) -> Path:
    return _bot_dir(bot_id) / "metadata.json"


def _embeddings_path(bot_id: int) -> Path:
    return _bot_dir(bot_id) / "embeddings.npy"


def _load_metadata(bot_id: int) -> List[Dict[str, str]]:
    path = _metadata_path(bot_id)
    if not path.exists():
        return []
    return json.loads(path.read_text())


def _save_metadata(bot_id: int, metadata: List[Dict[str, str]]) -> None:
    path = _metadata_path(bot_id)
    path.write_text(json.dumps(metadata))


def _load_embeddings(bot_id: int) -> np.ndarray:
    path = _embeddings_path(bot_id)
    if not path.exists():
        return np.empty((0, EMBED_DIM), dtype=np.float32)
    return np.load(path)


def _save_embeddings(bot_id: int, matrix: np.ndarray) -> None:
    path = _embeddings_path(bot_id)
    np.save(path, matrix)


def _build_index(matrix: np.ndarray) -> faiss.IndexFlatIP:
    index = faiss.IndexFlatIP(EMBED_DIM)
    if matrix.size:
        index.add(matrix)
    return index


def _compute_embedding(text: str) -> np.ndarray:
    vec = np.zeros(EMBED_DIM, dtype=np.float32)
    tokens = text.split()
    for token in tokens:
        bucket = hash(token) % EMBED_DIM
        vec[bucket] += 1.0
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec /= norm
    return vec


def add_chunks(bot_id: int, file_id: int, chunks: List[str]) -> None:
    metadata = _load_metadata(bot_id)
    matrix = _load_embeddings(bot_id)

    new_vectors = np.vstack([_compute_embedding(chunk) for chunk in chunks]) if chunks else np.empty((0, EMBED_DIM), dtype=np.float32)
    if new_vectors.size == 0:
        return

    updated_matrix = np.vstack([matrix, new_vectors]) if matrix.size else new_vectors

    start_idx = len(metadata)
    for idx, chunk in enumerate(chunks, start=start_idx):
        metadata.append(
            {
                "chunk_id": f"{file_id}:{idx}",
                "file_id": str(file_id),
                "text": chunk,
            }
        )

    _save_metadata(bot_id, metadata)
    _save_embeddings(bot_id, updated_matrix)


def delete_file(bot_id: int, file_id: int) -> None:
    metadata = _load_metadata(bot_id)
    if not metadata:
        return

    filtered_metadata = [item for item in metadata if item.get("file_id") != str(file_id)]
    if len(filtered_metadata) == len(metadata):
        return

    matrix = _load_embeddings(bot_id)
    if matrix.size == 0:
        return

    # rebuild matrix based on filtered metadata order
    vectors = [_compute_embedding(item["text"]) for item in filtered_metadata]
    new_matrix = np.vstack(vectors) if vectors else np.empty((0, EMBED_DIM), dtype=np.float32)
    _save_metadata(bot_id, filtered_metadata)
    _save_embeddings(bot_id, new_matrix)


def query(bot_id: int, text: str, top_k: int = 3) -> List[Dict[str, str]]:
    metadata = _load_metadata(bot_id)
    if not metadata:
        return []

    matrix = _load_embeddings(bot_id)
    if matrix.size == 0:
        return []

    index = _build_index(matrix)
    vector = _compute_embedding(text).reshape(1, -1)
    scores, indices = index.search(vector, min(top_k, matrix.shape[0]))

    results: List[Dict[str, str]] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx == -1:
            continue
        meta = metadata[idx]
        results.append({"score": float(score), **meta})
    return results


