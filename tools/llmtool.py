# This file is part of Elpan software.
#
# (c) PT Elpan Solusi Digital <https://elpan.io>
#
# For the full copyright and license information, please view the LICENSE file
# that was distributed with this source code.

"""llmctl's half inside the proxy's container: the admin API, as the master key.

./llmctl pipes this file to `python -` in the litellm container, so it uses
the standard library only, and reads the master key from the container's
environment: the key never appears in a command line on the host.

    key create <server> [--budget USD] [--duration 30d]
    key list
    key sync
    key revoke <server>
    customer <user>
    check [--live]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:4000"
PREFIX = "elpan/"
PURPOSES = ("assistant", "summarizer", "classifier", "condenser")
# AI Site Builder's two aliases: optional as a pair. Without both, a server's
# AI Site Builder stays off (it never falls back to elpan/assistant); with one of
# them, it is a mistake.
BUILDER_PURPOSES = ("builder", "builder-edit")
# What a server's key may call: the LLM API, and the model catalogue the agent
# reads the real model, the prices and the context window from. Not the
# `model_info_routes` group: a key minted while a proxy predated it keeps the
# name and still gets 403.
SERVER_ROUTES = ["llm_api_routes", "/v1/model/info"]


class ApiError(Exception):
    pass


def api(method: str, path: str, body: dict | None = None, key: str | None = None):
    """(status, headers, decoded JSON body) of one call to the proxy."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + (key or os.environ["LITELLM_MASTER_KEY"]))
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
            return resp.status, resp.headers, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        raise ApiError(f"{method} {path}: {e.code} {detail}") from None
    except urllib.error.URLError as e:
        raise ApiError(f"{method} {path}: {e.reason}") from None


def wait_ready(seconds: int = 120) -> None:
    """Right after ./llmctl up the proxy is still migrating its database."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            api("GET", "/health/liveliness")
            return
        except ApiError:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def aliases() -> list[str]:
    _, _, body = api("GET", "/v1/models")
    return sorted({m["id"] for m in body["data"] if m["id"].startswith(PREFIX)})


def model_info() -> list[dict]:
    _, _, body = api("GET", "/v1/model/info")
    return [row for row in body["data"] if str(row.get("model_name", "")).startswith(PREFIX)]


def server_keys() -> list[dict]:
    """Every key minted for an Elpan server (metadata.elpan_server set)."""
    keys, page = [], 1
    while True:
        q = urllib.parse.urlencode({"return_full_object": "true", "page": page, "size": 100})
        _, _, body = api("GET", f"/key/list?{q}")
        batch = body.get("keys") or []
        keys += [k for k in batch if isinstance(k, dict)]
        if page >= int(body.get("total_pages") or 1) or not batch:
            break
        page += 1
    return [k for k in keys if (k.get("metadata") or {}).get("elpan_server")]


def stale(k: dict, current: list[str]) -> list[str]:
    """What a key lacks to serve today's agent; empty when it is current."""
    why = []
    missing = sorted(set(current) - set(k.get("models") or []))
    if missing and k.get("models"):
        why.append("no " + ", ".join(missing))
    routes = k.get("allowed_routes") or []
    if routes and "/v1/model/info" not in routes:
        why.append("cannot read /v1/model/info")
    return why


def money(v) -> str:
    if v is None:
        return "-"
    v = float(v)
    # cents, unless that rounds a real spend to $0.00
    return f"${v:.2f}" if v == 0 or v >= 0.01 else f"${v:.6f}"


# ---------------------------------------------------------------- key

def key_create(a) -> int:
    if any(k.get("key_alias") == a.server for k in server_keys()):
        print(f"llmctl: {a.server} has a key already (./llmctl key revoke {a.server} first)", file=sys.stderr)
        return 1
    current = aliases()
    body = {
        "key_alias": a.server,
        "models": current,
        "allowed_routes": SERVER_ROUTES,
        "metadata": {"elpan_server": a.server},
    }
    if a.budget is not None:
        body["max_budget"] = a.budget
        body["budget_duration"] = a.duration
    _, _, out = api("POST", "/key/generate", body)
    domain = os.environ.get("DOMAIN") or "<DOMAIN>"
    print(f"# {a.server}: on the server, as root, give its panel this proxy and key:")
    print(f"#   elpanctl server ai edit --mode proxy --proxy-url https://{domain} --proxy-key")
    print("# and paste the key when asked (or pipe it in), or set them in the panel's")
    print("# AI Models page. A panel without that page reads the two lines below")
    print("# from /etc/elpan/ai-agent/env (then systemctl restart elpan-ai-agent).")
    print("# The key is shown once; ./llmctl key revoke and create again if it is lost.")
    print(f"LLM_BASE_URL=https://{domain}")
    print(f"LLM_API_KEY={out['key']}")
    return 0


def key_list(_a) -> int:
    current = aliases()
    keys = server_keys()
    if not keys:
        print("no server keys (./llmctl key create <server>)")
        return 0
    rows = [("SERVER", "SPEND", "BUDGET", "STATE")]
    for k in sorted(keys, key=lambda k: k.get("key_alias") or ""):
        budget = money(k.get("max_budget"))
        if k.get("max_budget") is not None and k.get("budget_duration"):
            budget += "/" + k["budget_duration"]
        why = stale(k, current)
        state = "blocked" if k.get("blocked") else ("stale: " + "; ".join(why) if why else "ok")
        rows.append((k.get("key_alias") or "?", money(k.get("spend")), budget, state))
    width = [max(len(r[i]) for r in rows) for i in range(3)]
    for r in rows:
        print("  ".join(c.ljust(width[i]) for i, c in enumerate(r[:3])) + "  " + r[3])
    if any(stale(k, current) for k in keys):
        print("\nrun ./llmctl key sync to bring the stale keys up to date")
    return 0


def key_sync(_a) -> int:
    current = aliases()
    changed = 0
    for k in server_keys():
        if not stale(k, current):
            continue
        api("POST", "/key/update", {"key": k["token"], "models": current, "allowed_routes": SERVER_ROUTES})
        print(f"{k.get('key_alias')}: {', '.join(current)}; routes {', '.join(SERVER_ROUTES)}")
        changed += 1
    print(f"{changed} key(s) updated" if changed else "every server key is current")
    return 0


def key_revoke(a) -> int:
    match = [k for k in server_keys() if k.get("key_alias") == a.server]
    if not match:
        print(f"llmctl: no key for {a.server}", file=sys.stderr)
        return 1
    api("POST", "/key/delete", {"keys": [k["token"] for k in match]})
    print(f"{a.server}: revoked; its agent's calls are refused from now on")
    return 0


# ---------------------------------------------------------------- customer

def customer(a) -> int:
    q = urllib.parse.urlencode({"end_user_id": a.user})
    try:
        _, _, body = api("GET", f"/customer/info?{q}")
    except ApiError as e:
        if " 404 " in str(e):
            print(f"{a.user}: no spend recorded")
            return 0
        raise
    budget = (body.get("litellm_budget_table") or {}).get("max_budget")
    print(f"{a.user}: spent {money(body.get('spend'))}, budget {money(budget)}"
          + (", blocked" if body.get("blocked") else ""))
    return 0


# ---------------------------------------------------------------- check

def check(a) -> int:
    errors = warnings = 0

    def bad(msg: str) -> None:
        nonlocal errors
        errors += 1
        print("ERROR  " + msg)

    def warn(msg: str) -> None:
        nonlocal warnings
        warnings += 1
        print("warn   " + msg)

    rows = model_info()
    by_alias: dict[str, list[dict]] = {}
    for row in rows:
        by_alias.setdefault(row["model_name"], []).append(row)

    for p in PURPOSES:
        if PREFIX + p not in by_alias:
            bad(f"{PREFIX}{p} is missing from config.yaml: the agent asks for all four purposes")
    builder = [PREFIX + p for p in BUILDER_PURPOSES if PREFIX + p in by_alias]
    if len(builder) == len(BUILDER_PURPOSES):
        print("ok     AI Site Builder's aliases are both there: " + ", ".join(builder))
    elif builder:
        bad(f"only {builder[0]} is in config.yaml: AI Site Builder needs both "
            + " and ".join(PREFIX + p for p in BUILDER_PURPOSES) + ", and stays off with one")
    else:
        print("note   no AI Site Builder aliases (" + ", ".join(PREFIX + p for p in BUILDER_PURPOSES)
              + "): AI Site Builder is off on the servers this proxy serves")
    for alias, deployments in sorted(by_alias.items()):
        if len(deployments) > 1:
            warn(f"{alias} has {len(deployments)} deployments, balanced between: intended?")
        for row in deployments:
            info = row.get("model_info") or {}
            model = (row.get("litellm_params") or {}).get("model", "?")
            missing = [f for f in ("input_cost_per_token", "output_cost_per_token") if not info.get(f)]
            if missing:
                bad(f"{alias} ({model}) has no {' or '.join(missing)}: billed as $0.00, and not streamed")
            if not info.get("canonical_model"):
                warn(f"{alias} ({model}) has no model_info.canonical_model: an agent whose key cannot "
                     "see litellm_params runs it without per-model behaviour (prompt caching)")
            if not info.get("max_input_tokens"):
                warn(f"{alias} ({model}) has no max_input_tokens: the agent cannot size its context")

    current = sorted(by_alias)
    for k in server_keys():
        why = stale(k, current)
        if why:
            warn(f"key {k.get('key_alias')}: {'; '.join(why)} (./llmctl key sync)")

    if a.live:
        for alias in current:
            try:
                _, headers, _ = api("POST", "/chat/completions", {
                    "model": alias,
                    "messages": [{"role": "user", "content": "Say OK."}],
                    "max_tokens": 8,
                })
            except ApiError as e:
                bad(f"{alias}: {e}")
                continue
            cost = headers.get("x-litellm-response-cost")
            try:
                priced = cost is not None and float(cost) > 0
            except ValueError:
                priced = False
            if priced:
                print(f"ok     {alias}: answered, cost ${float(cost):.6f}")
            else:
                bad(f"{alias}: answered without a cost (x-litellm-response-cost: {cost}): "
                    "customers would be billed $0.00")

    print(f"{len(current)} alias(es), {errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="llmctl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    key = sub.add_parser("key").add_subparsers(dest="action", required=True)
    c = key.add_parser("create")
    c.add_argument("server")
    c.add_argument("--budget", type=float, help="USD per --duration (a backstop, not the meter)")
    c.add_argument("--duration", default="30d")
    c.set_defaults(fn=key_create)
    key.add_parser("list").set_defaults(fn=key_list)
    key.add_parser("sync").set_defaults(fn=key_sync)
    r = key.add_parser("revoke")
    r.add_argument("server")
    r.set_defaults(fn=key_revoke)
    cu = sub.add_parser("customer")
    cu.add_argument("user")
    cu.set_defaults(fn=customer)
    ch = sub.add_parser("check")
    ch.add_argument("--live", action="store_true")
    ch.set_defaults(fn=check)
    a = ap.parse_args(argv)
    try:
        wait_ready()
        return a.fn(a)
    except ApiError as e:
        print(f"llmctl: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
