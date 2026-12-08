import os
import time

from document_processor import load_faiss_index, load_chunks, search_chunks, search_chunks_with_scores
from llm.llm_service import LLMService
from performance import logger as performance_logger


class NoRetrievedPassagesError(Exception):
    """Raised when a document has no passages to ground an answer in."""


def retrieve_document_passages(filename, query, user_id, index_folder=None, metadata_folder=None, k=2):
    """Retrieve passages from a user's persisted document index."""
    base_document_name = os.path.splitext(os.path.basename(filename))[0]
    document_name = f"user_{user_id}_{base_document_name}"
    index = load_faiss_index(document_name, index_folder)
    chunks = load_chunks(document_name, metadata_folder)
    if index.ntotal != len(chunks):
        raise ValueError("The saved document index and chunk metadata do not match.")
    results = search_chunks(query, chunks, index, k=k)
    if not results:
        raise NoRetrievedPassagesError("No passages were retrieved from this document.")
    started = time.perf_counter()
    context = "\n\n".join(results)
    performance_logger.info(
        "operation=context_construction retrieved_chunks=%d context_chars=%d duration_ms=%.1f",
        len(results), len(context), (time.perf_counter() - started) * 1000,
    )
    return context, results


def retrieve_multiple_document_passages(
    filenames,
    query,
    user_id,
    index_folder=None,
    metadata_folder=None,
    per_document=2,
    max_context_chars=24000,
):
    """Retrieve a balanced set of passages from only the supplied user-owned documents."""
    started = time.perf_counter()
    per_document_results = []
    for filename in filenames:
        base_document_name = os.path.splitext(os.path.basename(filename))[0]
        document_key = f"user_{user_id}_{base_document_name}"
        index = load_faiss_index(document_key, index_folder)
        chunks = load_chunks(document_key, metadata_folder)
        if index.ntotal != len(chunks):
            raise ValueError(f"The saved index and chunk metadata do not match for {filename}.")
        matches = search_chunks_with_scores(query, chunks, index, k=per_document)
        if matches:
            for match in matches:
                match["document_name"] = filename
            per_document_results.append(matches)

    if not per_document_results:
        raise NoRetrievedPassagesError("No passages were retrieved from the selected documents.")

    # Interleave sources so a long or high-scoring first paper cannot fill the
    # complete prompt before the other selected papers are considered.
    sources = []
    for offset in range(max(map(len, per_document_results))):
        for matches in per_document_results:
            if offset < len(matches):
                sources.append(matches[offset])

    bounded_sources = []
    used_chars = 0
    for source in sources:
        source_text = source["text"]
        label = f"[Source: {source['document_name']} | Passage {source['chunk_index'] + 1}]\n"
        remaining = max_context_chars - used_chars - len(label)
        if remaining <= 0:
            break
        bounded_text = source_text[:remaining]
        bounded_sources.append({**source, "text": bounded_text})
        used_chars += len(label) + len(bounded_text) + 2

    context = "\n\n".join(
        f"[Source: {source['document_name']} | Passage {source['chunk_index'] + 1}]\n{source['text']}"
        for source in bounded_sources
    )
    performance_logger.info(
        "operation=multi_document_retrieval documents=%d passages=%d context_chars=%d duration_ms=%.1f",
        len(filenames), len(bounded_sources), len(context), (time.perf_counter() - started) * 1000,
    )
    return context, bounded_sources


def answer_question_with_sources(file_path, question, user_id, index_folder=None, metadata_folder=None):
    started = time.perf_counter()
    context, results = retrieve_document_passages(
        os.path.basename(file_path), question, user_id, index_folder, metadata_folder
    )
    answer = LLMService().chat(question, context)
    performance_logger.info(
        "operation=document_question total_before_persistence_ms=%.1f",
        (time.perf_counter() - started) * 1000,
    )
    return answer, results


def answer_question(file_path, question, user_id, index_folder=None, metadata_folder=None):
    answer, _sources = answer_question_with_sources(
        file_path, question, user_id, index_folder, metadata_folder
    )
    return answer
