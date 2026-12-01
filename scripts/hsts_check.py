#!/usr/bin/env python3
"""Validate one curl header dump (curl -sS -D file, no -L) for scripts/smoke-api-hsts.sh.

usage: hsts_check.py <header-dump> <expect>
  expect: hsts            exactly one canonical HSTS header
          no-hsts         no HSTS header
Prints the final response status code on success; exits 1 with a reason otherwise.
Proxy CONNECT blocks and 1xx interim blocks are discarded; only the final
origin response block is checked.
"""
import re
import sys

CANON_MAX_AGE = 31536000


def final_block(text):
    """Last origin response in a dump: skips proxy CONNECT and 1xx blocks."""
    blocks, cur = [], None
    for line in text.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^HTTP/\S+ (\d{3})(.*)$", line)
        if m:
            cur = {"status": int(m.group(1)), "reason": m.group(2).strip().lower(), "headers": []}
            blocks.append(cur)
        elif cur is not None and ":" in line:
            k, v = line.split(":", 1)
            cur["headers"].append((k.strip().lower(), v.strip()))
    real = [b for b in blocks if b["status"] >= 200
            and not (b["status"] == 200 and b["reason"] == "connection established")]
    if not real:
        raise ValueError("no HTTP response found")
    return real[-1]


def check_hsts(values):
    if len(values) != 1:
        raise ValueError(f"expected exactly one HSTS header, got {len(values)}")
    directives = [d.strip().lower() for d in values[0].split(";") if d.strip()]
    ages = [d for d in directives if d.startswith("max-age")]
    if len(ages) != 1 or not re.fullmatch(r"max-age=\d+", ages[0]):
        raise ValueError(f"malformed HSTS value: {values[0]!r}")
    if int(ages[0].split("=")[1]) != CANON_MAX_AGE:
        raise ValueError(f"max-age is not {CANON_MAX_AGE}: {values[0]!r}")
    if "includesubdomains" not in directives:
        raise ValueError("includeSubDomains missing")
    if "preload" in directives:
        raise ValueError("preload must not be set")
    if set(directives) - {ages[0], "includesubdomains"}:
        raise ValueError(f"unexpected HSTS directives: {values[0]!r}")


def main(argv):
    if len(argv) != 3 or argv[2] not in ("hsts", "no-hsts"):
        print(__doc__, file=sys.stderr)
        return 2
    with open(argv[1], encoding="latin1") as fh:
        block = final_block(fh.read())
    values = [v for k, v in block["headers"] if k == "strict-transport-security"]
    if argv[2] == "hsts":
        check_hsts(values)
    elif values:
        raise ValueError("HSTS must not be sent over plaintext HTTP")
    print(block["status"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except (ValueError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
