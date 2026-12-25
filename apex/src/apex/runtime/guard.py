"""Contract-level validation every adapter must apply before touching a ``ModelSpec``."""

from apex.runtime.contract import ModelSpec
from apex.services.model_factory import ensure_provider_allowed


def validate_model_spec(spec: ModelSpec) -> ModelSpec:
    """Reject specs no adapter may serve (test-only ``mock`` outside the test environment).

    Raises:
        ValueError: if the provider is missing or not allowed in the spec's environment.
    """
    if not spec.provider:
        raise ValueError("provider is required")
    ensure_provider_allowed(spec.provider, spec.environment)
    return spec
