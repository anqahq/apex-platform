"""Self-registration policy."""

OPEN_BY_DEFAULT_ENVIRONMENTS = frozenset({"development", "test"})

SIGNUP_CLOSED_MESSAGE = "Sign-up is closed on this server. Ask an administrator for an invitation."


def effective_allow_signup(explicit: bool | None, environment: str) -> bool:
    if explicit is not None:
        return explicit
    return environment.strip().lower() in OPEN_BY_DEFAULT_ENVIRONMENTS
