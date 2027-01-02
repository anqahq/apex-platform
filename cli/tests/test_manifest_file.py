import pytest

from apex_cli.client import ApexError
from apex_cli.manifest_file import load_manifest


def write(tmp_path, text: str):
    (tmp_path / "apex.yaml").write_text(text)
    return tmp_path


def test_plain_manifest_loads(tmp_path):
    assert load_manifest(write(tmp_path, "version: 1\nagent: {name: helper}\n"))["agent"]["name"] == "helper"


@pytest.mark.parametrize(
    "text", ["agent: &a {name: x}\n", "x: &a {n: 1}\nagent: {<<: *a, name: x}\n", "agent: {<<: {name: x}}\n"]
)
def test_aliases_anchors_and_merge_keys_are_refused(tmp_path, text):
    with pytest.raises(ApexError, match="(?i)alias|anchor|merge"):
        load_manifest(write(tmp_path, text))


def test_deep_nesting_and_oversize_are_refused(tmp_path):
    with pytest.raises(ApexError, match="nested"):
        load_manifest(write(tmp_path, "[" * 5000))
    with pytest.raises(ApexError, match="larger than"):
        load_manifest(write(tmp_path, "# " + "x" * 70000))
