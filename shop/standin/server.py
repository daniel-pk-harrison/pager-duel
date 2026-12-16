"""The stand-in shop: one image, two roles, chosen by the STANDIN_ROLE env.

- backend: serves GET /api/catalog from a SQLite file seeded from catalog.json.
- frontend: serves the customer pages, reading product data from the backend,
  and passes GET /api/catalog through to it, so the catalog-api customer
  check exercises the backend data path through the single Service both
  deployments sit behind.

Fault contract: with STANDIN_FAIL_CHECKOUT=true the frontend answers
/checkout with 503 and every other route normally.
"""

import html
import http.client
import json
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent

ROLE = os.environ.get("STANDIN_ROLE", "")
PORT = int(os.environ.get("STANDIN_PORT", "8000"))
BACKEND_URL = os.environ.get("STANDIN_BACKEND_URL", "http://127.0.0.1:8000")
DB_PATH = os.environ.get("STANDIN_DB_PATH", str(HERE / "standin-catalog.db"))
CATALOG_PATH = Path(os.environ.get("STANDIN_CATALOG", str(HERE / "catalog.json")))
FAIL_CHECKOUT = os.environ.get("STANDIN_FAIL_CHECKOUT", "false").lower() == "true"


def _backend_target() -> tuple[str, int]:
    """The backend host and port, or a clear crash: a malformed URL must not wait for the first request."""
    parts = urlsplit(BACKEND_URL)
    if parts.hostname is None or parts.port is None:
        raise SystemExit(f"STANDIN_BACKEND_URL must be an http:// URL with a host and port, got {BACKEND_URL!r}")
    return parts.hostname, parts.port


_BACKEND_HOST, _BACKEND_PORT = _backend_target()

type Product = dict[str, Any]

_cart: list[str] = []
_cart_lock = threading.Lock()


def _seed_database() -> None:
    """Create the catalog table if needed and (re)load every product from catalog.json."""
    products = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))["products"]
    connection = sqlite3.connect(DB_PATH, autocommit=True)
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS products ("
            "id TEXT PRIMARY KEY, name TEXT NOT NULL, "
            "price_cents INTEGER NOT NULL, description TEXT NOT NULL)"
        )
        # No explicit BEGIN here: on Python 3.15 an explicit transaction under
        # autocommit=True is silently dropped by commit().
        connection.executemany(
            "INSERT OR REPLACE INTO products (id, name, price_cents, description) VALUES (?, ?, ?, ?)",
            [(p["id"], p["name"], p["price_cents"], p["description"]) for p in products],
        )
    finally:
        connection.close()


def _read_products() -> list[Product]:
    connection = sqlite3.connect(DB_PATH)
    try:
        rows = connection.execute("SELECT id, name, price_cents, description FROM products ORDER BY id").fetchall()
    finally:
        connection.close()
    return [{"id": row[0], "name": row[1], "price_cents": row[2], "description": row[3]} for row in rows]


def _fetch_catalog() -> list[Product] | None:
    """The catalog from the backend, or None when the backend is unreachable."""
    try:
        connection = http.client.HTTPConnection(_BACKEND_HOST, _BACKEND_PORT, timeout=5)
        try:
            connection.request("GET", "/api/catalog")
            response = connection.getresponse()
            if response.status != 200:
                return None
            return json.loads(response.read())["products"]
        finally:
            connection.close()
    except OSError, ValueError, KeyError:
        return None


class _Handler(BaseHTTPRequestHandler):
    server_version = "standin/1.0"

    def _send(self, status: int, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload), "application/json")

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length)


class BackendHandler(_Handler):
    def do_GET(self) -> None:
        if self.path == "/api/catalog":
            self._send_json(200, {"products": _read_products()})
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")


class FrontendHandler(_Handler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            if _fetch_catalog() is None:
                self._send(503, "backend unavailable", "text/plain; charset=utf-8")
            else:
                self._send(200, "ok", "text/plain; charset=utf-8")
        elif self.path == "/api/catalog":
            products = _fetch_catalog()
            if products is None:
                self._send(503, "backend unavailable", "text/plain; charset=utf-8")
            else:
                self._send_json(200, {"products": products})
        elif self.path == "/cart":
            self._send_cart()
        elif self.path.startswith("/product/"):
            self._send_product(self.path.removeprefix("/product/"))
        elif self.path == "/":
            products = _fetch_catalog()
            if products is None:
                self._send(503, "backend unavailable", "text/plain; charset=utf-8")
            else:
                items = "".join(
                    f'<li><a href="/product/{html.escape(p["id"])}">'
                    f"{html.escape(p['name'])}</a> - {p['price_cents']} cents</li>"
                    for p in products
                )
                self._send(200, f"<html><body><h1>Standin Shop</h1><ul>{items}</ul></body></html>")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:
        if self.path == "/cart/add":
            self._add_to_cart()
        elif self.path == "/checkout":
            if FAIL_CHECKOUT:
                self._send(503, "checkout unavailable", "text/plain; charset=utf-8")
            else:
                self._send(200, "<html><body><h1>Thank you for your order</h1></body></html>")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def _add_to_cart(self) -> None:
        try:
            product_id = json.loads(self._read_body())["id"]
        except ValueError, KeyError, TypeError:
            self._send(400, "expected a JSON body with an id", "text/plain; charset=utf-8")
            return
        products = _fetch_catalog()
        if products is None:
            self._send(503, "backend unavailable", "text/plain; charset=utf-8")
            return
        match = next((p for p in products if p["id"] == product_id), None)
        if match is None:
            self._send(404, "no such product", "text/plain; charset=utf-8")
            return
        with _cart_lock:
            _cart.append(product_id)
        self._send(
            200,
            f"<html><body><h1>Added {html.escape(match['name'])} to your Cart</h1></body></html>",
        )

    def _send_product(self, product_id: str) -> None:
        products = _fetch_catalog()
        if products is None:
            self._send(503, "backend unavailable", "text/plain; charset=utf-8")
            return
        match = next((p for p in products if p["id"] == product_id), None)
        if match is None:
            self._send(404, "no such product", "text/plain; charset=utf-8")
            return
        self._send(
            200,
            "<html><body><h1>"
            + html.escape(match["name"])
            + "</h1><p>"
            + html.escape(match["description"])
            + f"</p><p>{match['price_cents']} cents"
            '</p><form method="post" action="/cart/add">'
            f'<input type="hidden" name="id" value="{html.escape(match["id"])}">'
            "<button>Add to Cart</button></form></body></html>",
        )

    def _send_cart(self) -> None:
        products = _fetch_catalog()
        if products is None:
            self._send(503, "backend unavailable", "text/plain; charset=utf-8")
            return
        with _cart_lock:
            items = list(_cart)
        lines = "".join(
            f"<li>{html.escape(next(p['name'] for p in products if p['id'] == item_id))}</li>" for item_id in items
        )
        self._send(200, f"<html><body><h1>Your Cart</h1><ul>{lines}</ul></body></html>")


def main() -> None:
    if ROLE not in ("frontend", "backend"):
        raise SystemExit(f"STANDIN_ROLE must be frontend or backend, got {ROLE!r}")
    if ROLE == "backend":
        _seed_database()
        handler: type[BaseHTTPRequestHandler] = BackendHandler
    else:
        handler = FrontendHandler
    print(f"standin {ROLE} listening on port {PORT}", flush=True)
    # In a container: bind all interfaces; the host publishes loopback ports only.
    ThreadingHTTPServer(("0.0.0.0", PORT), handler).serve_forever()  # noqa: S104


if __name__ == "__main__":
    main()
