from apex.core.client_ip import parse_trusted_proxies, resolve_client_ip

TRUSTED = parse_trusted_proxies("172.30.99.0/24, 10.0.0.5")


def test_no_trusted_proxies_returns_peer():
    assert resolve_client_ip("1.2.3.4", "6.6.6.6", ()) == "1.2.3.4"


def test_untrusted_peer_cannot_spoof_forwarded_for():
    assert resolve_client_ip("1.2.3.4", "6.6.6.6", TRUSTED) == "1.2.3.4"


def test_trusted_peer_uses_forwarded_client():
    assert resolve_client_ip("172.30.99.4", "203.0.113.9", TRUSTED) == "203.0.113.9"


def test_rightmost_untrusted_hop_wins_over_spoofed_prefix():
    xff = "6.6.6.6, 203.0.113.9, 10.0.0.5"
    assert resolve_client_ip("172.30.99.4", xff, TRUSTED) == "203.0.113.9"


def test_trusted_peer_without_header_returns_peer():
    assert resolve_client_ip("172.30.99.4", None, TRUSTED) == "172.30.99.4"


def test_all_hops_trusted_returns_leftmost():
    assert resolve_client_ip("172.30.99.4", "10.0.0.5, 172.30.99.7", TRUSTED) == "10.0.0.5"


def test_garbage_hop_is_untrusted():
    assert resolve_client_ip("172.30.99.4", "not-an-ip", TRUSTED) == "not-an-ip"


def test_parse_empty_and_bare_ip():
    assert parse_trusted_proxies("") == ()
    assert len(parse_trusted_proxies("10.0.0.5")) == 1
