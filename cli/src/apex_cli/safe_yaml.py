"""YAML without anchors, aliases or merge keys (same behaviour as the server, `apex.packs.safe_yaml`): a document cannot expand beyond its size."""

from __future__ import annotations

from typing import Any

import yaml
from yaml.nodes import MappingNode

MERGE_TAG = "tag:yaml.org,2002:merge"


class UnsafeYamlError(yaml.YAMLError):
    """The document uses a feature that could make it expand: alias, anchor or merge key."""


class NoAliasLoader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise UnsafeYamlError("YAML aliases are not allowed")
        if getattr(self.peek_event(), "anchor", None) is not None:  # type: ignore[no-untyped-call]  # types-PyYAML leaves peek_event untyped
            raise UnsafeYamlError("YAML anchors are not allowed")
        return super().compose_node(parent, index)

    def flatten_mapping(self, node: MappingNode) -> None:
        if any(key.tag == MERGE_TAG for key, _ in node.value):
            raise UnsafeYamlError("YAML merge keys are not allowed")
        super().flatten_mapping(node)


def load_untrusted(text: str) -> Any:
    """Parse `text`; raises `yaml.YAMLError` (`UnsafeYamlError` for aliases, anchors and merge keys; else bad syntax) or `RecursionError` (deep nesting)."""
    return yaml.load(text, Loader=NoAliasLoader)  # noqa: S506 - SafeLoader subclass
