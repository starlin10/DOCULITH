"""Compatibility wrappers for the configured DocuMind LLM provider."""

from llm.llm_service import LLMService


def ask_gemini(question, context):
    """Legacy name retained; uses the backend-selected provider."""
    if not context or not context.strip():
        return "I couldn't find relevant information in the uploaded documents."
    return LLMService().chat(question, context)


def generate_document(prompt, context=None):
    """Legacy name retained; uses the backend-selected provider."""
    return LLMService().generate_document(prompt, context or "")
