#!/bin/sh

# This file is part of Elpan software.
#
# (c) PT Elpan Solusi Digital <https://elpan.io>
#
# For the full copyright and license information, please view the LICENSE file
# that was distributed with this source code.

# tests/smoke.sh [ca-bundle]: end to end, on the proxy's box, through the
# public endpoint the way an Elpan server's agent uses it. Mints a throwaway
# key, then checks that:
#
#   1. the key reads the model catalogue, with all four purposes in it;
#   2. every alias answers a tiny request, with a cost header above zero;
#   3. a streamed reply streams;
#   4. key management is not reachable from outside (404), a wrong key is
#      refused (401), and the throwaway key is refused once revoked.
#
# Spends a few tiny requests' worth on your providers. Needs curl.
set -eu

cd "$(dirname "$0")/.."
ca=${1:-/etc/ssl/certs/ca-certificates.crt}
[ -f "$ca" ] || ca=/etc/pki/tls/certs/ca-bundle.crt
domain=$(sed -n 's/^DOMAIN=//p' .env | tail -n1)
url=https://$domain
server=smoke-test-$$
tmp=$(mktemp -d)
fails=0

ok() { echo "ok    $*"; }
no() { echo "FAIL  $*"; fails=$((fails + 1)); }

# <out file> <method> <path> [key] [json body]: prints the HTTP status
call() {
    out=$1 method=$2 path=$3 key=${4:-} body=${5:-}
    set -- -sS --cacert "$ca" -o "$out" -D "$out.h" -w '%{http_code}' -X "$method"
    [ -n "$key" ] && set -- "$@" -H "Authorization: Bearer $key"
    [ -n "$body" ] && set -- "$@" -H 'Content-Type: application/json' -d "$body"
    curl "$@" "$url$path" || echo 000
}

./llmctl key create "$server" --budget 1 > "$tmp/key"
key=$(sed -n 's/^LLM_API_KEY=//p' "$tmp/key")
cleanup() {
    ./llmctl key revoke "$server" >/dev/null 2>&1 || true
    rm -rf "$tmp"
}
trap cleanup EXIT
[ -n "$key" ] || { echo "FAIL  no key from ./llmctl key create"; exit 1; }

# 1. the catalogue
code=$(call "$tmp/info" GET /v1/model/info "$key")
if [ "$code" = 200 ]; then
    for p in assistant summarizer classifier condenser; do
        if grep -q "\"elpan/$p\"" "$tmp/info"; then ok "catalogue lists elpan/$p"; else no "catalogue lacks elpan/$p"; fi
    done
else
    no "GET /v1/model/info with a server key: $code"
fi

# 2. every alias answers, priced
for p in assistant summarizer classifier condenser; do
    code=$(call "$tmp/chat" POST /chat/completions "$key" \
        "{\"model\":\"elpan/$p\",\"messages\":[{\"role\":\"user\",\"content\":\"Say OK.\"}],\"max_tokens\":8}")
    cost=$(tr -d '\r' < "$tmp/chat.h" | sed -n 's/^x-litellm-response-cost: *//Ip' | head -n1)
    if [ "$code" != 200 ]; then
        no "elpan/$p: $code $(head -c 300 "$tmp/chat")"
    elif awk -v c="${cost:-0}" 'BEGIN { exit !(c + 0 > 0) }'; then
        ok "elpan/$p answers, cost $cost"
    else
        no "elpan/$p answers without a cost (x-litellm-response-cost: ${cost:-none})"
    fi
done

# 3. streaming
code=$(call "$tmp/stream" POST /v1/chat/completions "$key" \
    '{"model":"elpan/assistant","messages":[{"role":"user","content":"Say OK."}],"max_tokens":8,"stream":true}')
if [ "$code" = 200 ] && grep -q '^data: \[DONE\]' "$tmp/stream"; then
    ok "elpan/assistant streams ($(grep -c '^data:' "$tmp/stream") events)"
else
    no "streamed elpan/assistant: $code $(head -c 300 "$tmp/stream")"
fi

# 4. what must be refused
code=$(call "$tmp/admin" GET /key/list "$key")
if [ "$code" = 404 ]; then ok "key management is not public (404)"; else no "GET /key/list from outside: $code, want 404"; fi
code=$(call "$tmp/ui" GET /ui/)
if [ "$code" = 404 ]; then ok "the admin UI is not public (404)"; else no "GET /ui/ from outside: $code, want 404"; fi
code=$(call "$tmp/bad" POST /chat/completions sk-wrong-key \
    '{"model":"elpan/assistant","messages":[{"role":"user","content":"hi"}],"max_tokens":8}')
if [ "$code" = 401 ]; then ok "a wrong key is refused (401)"; else no "a wrong key: $code, want 401"; fi
./llmctl key revoke "$server" >/dev/null
code=$(call "$tmp/revoked" GET /v1/model/info "$key")
if [ "$code" = 401 ]; then ok "a revoked key is refused (401)"; else no "a revoked key: $code, want 401"; fi

if [ "$fails" -gt 0 ]; then
    echo "$fails check(s) failed"
    exit 1
fi
echo "all checks passed"
