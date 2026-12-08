from abc import ABC, abstractmethod


class BaseLLMProvider(ABC):

    @abstractmethod
    def chat(self, question, context=""):
        pass

    @abstractmethod
    def analyze_document(self, text, instruction):
        pass

    @abstractmethod
    def generate_document(self, prompt, context=""):
        pass