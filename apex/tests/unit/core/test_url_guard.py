import pytest

from apex.core.url_guard import UrlBlockedError, check_url, private_urls_allowed

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def blocked(url, allow_private=False, resolver=PUBLIC):
    with pytest.raises(UrlBlockedError):
        check_url(url, allow_private=allow_private, resolver=resolver)


def ok(url, allow_private=False, resolver=PUBLIC):
    check_url(url, allow_private=allow_private, resolver=resolver)


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest",
        "http://169.254.1.1/",
        "http://[fe80::1]/",
        "http://metadata.google.internal/",
        "http://[fd00:ec2::254]/",
        "http://0.0.0.0:8000/",
        "http://[::]/",
        "http://[::ffff:169.254.169.254]/",
    ],
)
def test_always_blocked_even_with_private_allowed(url):
    blocked(url)
    blocked(url, allow_private=True)


def test_dns_to_link_local_or_metadata_blocked_even_if_private_allowed():
    blocked("https://evil.example/", True, lambda h: ["93.184.216.34", "169.254.169.254"])


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434/v1", "http://[::1]/", "http://10.0.0.5/", "http://192.168.1.2/"])
def test_loopback_and_private_need_flag(url):
    blocked(url)
    ok(url, allow_private=True)


def test_single_label_host_needs_flag():
    resolver = lambda h: ["172.18.0.3"]  # noqa: E731
    blocked("http://embeddings:8080/v1", resolver=resolver)
    ok("http://embeddings:8080/v1", allow_private=True, resolver=resolver)


def test_dns_returning_private_ip_blocked_without_flag():
    resolver = lambda h: ["93.184.216.34", "10.1.2.3"]  # noqa: E731
    blocked("https://rebind.example/v1", resolver=resolver)
    ok("https://rebind.example/v1", allow_private=True, resolver=resolver)


def test_public_host_and_scheme():
    ok("https://api.example.com/v1")
    blocked("file:///etc/passwd")
    blocked("ftp://example.com")
    blocked("not a url")


def test_message_does_not_reveal_host():
    with pytest.raises(UrlBlockedError) as e:
        check_url("http://10.9.9.9/", allow_private=False)
    assert "10.9.9.9" not in str(e.value)


def test_private_flag_only_for_self_hosted_providers():
    assert private_urls_allowed("ollama", True)
    assert private_urls_allowed("openai_compatible", True)
    assert not private_urls_allowed("openai", True)
    assert not private_urls_allowed("ollama", False)
