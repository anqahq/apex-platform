"""Integration tests for Azure OpenAI provider (httpx-mocked)."""

import conduit
import pytest

from conduit.errors import AuthenticationError
from conduit.providers.azure_openai import AzureOpenAIModel
from conduit.schema.messages import Message
from conduit.schema.options import ChatOptions


@pytest.mark.asyncio
async def test_azure_openai_chat_success(httpx_mock):
    url = (
        "https://my-azure.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        "?api-version=2024-02-01"
    )
    httpx_mock.add_response(
        url=url,
        method="POST",
        json={
            "id": "resp-1",
            "choices": [
                {
                    "message": {"role": "assistant", "content": "Azure reply"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        },
    )

    async with AzureOpenAIModel(
        api_key="azure-key",
        model="gpt-4o",
        azure_endpoint="https://my-azure.openai.azure.com",
        api_version="2024-02-01",
    ) as model:
        response = await model.chat([Message(role="user", content="Hi")])

    assert response.extract_content() == "Azure reply"
    request = httpx_mock.get_request()
    assert request is not None
    assert str(request.url) == url
    assert request.headers.get("api-key") == "azure-key"
    body = request.content.decode()
    assert "messages" in body
    assert '"model"' not in body


@pytest.mark.asyncio
async def test_azure_openai_chat_options_no_model_in_body(httpx_mock):
    url = (
        "https://x.openai.azure.com/openai/deployments/d1/chat/completions"
        "?api-version=2023-05-15"
    )
    httpx_mock.add_response(
        url=url,
        method="POST",
        json={
            "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        },
    )

    async with AzureOpenAIModel(
        api_key="k",
        model="d1",
        azure_endpoint="https://x.openai.azure.com/",
        api_version="2023-05-15",
    ) as model:
        await model.chat(
            [Message(role="user", content="x")],
            options=ChatOptions(temperature=0.2, max_tokens=50),
        )

    request = httpx_mock.get_request()
    payload = request.content.decode()
    assert "temperature" in payload
    assert "max_tokens" in payload
    assert '"model"' not in payload


def test_conduit_package_exports_azure():
    assert conduit.AzureOpenAIModel is AzureOpenAIModel
    assert conduit.AzureOpenAIChat is AzureOpenAIModel


def test_azure_openai_model_info():
    model = AzureOpenAIModel(
        api_key="k",
        model="my-deployment",
        azure_endpoint="https://res.openai.azure.com",
    )
    info = model.model_info()
    assert info.provider == "azure_openai"
    assert info.model == "my-deployment"


@pytest.mark.asyncio
async def test_azure_openai_auth_error(httpx_mock):
    url = (
        "https://res.openai.azure.com/openai/deployments/m/chat/completions"
        "?api-version=2024-02-01"
    )
    httpx_mock.add_response(url=url, method="POST", status_code=401)

    async with AzureOpenAIModel(
        api_key="bad",
        model="m",
        azure_endpoint="https://res.openai.azure.com",
    ) as model:
        with pytest.raises(AuthenticationError) as exc_info:
            await model.chat([Message(role="user", content="Hi")])
        assert exc_info.value.provider == "azure_openai"
