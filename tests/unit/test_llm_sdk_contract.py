import json
from contextlib import contextmanager
from functools import partial

import anthropic
import httpx
import openai

from meerax.llm import ClaudeProvider, LLMResponse, OpenAIProvider


@contextmanager
def _mock_sdk_transport(monkeypatch, sdk, client_name, base_url, response_body):
    # Older SDKs use httpx, including the versions that support Python 3.9.
    if issubclass(sdk.DefaultHttpxClient, httpx.Client):
        http = httpx
    else:
        import httpx2 as http

    requests = []

    def respond(request):
        requests.append(request)
        return http.Response(200, json=response_body)

    with sdk.DefaultHttpxClient(transport=http.MockTransport(respond), trust_env=False) as http_client:
        constructor = getattr(sdk, client_name)
        monkeypatch.setattr(
            sdk, client_name, partial(constructor, base_url=base_url, http_client=http_client, max_retries=0)
        )
        yield requests


def test_claude_real_sdk_request_and_response(monkeypatch):
    with anthropic.Anthropic(api_key="test-key", base_url="https://claude.test") as client:
        default_version = client.default_headers["anthropic-version"]

    response_body = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-4-6",
        "content": [{"type": "text", "text": "A description"}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 17, "output_tokens": 5},
    }

    with _mock_sdk_transport(monkeypatch, anthropic, "Anthropic", "https://claude.test", response_body) as requests:
        provider = ClaudeProvider(api_key="test-key")
        plain = provider.generate("Hello")
        multimodal = provider.generate(
            "Describe this",
            system="Be brief",
            images=[b"image"],
            model="claude-opus-4-6",
            max_tokens=64,
            temperature=0.0,
            top_p=0.5,
            top_k=1,
        )

    plain_request, image_request = requests
    assert plain_request.headers["anthropic-version"] == default_version
    assert json.loads(plain_request.content) == {
        "model": ClaudeProvider.DEFAULT_MODEL,
        "max_tokens": 2048,
        "messages": [{"role": "user", "content": "Hello"}],
    }
    assert image_request.method == "POST"
    assert image_request.url.path == "/v1/messages"
    assert image_request.headers["anthropic-version"] == default_version
    assert (
        image_request.headers.get("authorization") == "Bearer test-key"
        or image_request.headers.get("x-api-key") == "test-key"
    )
    assert json.loads(image_request.content) == {
        "model": "claude-opus-4-6",
        "max_tokens": 64,
        "system": "Be brief",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "aW1hZ2U="}},
                    {"type": "text", "text": "Describe this"},
                ],
            }
        ],
    }
    assert plain == multimodal == LLMResponse("A description", "claude-sonnet-4-6", 17, 5)


def test_openai_real_sdk_request_and_response(monkeypatch):
    response_body = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-4o-mini-2024-07-18",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Hello"}}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13},
    }

    with _mock_sdk_transport(monkeypatch, openai, "OpenAI", "https://openai.test/v1", response_body) as requests:
        provider = OpenAIProvider(api_key="test-key")
        multimodal = provider.generate(
            "Describe this",
            system="Be brief",
            images=[b"image"],
            model="gpt-4o",
            max_tokens=64,
            temperature=0.0,
        )
        del response_body["usage"]
        response_body["choices"][0]["message"]["content"] = None
        plain = provider.chat([{"role": "user", "content": "Hello"}], system="Be brief")

    image_request, plain_request = requests
    assert image_request.method == "POST"
    assert image_request.url.path == "/v1/chat/completions"
    assert image_request.headers["authorization"] == "Bearer test-key"
    assert json.loads(image_request.content) == {
        "model": "gpt-4o",
        "max_tokens": 64,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": "Be brief"},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,aW1hZ2U="}},
                ],
            },
        ],
    }
    assert json.loads(plain_request.content) == {
        "model": OpenAIProvider.DEFAULT_MODEL,
        "max_tokens": 2048,
        "messages": [{"role": "system", "content": "Be brief"}, {"role": "user", "content": "Hello"}],
    }
    assert multimodal == LLMResponse("Hello", "gpt-4o-mini-2024-07-18", 9, 4)
    assert plain == LLMResponse("", "gpt-4o-mini-2024-07-18", 0, 0)
