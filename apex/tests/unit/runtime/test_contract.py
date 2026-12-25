from apex.runtime import ChatMessage, ProviderError, Usage, user_content


def test_aggregate_sums_all_calls():
    total = Usage.aggregate(
        [Usage.of(10, 5), Usage.of(20, 7, cache_read_tokens=3), Usage.of(1, 1, 5)]
    )
    assert (total.input_tokens, total.output_tokens, total.total_tokens) == (31, 13, 47)
    assert total.cache_read_tokens == 3
    assert total.cache_creation_tokens is None


def test_aggregate_handles_missing_usage():
    assert Usage.aggregate([None, Usage.of(2, 3), None]).total_tokens == 5
    empty = Usage.aggregate([])
    assert empty.total_tokens == 0 and empty.cache_read_tokens is None


def test_stored_round_trip_with_tool_calls_and_images():
    stored = [
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "t", "arguments": {"a": 1}}}
            ],
        },
        {"role": "tool", "content": "ok", "tool_call_id": "c1", "name": "t"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "see"},
                {"type": "image", "source": {"type": "base64", "data": "xx", "media_type": "image/png"}},
            ],
        },
    ]
    assert [ChatMessage.from_stored(m).to_stored() for m in stored] == stored


def test_user_content_builds_blocks_and_skips_other_types():
    assert user_content("hi", []) == "hi"
    blocks = user_content(
        "hi",
        [
            {"media_type": "image/png", "data": "d"},
            {"media_type": "text/plain", "data": "d"},
        ],
    )
    assert [b.type for b in blocks] == ["text", "image"]


def test_provider_error_retryable_flag():
    assert ProviderError("x", retryable=True).retryable
    assert not ProviderError("x").retryable
