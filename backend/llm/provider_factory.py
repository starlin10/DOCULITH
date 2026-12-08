import os

from flask import current_app, has_app_context


class ProviderFactory:
    """Resolve only an explicitly configured provider adapter."""

    @staticmethod
    def get_provider(provider=None):
        if provider is None:
            if has_app_context():
                provider = current_app.config.get("LLM_PROVIDER", "gemini")
            else:
                provider = os.getenv("LLM_PROVIDER", "gemini")
        provider = str(provider).strip().lower()
        if provider not in {"gemini", "groq"}:
            raise ValueError("Unsupported LLM_PROVIDER. Choose gemini or groq.")

        if provider == "gemini":
            from llm.providers.gemini_provider import GeminiProvider
            return GeminiProvider()
        from llm.providers.groq_provider import GroqProvider
        return GroqProvider()
