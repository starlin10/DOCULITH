"""Chunked, evidence-bound document analysis backed by the configured LLM."""

import time

from llm.llm_service import LLMService
from performance import logger as performance_logger


ANALYSIS_MODES = {
    "summary_brief": (
        "Write a brief summary in one or two concise paragraphs. Include the central subject, "
        "the most important findings, and the stated conclusion."
    ),
    "summary_detailed": (
        "Write a detailed summary with clear headings for the subject, main ideas, findings, "
        "important evidence, and conclusions. Preserve qualifications and uncertainty."
    ),
    "summary_section_by_section": (
        "Summarize this portion section by section. Preserve headings that appear in the text. "
        "If a boundary cuts through a section, label it as a continuation rather than inventing a heading."
    ),
    "summary_executive": (
        "Write an executive summary for a decision-maker: purpose, key findings, implications, "
        "risks or limitations, and recommended next steps only when the document states them."
    ),
    "key_points": (
        "Extract the main ideas, important findings, key arguments, facts, conclusions, "
        "limitations or risks, and action items when present. For research papers, also report "
        "the objective, problem, methodology, dataset, evaluation metrics, results, limitations, "
        "and future work when present. For each field, distinguish 'not reported' from a reported "
        "absence. Do not infer or fabricate missing details. Use concise labeled bullets."
    ),
}

CHUNK_CHARS = 12000
CHUNK_OVERLAP = 300


def _chunks(text):
    step = CHUNK_CHARS - CHUNK_OVERLAP
    return [text[start:start + CHUNK_CHARS] for start in range(0, len(text), step)]


def analyze_document_text(text, mode, llm_service=None):
    """Analyze all extracted text; long documents use a map/reduce pass."""
    if mode not in ANALYSIS_MODES:
        raise ValueError("Unsupported document analysis mode.")
    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("No readable text was found in this document.")

    service = llm_service or LLMService()
    pieces = _chunks(clean_text)
    started = time.perf_counter()
    instruction = ANALYSIS_MODES[mode]
    if len(pieces) == 1:
        result = service.analyze_document(pieces[0], instruction)
    else:
        partials = []
        for position, piece in enumerate(pieces, start=1):
            partial_instruction = (
                f"{instruction}\nThis is part {position} of {len(pieces)}. Analyze only its "
                "contents; do not infer document-wide conclusions that are not in this part."
            )
            partials.append(service.analyze_document(piece, partial_instruction))
        synthesis_instruction = (
            f"Synthesize these partial analyses into one {mode.replace('_', ' ')}. "
            "Remove repetition, preserve material differences and caveats, and do not add facts. "
            "If the partial analyses do not report a requested detail, label it not reported."
        )
        result = service.analyze_document("\n\n--- Analysis part ---\n\n".join(partials), synthesis_instruction)

    performance_logger.info(
        "operation=document_analysis mode=%s chunks=%d source_chars=%d duration_ms=%.1f",
        mode, len(pieces), len(clean_text), (time.perf_counter() - started) * 1000,
    )
    return result
