"""Fixture tests for scripts/hsts_check.py and smoke input validation."""

import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CHECK = os.path.join(ROOT, "scripts", "hsts_check.py")
SMOKE = os.path.join(ROOT, "scripts", "smoke-api-hsts.sh")
FIX = os.path.join(ROOT, "tests", "fixtures", "hsts")


def check(name, expect):
    return subprocess.run([sys.executable, CHECK, os.path.join(FIX, name), expect],
                          capture_output=True, text=True)


class HeaderCheck(unittest.TestCase):
    def test_pass(self):
        for name, expect, status in [("good.txt", "hsts", "200"), ("good-via-proxy.txt", "hsts", "200"),
                                     ("plain-redirect.txt", "no-hsts", "301")]:
            with self.subTest(name):
                r = check(name, expect)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), status)

    def test_fail(self):
        for name, expect in [("missing.txt", "hsts"), ("duplicate.txt", "hsts"), ("short.txt", "hsts"),
                             ("malformed.txt", "hsts"), ("no-subdomains.txt", "hsts"), ("preload.txt", "hsts"),
                             ("proxy-only-hsts.txt", "hsts"), ("plain-with-hsts.txt", "no-hsts"),
                             ("empty.txt", "hsts")]:
            with self.subTest(name):
                r = check(name, expect)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("FAIL", r.stderr)

    def test_bad_usage(self):
        self.assertEqual(check("good.txt", "maybe").returncode, 2)


class SmokeInputs(unittest.TestCase):
    def run_smoke(self, env):
        full = {"PATH": os.environ["PATH"], **env}
        return subprocess.run(["bash", SMOKE], capture_output=True, text=True, env=full, timeout=30)

    def test_rejects_invalid_inputs(self):
        cases = [{}, {"SMOKE_TARGET": "dev", "SMOKE_BASE_URL": "https://a.example"},
                 {"SMOKE_TARGET": "stage"},
                 {"SMOKE_TARGET": "stage", "SMOKE_BASE_URL": "http://a.example"},
                 {"SMOKE_TARGET": "stage", "SMOKE_BASE_URL": "https://u:p@a.example"},
                 {"SMOKE_TARGET": "stage", "SMOKE_BASE_URL": "https://a.example/graphql/"},
                 {"SMOKE_TARGET": "stage", "SMOKE_BASE_URL": "https://a.example/?q=1"},
                 {"SMOKE_TARGET": "stage", "SMOKE_BASE_URL": "https://a.example#f"},
                 {"SMOKE_TARGET": "production", "SMOKE_BASE_URL": "https://a.example", "SMOKE_INSECURE_TLS": "1"}]
        for env in cases:
            with self.subTest(env):
                r = self.run_smoke(env)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("FAIL", r.stderr)


if __name__ == "__main__":
    unittest.main()
