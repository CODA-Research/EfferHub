"""JSON-backed retrieval store per bot."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Sequence

import httpx
import numpy as np

from ..config import get_settings


logger = logging.getLogger(__name__)
_ENSURED_MODELS: set[str] = set()
_RECOMMENDED_EMBEDDING_MODELS = ("embeddinggemma", "qwen3-embedding", "all-minilm")


def _bot_dir(bot_id: int) -> Path:
    base = Path(get_settings().rag_dir)
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"bot_{bot_id}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def files_dir(bot_id: int) -> Path:
    path = _bot_dir(bot_id) / "files"
    path.mkdir(parents=True, exist_ok=True)
    return path


def processed_dir(bot_id: int) -> Path:
    path = _bot_dir(bot_id) / "processed"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _normalize(vec: Sequence[float]) -> np.ndarray:
    arr = np.array(vec, dtype=np.float32)
    norm = np.linalg.norm(arr)
    if norm > 0:
        arr /= norm
    return arr


def _cosine_score(query_vec: np.ndarray, candidate_vec: Sequence[float]) -> float:
    cand = _normalize(candidate_vec)
    if cand.size == 0 or query_vec.size == 0:
        return 0.0
    return float(np.dot(query_vec, cand))


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z0-9]{3,}", (text or "").lower())
    return set(tokens)


def _keyword_score(query_tokens: set[str], text: str) -> float:
    if not query_tokens:
        return 0.0
    candidate_tokens = _tokenize(text)
    if not candidate_tokens:
        return 0.0
    overlap = len(query_tokens.intersection(candidate_tokens))
    return overlap / max(len(query_tokens), 1)


def _neighbors_selected(item: Dict[str, str], selected: Sequence[Dict[str, str]]) -> bool:
    """Skip the overlapping neighbor of a chunk that was already chosen."""
    file_id = item.get("file_id")
    try:
        index = int(item.get("chunk_index"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    for chosen in selected:
        if chosen.get("file_id") != file_id:
            continue
        try:
            other = int(chosen.get("chunk_index"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if abs(index - other) <= 1:
            return True
    return False


def select_chunks(
    candidates: Sequence[Dict[str, str]],
    *,
    top_k: int,
    min_score: float,
) -> List[Dict[str, str]]:
    """Keep the strongest chunks that clear the score floor and are not neighbors."""
    selected: List[Dict[str, str]] = []
    limit = max(top_k, 1)
    for item in candidates:
        score = float(item.get("score") or 0.0)
        if score < min_score:
            break
        if _neighbors_selected(item, selected):
            continue
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _ollama_base_url() -> str:
    return str(get_settings().ollama_base_url).rstrip("/")


def _prepare_text_for_embedding(text: str) -> str:
    settings = get_settings()
    compact = " ".join((text or "").split()).strip()
    if not compact:
        return ""
    # Hard cap embedding input size to avoid Ollama context overflow.
    max_chars = min(max(settings.rag_embedding_max_chars, 256), 4000)
    if len(compact) <= max_chars:
        return compact
    # Prefer the tail of recent conversation context for query-time retrieval.
    return compact[-max_chars:]


def _list_ollama_models() -> List[str]:
    base_url = _ollama_base_url()
    with httpx.Client(timeout=30.0) as client:
        response = client.get(f"{base_url}/api/tags", follow_redirects=True)
        response.raise_for_status()
        data = response.json()
    return [item.get("name", "") for item in data.get("models", []) if item.get("name")]


def _model_matches(available_name: str, requested_name: str) -> bool:
    if available_name == requested_name:
        return True
    if available_name.startswith(f"{requested_name}:"):
        return True
    if requested_name.startswith(f"{available_name}:"):
        return True
    return False


def ensure_embedding_model_available(model_name: str) -> str:
    if model_name in _ENSURED_MODELS:
        return model_name

    models = _list_ollama_models()
    for existing in models:
        if _model_matches(existing, model_name):
            _ENSURED_MODELS.add(existing)
            return existing

    for recommended in _RECOMMENDED_EMBEDDING_MODELS:
        for existing in models:
            if _model_matches(existing, recommended):
                logger.warning(
                    "Configured embedding model '%s' not found. Using available model '%s' instead.",
                    model_name,
                    existing,
                )
                _ENSURED_MODELS.add(existing)
                return existing

    if model_name:
        base_url = _ollama_base_url()
        logger.info("Pulling Ollama embedding model %s", model_name)
        with httpx.Client(timeout=300.0) as client:
            response = client.post(
                f"{base_url}/api/pull",
                json={"name": model_name, "stream": False},
                follow_redirects=True,
            )
            response.raise_for_status()
    _ENSURED_MODELS.add(model_name)
    return model_name


def embed_texts(texts: Sequence[str], model_name: str, *, allow_partial: bool = False) -> List[List[float]]:
    if not texts:
        return []
    prepared_texts = [_prepare_text_for_embedding(text) for text in texts]
    if not any(prepared_texts):
        return []
    model = ensure_embedding_model_available(model_name)
    base_url = _ollama_base_url()
    with httpx.Client(timeout=120.0) as client:
        def embed_with_backoff(text_value: str) -> List[float]:
            candidate = text_value
            for _ in range(6):
                single = client.post(
                    f"{base_url}/api/embed",
                    json={"model": model, "input": [candidate]},
                    follow_redirects=True,
                )
                if single.is_success:
                    payload = single.json()
                    vectors = payload.get("embeddings", [])
                    if vectors:
                        return vectors[0]
                    return []

                body = single.text.lower()
                if single.status_code == 400 and "context length" in body and len(candidate) > 256:
                    candidate = candidate[-max(len(candidate) // 2, 256) :]
                    continue
                return []
            return []

        if len(prepared_texts) == 1:
            vec = embed_with_backoff(prepared_texts[0])
            if vec:
                return [vec]
            if allow_partial:
                logger.warning(
                    "Failed to embed one text segment (%s chars) with /api/embed after truncation; skipping",
                    len(prepared_texts[0]),
                )
                return [[]]
            raise RuntimeError("Embedding failed for one text segment")

        response = client.post(
            f"{base_url}/api/embed",
            json={"model": model, "input": prepared_texts},
            follow_redirects=True,
        )
        if response.is_success:
            data = response.json()
            vectors = data.get("embeddings", [])
            if len(vectors) == len(prepared_texts):
                return vectors
            logger.warning(
                "Ollama /api/embed returned mismatched vector count (%s vs %s); using single-item fallback",
                len(vectors),
                len(prepared_texts),
            )
        else:
            logger.warning(
                "Ollama /api/embed failed (%s): %s. Falling back to single-item embedding calls.",
                response.status_code,
                response.text[:400],
            )

        vectors: List[List[float]] = []
        for text in prepared_texts:
            if not text:
                vectors.append([])
                continue
            single_vector = embed_with_backoff(text)
            if single_vector:
                vectors.append(single_vector)
                continue

            if allow_partial:
                logger.warning(
                    "Failed to embed one text segment (%s chars) with /api/embed after truncation; skipping",
                    len(text),
                )
                vectors.append([])
                continue

            raise RuntimeError("Embedding failed for one text segment")
        return vectors


def write_processed_json(
    *,
    target_path: Path,
    bot_id: int,
    file_id: int,
    filename: str,
    version: int,
    embedding_model: str,
    original_text: str,
    chunks: Sequence[str],
    embeddings: Sequence[Sequence[float]],
) -> None:
    payload = {
        "bot_id": bot_id,
        "file_id": file_id,
        "filename": filename,
        "version": version,
        "embedding_model": embedding_model,
        "original_text": original_text,
        "chunks": [
            {
                "chunk_index": idx,
                "text": chunk,
                "embedding": list(embeddings[idx]) if idx < len(embeddings) else [],
            }
            for idx, chunk in enumerate(chunks)
        ],
    }
    target_path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")


def query(bot_id: int, text: str, top_k: int = 3) -> List[Dict[str, str]]:
    if not text.strip():
        return []
    use_keyword_fallback = False
    query_text = _prepare_text_for_embedding(text)
    query_tokens = _tokenize(query_text)
    try:
        settings = get_settings()
        model = ensure_embedding_model_available(settings.rag_embedding_model)
        query_vectors = embed_texts([query_text], model, allow_partial=True)
        if not query_vectors or not query_vectors[0]:
            use_keyword_fallback = True
            query_vec = np.array([], dtype=np.float32)
        else:
            query_vec = _normalize(query_vectors[0])
    except Exception:
        logger.exception("Failed to generate query embedding for bot %s", bot_id)
        use_keyword_fallback = True
        query_vec = np.array([], dtype=np.float32)

    candidates: List[Dict[str, str]] = []
    for json_file in processed_dir(bot_id).glob("*.json"):
        try:
            payload = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception:
            logger.exception("Failed to read RAG JSON file %s", json_file)
            continue

        file_id = str(payload.get("file_id", ""))
        filename = str(payload.get("filename", ""))
        version = str(payload.get("version", "1"))
        for chunk in payload.get("chunks", []):
            chunk_text = str(chunk.get("text", ""))
            embedding = chunk.get("embedding", [])
            if not chunk_text:
                continue

            if not use_keyword_fallback and embedding:
                score = _cosine_score(query_vec, embedding)
            else:
                # Fallback path scores across all chunks from all files.
                score = _keyword_score(query_tokens, chunk_text)
            candidates.append(
                {
                    "score": score,
                    "file_id": file_id,
                    "filename": filename,
                    "version": version,
                    "chunk_index": chunk.get("chunk_index"),
                    "text": chunk_text,
                }
            )

    candidates.sort(key=lambda item: item.get("score", 0.0), reverse=True)
    settings = get_settings()
    # Keyword overlap is a different scale from cosine similarity.
    min_score = 0.15 if use_keyword_fallback else float(settings.rag_min_score)
    return select_chunks(candidates, top_k=top_k, min_score=min_score)


# Backward-compatible no-op for earlier integration points.
def add_chunks(bot_id: int, file_id: int, chunks: List[str]) -> None:
    _ = (bot_id, file_id, chunks)


def delete_file(bot_id: int, file_id: int) -> None:
    _ = (bot_id, file_id)
