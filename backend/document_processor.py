import os
import pickle
import threading
import time
from collections import OrderedDict

import pdfplumber
from docx import Document
from performance import logger as performance_logger

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_model = None
_model_lock = threading.Lock()

# Bounded in-memory cache for persisted FAISS indexes and chunk metadata.
# File modification time and size are used to invalidate stale entries.
_ARTIFACT_CACHE_MAX_ENTRIES = 16
_artifact_cache = OrderedDict()
_artifact_cache_lock = threading.RLock()


def _cached_artifact(cache_key, path, loader):
    """Load an artifact once and reuse it until its file changes."""
    try:
        stat = os.stat(path)
    except OSError:
        with _artifact_cache_lock:
            _artifact_cache.pop(cache_key, None)
        raise

    fingerprint = (stat.st_mtime_ns, stat.st_size)

    with _artifact_cache_lock:
        cached = _artifact_cache.get(cache_key)

        if cached is not None and cached[0] == fingerprint:
            _artifact_cache.move_to_end(cache_key)
            return cached[1]

    started = time.perf_counter()
    value = loader(path)
    elapsed_ms = (time.perf_counter() - started) * 1000

    # Check again before caching in case the file changed during loading.
    try:
        current_stat = os.stat(path)
        current_fingerprint = (
            current_stat.st_mtime_ns,
            current_stat.st_size,
        )
    except OSError:
        current_fingerprint = None

    if current_fingerprint == fingerprint:
        with _artifact_cache_lock:
            _artifact_cache[cache_key] = (fingerprint, value)
            _artifact_cache.move_to_end(cache_key)

            while len(_artifact_cache) > _ARTIFACT_CACHE_MAX_ENTRIES:
                _artifact_cache.popitem(last=False)

    performance_logger.info(
        "operation=artifact_cache_load artifact_type=%s duration_ms=%.1f cache_hit=false",
        cache_key[0],
        elapsed_ms,
    )

    return value

def _get_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                started = time.perf_counter()
                try:
                    from sentence_transformers import SentenceTransformer
                    _model = SentenceTransformer(os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2"))
                except Exception:
                    performance_logger.exception(
                        "Embedding runtime initialization failed; inspect the dependency and host policy logs."
                    )
                    raise
                finally:
                    performance_logger.info(
                        "performance operation=embedding_model_initialization duration_ms=%.1f success=%s",
                        (time.perf_counter() - started) * 1000, _model is not None,
                    )
    return _model


def extract_text(file_path):
    extension = os.path.splitext(file_path)[1].lower()
    if extension == ".pdf":
        with pdfplumber.open(file_path) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages).strip()
    if extension == ".docx":
        doc = Document(file_path)
        return "\n".join(p.text for p in doc.paragraphs).strip()
    if extension == ".txt":
        with open(file_path, "r", encoding="utf-8-sig") as file:
            return file.read().strip()
    raise ValueError("Unsupported file format")


def chunk_text(text, chunk_size=900, overlap=120):
    text = (text or "").strip()
    if not text:
        return []
    step = max(1, chunk_size - overlap)
    return [text[i:i + chunk_size] for i in range(0, len(text), step)]


def create_embeddings(chunks):
    if not chunks:
        return []

    started = time.perf_counter()
    model = _get_model()

    vectors = model.encode(
        chunks,
        batch_size=32,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    ).astype("float32", copy=False)

    performance_logger.info(
        "operation=embedding_generation "
        "chunks=%d batch_size=32 duration_ms=%.1f",
        len(chunks),
        (time.perf_counter() - started) * 1000,
    )

    return vectors


def create_faiss_index(embeddings):
    import faiss
    import numpy as np

    vectors = np.asarray(embeddings, dtype="float32")
    if vectors.ndim != 2 or vectors.shape[0] == 0:
        raise ValueError("At least one text embedding is required")
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return index


def search_chunks(question, chunks, index, k=2):
    if not chunks:
        return []
    import numpy as np

    started = time.perf_counter()
    vector = _get_model().encode([question], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
    embedded = time.perf_counter()
    _scores, indices = index.search(vector, min(k, len(chunks)))
    results = [chunks[i] for i in indices[0] if 0 <= i < len(chunks)]
    finished = time.perf_counter()
    performance_logger.info(
        "operation=vector_retrieval query_embedding_ms=%.1f faiss_search_ms=%.1f chunks=%d returned=%d total_ms=%.1f",
        (embedded - started) * 1000, (finished - embedded) * 1000,
        len(chunks), len(results), (finished - started) * 1000,
    )
    return results


def search_chunks_with_scores(question, chunks, index, k=2):
    """Return real FAISS matches with their source chunk offsets and scores."""
    if not chunks:
        return []
    import numpy as np

    started = time.perf_counter()
    vector = _get_model().encode(
        [question], convert_to_numpy=True, normalize_embeddings=True
    ).astype("float32")
    embedded = time.perf_counter()
    scores, indices = index.search(vector, min(k, len(chunks)))
    matches = [
        {"chunk_index": int(chunk_index), "score": float(score), "text": chunks[int(chunk_index)]}
        for score, chunk_index in zip(scores[0], indices[0])
        if 0 <= int(chunk_index) < len(chunks)
    ]
    finished = time.perf_counter()
    performance_logger.info(
        "operation=vector_retrieval query_embedding_ms=%.1f faiss_search_ms=%.1f chunks=%d returned=%d total_ms=%.1f",
        (embedded - started) * 1000, (finished - embedded) * 1000,
        len(chunks), len(matches), (finished - started) * 1000,
    )
    return matches


def retrieve_context(file_path, query, k=5):
    chunks = chunk_text(extract_text(file_path))
    if not chunks:
        return "", []
    results = search_chunks(query, chunks, create_faiss_index(create_embeddings(chunks)), k)
    return "\n\n".join(results), results


def _artifact_path(folder, filename, suffix):
    safe_name = os.path.basename(filename)
    if safe_name != filename or not safe_name:
        raise ValueError("Invalid artifact identifier")
    return os.path.join(folder or os.path.join(_BASE_DIR, "indexes"), safe_name + suffix)


def save_faiss_index(index, filename, folder=None):
    import faiss

    folder = folder or os.path.join(_BASE_DIR, "indexes")
    os.makedirs(folder, exist_ok=True)
    faiss.write_index(index, _artifact_path(folder, filename, ".index"))


def load_faiss_index(filename, folder=None):
    import faiss

    folder = folder or os.path.join(_BASE_DIR, "indexes")
    path = _artifact_path(folder, filename, ".index")
    cache_key = ("faiss", os.path.abspath(path))

    return _cached_artifact(
        cache_key,
        path,
        faiss.read_index,
    )


def save_chunks(chunks, filename, folder=None):
    folder = folder or os.path.join(_BASE_DIR, "metadata")
    os.makedirs(folder, exist_ok=True)
    with open(_artifact_path(folder, filename, ".pkl"), "wb") as file:
        pickle.dump(chunks, file)


def load_chunks(filename, folder=None):
    folder = folder or os.path.join(_BASE_DIR, "metadata")
    path = _artifact_path(folder, filename, ".pkl")
    cache_key = ("chunks", os.path.abspath(path))

    def loader(file_path):
        with open(file_path, "rb") as file:
            return pickle.load(file)

    return _cached_artifact(
        cache_key,
        path,
        loader,
    )
