#!/usr/bin/env bash
# Read-only HSTS smoke for the Saleor API (danprivera/rover-technologies-corp#332).
#
#   SMOKE_TARGET=stage|production SMOKE_BASE_URL=https://api.example bash scripts/smoke-api-hsts.sh
#
# Unauthenticated GET/OPTIONS plus one read-only POST query: no mutations, no credentials, never follows
# redirects. Each response's final origin header block is checked on its own
# (scripts/hsts_check.py). Optional: SMOKE_CORS_ORIGIN (an allowed GraphQL origin,
# default https://admin.rovershop.io), SMOKE_INSECURE_TLS=1 for a local self-signed
# test origin (refused for production), SMOKE_HTTP_URL to override the plaintext
# redirect probe (set to "skip" when the test origin has no plain-HTTP listener).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
fail() { echo "FAIL: $*" >&2; exit 1; }

case "${SMOKE_TARGET:-}" in stage|production) ;; *) fail "SMOKE_TARGET must be stage or production";; esac
base="${SMOKE_BASE_URL:-}"
[ -n "$base" ] || fail "SMOKE_BASE_URL is required"
[[ "$base" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?/?$ ]] \
  || fail "SMOKE_BASE_URL must be https://host[:port] with no credentials, path, query or fragment"
base="${base%/}"
hostport="${base#https://}"
host="${hostport%%:*}"
curl_opts=(-sS --max-time 20 --proto '=https,http')
if [ "${SMOKE_INSECURE_TLS:-0}" = 1 ]; then
  [ "$SMOKE_TARGET" != production ] || fail "SMOKE_INSECURE_TLS is not allowed for production"
  curl_opts+=(-k)
fi
origin="${SMOKE_CORS_ORIGIN:-https://admin.rovershop.io}"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
n=0

probe() { # name expect expected-status-regex curl-args...
  local name="$1" expect="$2" want="$3"; shift 3
  n=$((n + 1))
  local dump="$tmp/$n.h" body="$tmp/$n.b" status
  curl "${curl_opts[@]}" -D "$dump" -o "$body" "$@" || fail "$name: request failed"
  status="$(python3 "$here/hsts_check.py" "$dump" "$expect")" || fail "$name: header check failed"
  [[ "$status" =~ ^($want)$ ]] || fail "$name: unexpected status $status (want $want)"
  echo "ok  $name -> $status ($expect)"
}

probe "root"      hsts '200|301|302|404' "$base/"
probe "health"    hsts '200'             "$base/health/"
# Health must stay an empty 200 body.
[ ! -s "$tmp/$n.b" ] || fail "health: non-empty body"

gql_url="$base/graphql/?query=%7Bshop%7Bname%7D%7D"
# Saleor 3.23 answers GET /graphql/ with the GraphiQL page, never with query
# results; it gets the header check only. Query success is checked with one
# read-only POST query (no mutation, no auth).
probe "graphql-get" hsts '200' -H 'Accept: application/json' "$gql_url"
probe "graphql"   hsts '200' -X POST -H 'Accept: application/json' -H 'Content-Type: application/json' \
  --data '{"query":"{ shop { name } }"}' "$base/graphql/"
gbody="$(cat "$tmp/$n.b")"
python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert isinstance(d,dict) and d.get("data") and "shop" in d["data"], d' "$gbody" \
  || fail "graphql: response is not a JSON {data:{shop}} document (HTML GraphiQL is not success)"
echo "ok  graphql body is JSON data"

probe "nonexistent" hsts '404' "$base/rover-hsts-smoke-$(date +%s)-does-not-exist"
probe "preflight" hsts '200' -X OPTIONS -H "Origin: $origin" \
  -H 'Access-Control-Request-Method: POST' "$base/graphql/"
acao="$(tr -d '\r' <"$tmp/$n.h" | awk -F': ' 'tolower($1)=="access-control-allow-origin"{print $2}' | tail -n1)"
[ "$acao" = "$origin" ] || fail "preflight: access-control-allow-origin '$acao' != '$origin'"
echo "ok  preflight allows $origin"

http_url="${SMOKE_HTTP_URL:-http://$hostport/}"
if [ "$http_url" != skip ]; then
  probe "plain-http" no-hsts '301|302|307|308' "$http_url"
  loc="$(tr -d '\r' <"$tmp/$n.h" | awk -F': ' 'tolower($1)=="location"{print $2}' | tail -n1)"
  case "$loc" in
    "https://$host"/*|"https://$host"|"https://$hostport"/*) echo "ok  plain-http redirects to $loc" ;;
    *) fail "plain-http: redirect to unexpected location '$loc'";;
  esac
fi
echo "PASS: HSTS smoke ($SMOKE_TARGET, $base)"
