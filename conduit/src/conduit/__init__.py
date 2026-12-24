"""Conduit - Simple, functional LLM orchestration for Python."""

from conduit.providers.azure_openai import AzureOpenAIModel
from conduit.providers.openai_compatible import OpenAICompatibleModel

__version__ = "0.1.0"

AzureOpenAIChat = AzureOpenAIModel
OpenAICompatibleChat = OpenAICompatibleModel

__all__ = [
    "__version__",
    "AzureOpenAIChat",
    "AzureOpenAIModel",
    "OpenAICompatibleChat",
    "OpenAICompatibleModel",
]
