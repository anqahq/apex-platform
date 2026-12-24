"""Tests for generic OpenAI-compatible provider."""

import pytest

import conduit
from conduit.providers.openai import OpenAIModel
from conduit.providers.openai_compatible import OpenAICompatibleModel


def test_openai_compatible_is_openai_subclass():
    m = OpenAICompatibleModel(base_url="http://localhost:8000/v1", model="m")
    assert isinstance(m, OpenAIModel)


def test_openai_compatible_base_url_stripped():
    m = OpenAICompatibleModel(base_url="http://host:11434/v1/", model="llama3")
    assert m.base_url == "http://host:11434/v1"


def test_openai_compatible_requires_base_url():
    with pytest.raises(ValueError, match="base_url"):
        OpenAICompatibleModel(base_url="   ", model="x")


def test_openai_compatible_model_info():
    info = OpenAICompatibleModel(base_url="http://x/v1", model="phi3").model_info()
    assert info.provider == "openai_compatible"
    assert info.model == "phi3"


def test_package_exports():
    assert conduit.OpenAICompatibleModel is OpenAICompatibleModel
    assert conduit.OpenAICompatibleChat is OpenAICompatibleModel
