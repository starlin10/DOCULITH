from llm.provider_factory import ProviderFactory


class LLMService:

    def __init__(self, provider=None):
        self.provider = ProviderFactory.get_provider(provider)

    def chat(self, question, context="", history=None):
        return self.provider.chat(question, context, history=history)

    def analyze_document(self, text, instruction):
        return self.provider.analyze_document(text, instruction)

    def generate_document(self, prompt, context=""):
        return self.provider.generate_document(prompt, context)
