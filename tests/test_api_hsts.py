"""Hermetic tests for rover_api.hsts (stdlib only: no Django/Saleor needed).

Run: python -m unittest discover -s tests -p "test_*hsts*.py" -v
"""

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from rover_api.hsts import HSTS_VALUE, TRUST_ACA, hsts_middleware  # noqa: E402

CANON = HSTS_VALUE


def run(app, scope, request_body=b""):
    sent = []

    async def receive():
        return {"type": "http.request", "body": request_body, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def http_scope(path="/", scheme="https", method="GET", headers=None):
    return {"type": "http", "scheme": scheme, "method": method, "path": path,
            "headers": list(headers or [])}


def hsts_values(messages):
    start = [m for m in messages if m["type"] == "http.response.start"]
    assert len(start) == 1, start
    return [v for k, v in start[0]["headers"] if k.lower() == b"strict-transport-security"]


def simple_app(status=200, headers=(), bodies=(b"ok",)):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": status,
                    "headers": list(headers), "trailers": False})
        for i, body in enumerate(bodies):
            await send({"type": "http.response.body", "body": body,
                        "more_body": i < len(bodies) - 1})
    return app


def health_app():
    """Shape of saleor.asgi.health_check: early response, empty body."""
    return simple_app(200, [(b"content-type", b"text/plain")], [b""])


def cors_preflight_app():
    """Shape of saleor.asgi.cors_handler OPTIONS: early response, sorted headers."""
    return simple_app(200, sorted([(b"access-control-allow-origin", b"https://rovershop.io"),
                                   (b"access-control-max-age", b"600"), (b"vary", b"Origin")]), [b""])


class HttpsResponses(unittest.TestCase):
    def test_categories_get_exactly_one_canonical_header(self):
        cases = {
            "root": ("/", simple_app(200, [(b"content-type", b"text/html")])),
            "health": ("/health/", health_app()),
            "graphql": ("/graphql/", simple_app(200, [(b"content-type", b"application/json")], [b'{"data":{}}'])),
            "missing": ("/nope", simple_app(404, [(b"content-type", b"text/html")], [b"not found"])),
            "redirect": ("/graphql", simple_app(301, [(b"location", b"/graphql/")], [b""])),
            "error": ("/graphql/", simple_app(500, [], [b"err"])),
            "bad-request": ("/graphql/", simple_app(400, [], [b"bad"])),
        }
        for name, (path, app) in cases.items():
            with self.subTest(name):
                self.assertEqual(hsts_values(run(hsts_middleware(app, None), http_scope(path))), [CANON])

    def test_cors_preflight(self):
        msgs = run(hsts_middleware(cors_preflight_app(), None), http_scope("/graphql/", method="OPTIONS"))
        self.assertEqual(hsts_values(msgs), [CANON])
        hdrs = dict(msgs[0]["headers"])
        self.assertEqual(hdrs[b"access-control-allow-origin"], b"https://rovershop.io")
        self.assertEqual(msgs[0]["status"], 200)

    def test_no_preload(self):
        self.assertNotIn(b"preload", CANON.lower())
        self.assertEqual(CANON, b"max-age=31536000; includeSubDomains")

    def test_duplicates_any_case_are_replaced(self):
        app = simple_app(200, [(b"Strict-Transport-Security", b"max-age=60"),
                               (b"strict-transport-security", b"max-age=31536000; includeSubDomains; preload"),
                               (b"STRICT-TRANSPORT-SECURITY", b"max-age=1"),
                               (b"x-other", b"1")])
        msgs = run(hsts_middleware(app, None), http_scope())
        self.assertEqual(hsts_values(msgs), [CANON])
        self.assertIn((b"x-other", b"1"), msgs[0]["headers"])

    def test_other_fields_and_streamed_bodies_preserved(self):
        bodies = [b"chunk-1", b"chunk-2", b"", b"chunk-4"]
        app = simple_app(206, [(b"content-type", b"application/octet-stream"), (b"set-cookie", b"a=1"),
                               (b"set-cookie", b"b=2")], bodies)
        msgs = run(hsts_middleware(app, None), http_scope())
        self.assertEqual(msgs[0]["status"], 206)
        self.assertIs(msgs[0]["trailers"], False)
        self.assertEqual([v for k, v in msgs[0]["headers"] if k == b"set-cookie"], [b"a=1", b"b=2"])
        self.assertEqual([m["body"] for m in msgs[1:]], bodies)
        self.assertEqual([m["more_body"] for m in msgs[1:]], [True, True, True, False])

    def test_original_message_not_mutated(self):
        original = {"type": "http.response.start", "status": 200, "headers": [(b"a", b"b")]}

        async def app(scope, receive, send):
            await send(original)
        run(hsts_middleware(app, None), http_scope())
        self.assertEqual(original["headers"], [(b"a", b"b")])


class PlaintextAndTrust(unittest.TestCase):
    def test_plain_http_gets_none(self):
        msgs = run(hsts_middleware(simple_app(), None), http_scope(scheme="http"))
        self.assertEqual(hsts_values(msgs), [])

    def test_plain_http_strips_nothing_else(self):
        app = simple_app(301, [(b"location", b"https://api.example/")], [b""])
        msgs = run(hsts_middleware(app, None), http_scope(scheme="http"))
        self.assertEqual(msgs[0]["headers"], [(b"location", b"https://api.example/")])

    def test_spoofed_forwarded_proto_ignored_without_trust(self):
        for headers in ([(b"x-forwarded-proto", b"https")], [(b"forwarded", b"proto=https")],
                        [(b"x-forwarded-ssl", b"on")]):
            with self.subTest(headers):
                msgs = run(hsts_middleware(simple_app(), None), http_scope(scheme="http", headers=headers))
                self.assertEqual(hsts_values(msgs), [])

    def test_aca_trust_uses_rightmost_value(self):
        app = hsts_middleware(simple_app(), TRUST_ACA)
        good = [[(b"x-forwarded-proto", b"https")], [(b"X-Forwarded-Proto", b"HTTPS")],
                [(b"x-forwarded-proto", b"http, https")],
                [(b"x-forwarded-proto", b"http"), (b"x-forwarded-proto", b"https")]]
        bad = [[], [(b"x-forwarded-proto", b"http")], [(b"x-forwarded-proto", b"https, http")],
               [(b"x-forwarded-proto", b"https"), (b"x-forwarded-proto", b"http")],
               [(b"x-forwarded-proto", b"https-ish")], [(b"forwarded", b"proto=https")]]
        for headers in good:
            with self.subTest(good=headers):
                self.assertEqual(hsts_values(run(app, http_scope(scheme="http", headers=headers))), [CANON])
        for headers in bad:
            with self.subTest(bad=headers):
                self.assertEqual(hsts_values(run(app, http_scope(scheme="http", headers=headers))), [])

    def test_env_configuration(self):
        old = os.environ.get("ROVER_HSTS_PROXY_TRUST")
        try:
            os.environ["ROVER_HSTS_PROXY_TRUST"] = "aca-ingress"
            app = hsts_middleware(simple_app())
            self.assertEqual(hsts_values(run(app, http_scope(scheme="http", headers=[(b"x-forwarded-proto", b"https")]))), [CANON])
            os.environ["ROVER_HSTS_PROXY_TRUST"] = "anything"
            with self.assertRaises(ValueError):
                hsts_middleware(simple_app())
            del os.environ["ROVER_HSTS_PROXY_TRUST"]
            app = hsts_middleware(simple_app())
            self.assertEqual(hsts_values(run(app, http_scope(scheme="http", headers=[(b"x-forwarded-proto", b"https")]))), [])
        finally:
            os.environ.pop("ROVER_HSTS_PROXY_TRUST", None)
            if old is not None:
                os.environ["ROVER_HSTS_PROXY_TRUST"] = old


class NonHttpScopes(unittest.TestCase):
    def test_lifespan_and_websocket_pass_through_untouched(self):
        for scope_type in ("lifespan", "websocket"):
            with self.subTest(scope_type):
                seen = {}

                async def app(scope, receive, send):
                    seen["scope"] = scope
                    seen["send"] = send
                    await send({"type": "lifespan.startup.complete"})

                sent = []

                async def send(m):
                    sent.append(m)

                async def receive():
                    return {"type": "lifespan.startup"}
                scope = {"type": scope_type, "scheme": "https"}
                asyncio.run(hsts_middleware(app, TRUST_ACA)(scope, receive, send))
                self.assertIs(seen["scope"], scope)
                self.assertIs(seen["send"], send)
                self.assertEqual(sent, [{"type": "lifespan.startup.complete"}])


if __name__ == "__main__":
    unittest.main()
