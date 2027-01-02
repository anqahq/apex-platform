import httpx
import pytest

from apex_cli.client import ApexClient, ApexError, check_url, clean_api_key, client_from_env

KEY = "apex_secretvalue"


def make(handler, key=KEY, url="https://apex.test"):
    return ApexClient(url, key, httpx.MockTransport(handler))


def test_key_is_stripped_of_whitespace_and_newlines():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={})

    make(handler, key=f"  {KEY}\n").get("/x")
    assert seen["auth"] == f"Bearer {KEY}"


@pytest.mark.parametrize("bad", ["ap ex_key", "apex_\x00key", "apéx_key", "a\nb", "   "])
def test_bad_key_is_rejected_without_being_echoed(bad):
    with pytest.raises(ApexError) as err:
        clean_api_key(bad)
    assert bad.strip() not in str(err.value) or not bad.strip()


def test_protocol_errors_never_carry_the_key():
    def handler(request):
        raise httpx.LocalProtocolError(f"Illegal header value b'Bearer {KEY}'")

    with pytest.raises(ApexError) as err:
        make(handler).get("/x")
    assert KEY not in str(err.value) and "LocalProtocolError" in str(err.value)


def test_error_bodies_are_redacted_and_truncated():
    body = {"detail": f"bad key {KEY} " + "x" * 2000}
    with pytest.raises(ApexError) as err:
        make(lambda r: httpx.Response(401, json=body)).get("/x")
    assert KEY not in str(err.value) and len(str(err.value)) < 700


def test_redirect_is_an_error_not_followed():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://evil.test/"})

    with pytest.raises(ApexError, match="302"):
        make(handler).get("/x")
    assert calls == ["apex.test"]


def test_non_json_success_is_an_error():
    with pytest.raises(ApexError, match="not JSON"):
        make(lambda r: httpx.Response(200, text="<html>")).get("/x")


@pytest.mark.parametrize("url", ["http://apex.example.com", "ftp://x", "apex.example.com", "https://", "https://[bad", "https://a.b:notaport"])
def test_insecure_or_invalid_url_is_rejected(url):
    with pytest.raises(ApexError):
        check_url(url)


@pytest.mark.parametrize("url", ["http://localhost:8000", "http://127.0.0.1:8000/", "http://[::1]:8000", "https://a.b"])
def test_https_or_local_url_is_accepted(url):
    assert check_url(url).startswith("http")


def test_client_from_env_names_missing_variables():
    with pytest.raises(ApexError, match="APEX_URL and APEX_API_KEY"):
        client_from_env({})


def test_key_straddling_the_truncation_point_is_still_redacted():
    body = {"detail": "x" * 497 + KEY}
    with pytest.raises(ApexError) as err:
        make(lambda r: httpx.Response(400, json=body)).get("/x")
    assert KEY not in str(err.value) and "apex_" not in str(err.value)
