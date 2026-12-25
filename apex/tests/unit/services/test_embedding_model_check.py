from apex.services.embedding_model_check import embedding_model_mismatch_message


def test_no_warning_when_unknown_or_equal() -> None:
    assert embedding_model_mismatch_message(None, "m") is None
    assert embedding_model_mismatch_message("m", "m") is None


def test_warning_names_models_and_reembed_command() -> None:
    msg = embedding_model_mismatch_message("all-MiniLM-L6-v2", "BAAI/bge-small-en-v1.5")
    assert msg is not None
    assert "all-MiniLM-L6-v2" in msg and "BAAI/bge-small-en-v1.5" in msg
    assert "python -m apex.cli.reembed" in msg
