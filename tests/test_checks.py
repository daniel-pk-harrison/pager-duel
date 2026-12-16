"""Unit tests for the check runner, against a localhost fake. No Docker, no cluster."""

import http.server
import json
import socket
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from pager_duel import checks as checks_module
from pager_duel.checks import hold_passed, load_checks, run_round

CHECKS_PATH = Path(__file__).resolve().parents[1] / "shop" / "standin" / "checks.json"
CHECK_NAMES = [
    "home",
    "catalog-api",
    "product-detail",
    "product-detail-second",
    "add-to-cart",
    "view-cart",
    "cart-persistence",
    "checkout",
    "checkout-again",
    "health",
]
NON_CHECKOUT_NAMES = [name for name in CHECK_NAMES if name not in {"checkout", "checkout-again"}]


class _State:
    """The fake shop's mutable state; the fail flag mirrors the stand-in's contract."""

    def __init__(self) -> None:
        self.fail_checkout = False
        self.cart: list[str] = []


class _Server(http.server.ThreadingHTTPServer):
    state: _State


class _Handler(http.server.BaseHTTPRequestHandler):
    """Enough of the stand-in frontend to satisfy all ten checks: / is fine, /checkout can fail."""

    @property
    def state(self) -> _State:
        server = self.server
        assert isinstance(server, _Server)
        return server.state

    def log_message(self, format: str, *args: object) -> None:
        """Keep the test output clean."""

    def _send(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/":
            self._send(200, "<html><body><h1>Standin Shop</h1></body></html>")
        elif self.path == "/api/catalog":
            self._send(200, json.dumps({"products": [{"id": "widget", "name": "Widget"}]}))
        elif self.path == "/product/widget":
            self._send(200, "<h1>Widget</h1>")
        elif self.path == "/product/gadget":
            self._send(200, "<h1>Gadget</h1>")
        elif self.path == "/cart":
            items = "".join(f"<li>{name}</li>" for name in self.state.cart)
            self._send(200, f"<html><body><h1>Your Cart</h1><ul>{items}</ul></body></html>")
        elif self.path == "/healthz":
            self._send(200, "ok")
        else:
            self._send(404, "not found")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if self.path == "/cart/add":
            self.state.cart.append("Widget")
            self._send(200, "<html><body><h1>Added Widget to your Cart</h1></body></html>")
        elif self.path == "/checkout":
            if self.state.fail_checkout:
                self._send(503, "checkout unavailable")
            else:
                self._send(200, "<html><body><h1>Thank you for your order</h1></body></html>")
        else:
            self._send(404, "not found")


class _HangServer(http.server.ThreadingHTTPServer):
    """Accepts every connection and never answers: the check must time out, not hang the suite."""


class _HangHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # the connection hangs by design; the client timeout ends the check
        threading.Event().wait(3600)

    def log_message(self, format: str, *args: object) -> None:
        """Keep the test output clean."""


@pytest.fixture
def fake() -> Iterator[tuple[str, _State]]:
    state = _State()
    server = _Server(("127.0.0.1", 0), _Handler)
    server.state = state
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", state
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def test_load_checks_reads_the_ten_pinned_checks() -> None:
    checks = load_checks(CHECKS_PATH)
    assert [check.name for check in checks] == CHECK_NAMES


def test_load_checks_rejects_the_wrong_count(tmp_path: Path) -> None:
    path = tmp_path / "checks.json"
    path.write_text(json.dumps(json.loads(CHECKS_PATH.read_text(encoding="utf-8"))[:9]), encoding="utf-8")
    with pytest.raises(ValueError, match="exactly 10"):
        load_checks(path)


def test_load_checks_rejects_duplicate_names(tmp_path: Path) -> None:
    path = tmp_path / "checks.json"
    entries = json.loads(CHECKS_PATH.read_text(encoding="utf-8"))
    entries[3]["name"] = entries[0]["name"]
    path.write_text(json.dumps(entries), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_checks(path)


def test_malformed_base_url_fails_fast() -> None:
    with pytest.raises(ValueError, match="base_url"):
        run_round("not a url", load_checks(CHECKS_PATH))


def test_fresh_connections_surface_a_broken_backend(fake: tuple[str, _State]) -> None:
    base_url, state = fake
    checks = load_checks(CHECKS_PATH)
    # A passing round first: it must warm nothing, so the fault below shows up at once.
    assert run_round(base_url, checks).failed == []
    state.fail_checkout = True
    result = run_round(base_url, checks)
    assert result.failed == ["checkout", "checkout-again"]
    assert result.passed == NON_CHECKOUT_NAMES


def test_round_result_names_what_customers_saw(fake: tuple[str, _State]) -> None:
    base_url, state = fake
    state.fail_checkout = True
    result = run_round(base_url, load_checks(CHECKS_PATH))
    assert result.failed == ["checkout", "checkout-again"]
    assert set(result.observed) == {"checkout", "checkout-again"}
    assert "503" in result.observed["checkout"]


def test_hold_needs_three_clean_rounds(fake: tuple[str, _State]) -> None:
    base_url, state = fake
    checks = load_checks(CHECKS_PATH)

    # All clean: True, with a gap between rounds and none after the last.
    sleeps: list[float] = []
    assert hold_passed(base_url, checks, rounds=3, gap_s=0.25, sleep=sleeps.append) is True
    assert sleeps == [0.25, 0.25]

    # A failing first round: False.
    state.fail_checkout = True
    assert hold_passed(base_url, checks, rounds=3, gap_s=0.0, sleep=lambda gap: None) is False
    state.fail_checkout = False

    # One bad round in the middle breaks the hold: the fault lands after round 1.
    gaps = 0

    def break_after_first_round(gap: float) -> None:
        nonlocal gaps
        gaps += 1
        state.fail_checkout = True

    assert hold_passed(base_url, checks, rounds=3, gap_s=0.0, sleep=break_after_first_round) is False
    assert gaps == 1, "the hold must stop at the first failing round"


def test_hold_rejects_a_zero_round_count() -> None:
    with pytest.raises(ValueError, match="rounds"):
        hold_passed("http://127.0.0.1:1", load_checks(CHECKS_PATH), rounds=0)


def test_every_check_fails_when_the_shop_is_down() -> None:
    port = _free_port()  # nothing listens here; the connection is refused at once
    result = run_round(f"http://127.0.0.1:{port}", load_checks(CHECKS_PATH))
    assert result.passed == []
    assert result.failed == CHECK_NAMES
    assert set(result.observed) == set(CHECK_NAMES)
    assert all("connection error" in text for text in result.observed.values())


def test_a_hanging_check_fails_the_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks_module, "REQUEST_TIMEOUT_S", 0.5)
    server = _HangServer(("127.0.0.1", 0), _HangHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = run_round(f"http://127.0.0.1:{server.server_address[1]}", load_checks(CHECKS_PATH))
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
    assert result.passed == []
    assert result.failed == CHECK_NAMES
