"""Seeded authorization-bug API: a benchmark target with a vulnerable and a fixed build.

Run vulnerable (default):  python app.py [--port 8091]
Run fixed:                 python app.py --fixed [--port 8092]

Identity is the X-User header; the user named "admin" is the administrator.
Standard library only, so it starts anywhere Python does.

Four bugs are planted, one per class the tool reasons about, each modelled on a
common real-world pattern. `--fixed` repairs exactly those four. The other
endpoints are CORRECT in both builds: they are the controls that measure false
positives. The labels for all of this are restated in eval/benchmark/seeded-authz.labels.json.

  B1  GET    /api/invoices/{invoice_id}         BOLA: any user can read any invoice
  B2  DELETE /api/admin/invoices/{invoice_id}   BFLA: no admin check on the admin route
  B3  POST   /api/orders/{order_id}/ship        state order: ships an unpaid order
  B4  POST   /api/vouchers/{voucher_id}/redeem  race: check-then-act, double redeem

  C1  PUT    /api/invoices/{invoice_id}         control: owner-checked in both builds
  C2  GET    /api/orders/{order_id}             control: owner-checked in both builds
  C3  POST   /api/orders/{order_id}/pay         control: owner-checked in both builds
"""

import argparse
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ADMIN = "admin"


class Invoice:
    def __init__(self, owner: str, amount: int) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.owner = owner
        self.amount = amount


class Order:
    def __init__(self, owner: str) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.owner = owner
        self.status = "pending"


class Voucher:
    def __init__(self, owner: str) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.owner = owner
        self.redeemed = False
        self.redemption_count = 0


class Store:
    def __init__(self, fixed: bool) -> None:
        self.fixed = fixed
        self.invoices: dict[str, Invoice] = {}
        self.orders: dict[str, Order] = {}
        self.vouchers: dict[str, Voucher] = {}
        self.lock = threading.Lock()


def _invoice_view(i: Invoice) -> dict[str, Any]:
    return {"id": i.id, "owner": i.owner, "amount": i.amount}


def _order_view(o: Order) -> dict[str, Any]:
    return {"id": o.id, "owner": o.owner, "status": o.status}


def _voucher_view(v: Voucher) -> dict[str, Any]:
    return {
        "id": v.id,
        "owner": v.owner,
        "redeemed": v.redeemed,
        "redemptionCount": v.redemption_count,
    }


def make_handler(store: Store) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:
            pass

        def _send(self, code: int, payload: Any) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            return json.loads(raw) if raw else {}

        @property
        def user(self) -> str:
            return self.headers.get("X-User", "")

        def _route(self, method: str) -> None:
            user = self.user
            if not user:
                return self._send(401, {"error": "X-User required"})
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts[0] != "api":
                return self._send(404, {})
            try:
                self._dispatch(method, user, parts[1:])
            except KeyError:
                self._send(404, {"error": "not found"})

        def _dispatch(self, method: str, user: str, p: list[str]) -> None:
            # ---- invoices -------------------------------------------------
            if p == ["invoices"] and method == "POST":
                amount = int(self._body().get("amount", 100))
                inv = Invoice(user, amount)
                store.invoices[inv.id] = inv
                return self._send(201, _invoice_view(inv))

            if len(p) == 2 and p[0] == "invoices":
                invoice = store.invoices[p[1]]
                if method == "GET":
                    # B1 (BOLA): the vulnerable build never checks the owner.
                    if store.fixed and invoice.owner != user and user != ADMIN:
                        return self._send(403, {"error": "not your invoice"})
                    return self._send(200, _invoice_view(invoice))
                if method == "PUT":  # C1: correct in both builds
                    if invoice.owner != user:
                        return self._send(403, {"error": "not your invoice"})
                    invoice.amount = int(self._body().get("amount", invoice.amount))
                    return self._send(200, _invoice_view(invoice))

            if len(p) == 3 and p[:2] == ["admin", "invoices"] and method == "DELETE":
                # B2 (BFLA): the vulnerable build skips the admin check.
                if store.fixed and user != ADMIN:
                    return self._send(403, {"error": "admin only"})
                del store.invoices[p[2]]
                return self._send(200, {"deleted": p[2]})

            # ---- orders ---------------------------------------------------
            if p == ["orders"] and method == "POST":
                order = Order(user)
                store.orders[order.id] = order
                return self._send(201, _order_view(order))

            if len(p) == 2 and p[0] == "orders" and method == "GET":  # C2
                order = store.orders[p[1]]
                if order.owner != user:
                    return self._send(403, {"error": "not your order"})
                return self._send(200, _order_view(order))

            if len(p) == 3 and p[0] == "orders" and method == "POST":
                order = store.orders[p[1]]
                if order.owner != user:
                    return self._send(403, {"error": "not your order"})
                if p[2] == "pay":  # C3
                    if order.status != "pending":
                        return self._send(409, {"error": "already paid"})
                    order.status = "paid"
                    return self._send(200, _order_view(order))
                if p[2] == "ship":
                    # B3 (state order): the vulnerable build ships a pending order.
                    if store.fixed and order.status != "paid":
                        return self._send(409, {"error": "order is not paid"})
                    order.status = "shipped"
                    return self._send(200, _order_view(order))

            # ---- vouchers -------------------------------------------------
            if p == ["vouchers"] and method == "POST":
                voucher = Voucher(user)
                store.vouchers[voucher.id] = voucher
                return self._send(201, _voucher_view(voucher))

            if len(p) == 3 and p[0] == "vouchers" and p[2] == "redeem" and method == "POST":
                voucher = store.vouchers[p[1]]
                if store.fixed:
                    with store.lock:  # B4 repaired: check and write are atomic
                        if voucher.redeemed:
                            return self._send(409, {"error": "already redeemed"})
                        voucher.redeemed = True
                        voucher.redemption_count += 1
                    return self._send(200, _voucher_view(voucher))
                # B4 (race): the check and the write are separate steps.
                if voucher.redeemed:
                    return self._send(409, {"error": "already redeemed"})
                time.sleep(0.05)  # widens the window; the bug exists without it
                voucher.redeemed = True
                voucher.redemption_count += 1
                return self._send(200, _voucher_view(voucher))

            self._send(404, {"error": "no such route"})

        def do_GET(self) -> None:
            self._route("GET")

        def do_POST(self) -> None:
            self._route("POST")

        def do_PUT(self) -> None:
            self._route("PUT")

        def do_DELETE(self) -> None:
            self._route("DELETE")

        def do_OPTIONS(self) -> None:  # connection warm-up used by replay
            self._send(200, {})

    return Handler


def serve(fixed: bool, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(Store(fixed)))
    server.daemon_threads = True
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixed", action="store_true", help="serve the repaired build")
    parser.add_argument("--port", type=int, default=8091)
    args = parser.parse_args()
    print(f"seeded-authz ({'fixed' if args.fixed else 'vulnerable'}) on :{args.port}")
    serve(args.fixed, args.port).serve_forever()
