# elpan-llm-proxy

One [LiteLLM](https://github.com/BerriAI/litellm) proxy that serves the AI
agent of every [Elpan](https://github.com/elpan-panel) server you run.
One `compose.yaml`, one small VPS.

An Elpan server's agent never names a real model. It asks for one by
**purpose**, with a key of its own:

| Alias | What the agent uses it for |
|---|---|
| `elpan/assistant` | the assistant's conversation loop: tool calls, terminal work, panel operations. Nearly all spend |
| `elpan/summarizer` | the conversation's title in the sidebar |
| `elpan/classifier` | the topic gate in front of every customer message |
| `elpan/condenser` | summaries that replace the old part of a long conversation |
| `elpan/builder` | AI Site Builder: a site's plan, its first version, a redesign |
| `elpan/builder-edit` | AI Site Builder: questions, small changes, fixes after a check |

The first four are required. The two builder aliases are optional as a
pair: without both, AI Site Builder is off on every server this proxy serves,
and it never falls back to `elpan/assistant`. Their cost becomes the account
holder's AI Site Builder credits (a credit is $0.01 of what this proxy
reports), so price them as carefully as the others. What a site costs on
the example's models: a five-page first version about $2, a change about
$0.10 (estimates); an open model behind `elpan/builder-edit` brings a
change to a few cents.

Which model answers each, with which provider key, at what price, is
decided here, in `config.yaml`. A server's whole LLM configuration is this
proxy's URL and that server's own key, set in its panel (*Connecting a
server*).

You need this proxy for a fleet: one place for provider keys, budgets per
server, and a model swap that reaches every server at once. A single
server does not: its panel's **Direct** mode calls a provider (Anthropic,
OpenAI, Google AI Studio, Alibaba Cloud Model Studio, OpenRouter, or any
OpenAI-compatible endpoint) from the server's own agent, with presets for
the models and prices. The panel can also read its settings as YAML in this
file's `model_list` form, so a fleet that prefers Direct mode can paste one
list into every server (`elpanctl server ai import -`).

```
  Elpan server ×N ── one virtual key each ──┐
                                             ▼
  caddy      TLS for one public name; only the paths the agent calls
    │        (chat completions, the model catalogue): key management and
    ▼        the admin UI are not reachable from outside
  litellm    purpose → model, provider keys, prices, retries; spend per
    │        server key and per customer
    ├──────► Anthropic, OpenAI-compatible endpoints, …
    ▼
  postgres   the virtual keys, their budgets, spend
```

It is a **reference implementation**, not part of the Elpan platform. The
agent speaks the OpenAI-compatible API LiteLLM serves and expects the four
aliases, the cost of each reply, and a model catalogue; anything that gives
it that works. This repository is one way to do it, the one we run, written
to be forked: everything you change lives in files the repository does not
track.

**What does not live here: the customers' budgets.** Each Elpan panel meters
its own accounts: the agent reports the cost of every call to its panel,
which debits the account and pauses the conversation when the budget runs
out. The proxy prices the call; the panel decides who may spend. Budgets
on keys here are a second line of defence, not the meter.

## Requirements

- A Linux host with 2 vCPU and 2 GB of RAM (LiteLLM takes most of it), and
  a few GB of disk for the images and the spend log. Put it close to your
  providers rather than to your servers: an agent turn is many model calls
  and few round trips to the server.
- Docker Engine with Compose v2, or Podman 5 with `docker-compose` (which
  `podman compose` uses). Run as root, or as a user who may run containers
  that bind ports 80 and 443.
- A DNS name for it, and ports 80 and 443 reachable from the internet (the
  certificate) and from your servers.
- An API key for each provider you route to.

## Quick start

```sh
git clone https://github.com/elpan-panel/elpan-llm-proxy /opt/elpan-llm-proxy
cd /opt/elpan-llm-proxy
./llmctl init          # writes .env (random master key and passwords) and config.yaml
$EDITOR .env           # DOMAIN, ACME_EMAIL, OPENROUTER_API_KEY
$EDITOR config.yaml    # the models behind each purpose, and their prices
./llmctl up
./llmctl check         # four aliases (and AI Site Builder's two, if any), every one priced
```

## Connecting a server

```sh
./llmctl key create server1.example.net
```

mints that server's key and prints how to give it to the server. On the
server, as root:

```sh
elpanctl server ai edit --mode proxy --proxy-url https://llm.example.net --proxy-key
```

asks for the key without echo (or reads it from stdin, so a fleet's
configuration management can pipe it in; never put it in argv). The panel's
**AI Models** page (in the admin menu, beside AI Site Builder) does the same in a form, shows whether the
proxy answers and serves every alias, and **Test** sends one tiny request
per alias. The key is shown once.

A panel older than that page reads the proxy from two lines in
`/etc/elpan/ai-agent/env` instead (`LLM_BASE_URL`, `LLM_API_KEY`, also
printed by `key create`; then `systemctl restart elpan-ai-agent`). A newer
panel still reads them for as long as nobody has saved its AI models page;
once a mode is saved there, the panel's settings decide.

One key per server, never the master key. A key is scoped to the `elpan/*`
aliases and to the paths the agent calls, and tagged with the server's
name, so spend is attributable and one server can be cut off without
touching the others:

| Command | Does |
|---|---|
| `./llmctl key create <server> [--budget 200] [--duration 30d]` | a key; with `--budget`, LiteLLM refuses the key's calls once it has spent that many dollars in the period |
| `./llmctl key list` | every server's key, its spend and budget, and whether it is current |
| `./llmctl key sync` | gives every server key today's aliases and routes (below) |
| `./llmctl key revoke <server>` | the server's calls are refused from then on |

**Base URL without `/v1`.** The agent appends `/v1/model/info` itself and
LiteLLM serves chat at both `/chat/completions` and `/v1/chat/completions`,
so the bare origin is the form that works for both (the agent strips a
trailing `/v1` too, but older ones do not).

**A key lists what it may call, so keep keys current.** A key's models are
an allowlist: when a purpose is added (`elpan/condenser` came after the
first three), a key minted before it cannot call it. And a key that may not
read `/v1/model/info` still chats, but the agent then knows nothing about
the model behind any alias: no prompt caching, no per-model message format,
no context size, no condensation, and nothing else shows it. `./llmctl key
list` marks such keys stale and `./llmctl key sync` fixes them. Keys you
minted by hand are left alone unless they carry `metadata.elpan_server`.

## Changing a model

Edit `config.yaml`, then:

```sh
./llmctl restart
./llmctl check --live     # one tiny request per alias; spends a fraction of a cent
```

Servers see the change on their next request; the agent rereads the
catalogue hourly. **Check the cost every time.** The one failure that
matters is a reply without a price: the customer is billed $0.00, the
panel's meter never moves, and nothing else breaks. A non-streamed reply's
cost is the `x-litellm-response-cost` header; a streamed one (the agent loop)
is priced by the agent from the prices the catalogue lists for the alias,
and an alias without them is not streamed at all. LiteLLM knows the prices
of the models in its bundled registry, which ends at the proxy's release:
a model released since has none. So `config.example.yaml` states every price
explicitly, cache reads and writes included, and `./llmctl check` refuses
an alias without input and output prices.

Also keep under each alias:

- `model_info.canonical_model`: the real model, which the agent needs for
  per-model behaviour (prompt caching above all: without it an Anthropic
  model runs uncached, at several times the cost). A server's key may not
  see `litellm_params`, so say it here.
- `max_input_tokens`, `max_output_tokens`: the agent sizes its context
  window from them.

Two entries with the same `model_name` are two deployments LiteLLM balances
between, not an override: replace an entry, do not add one.

## Spend per server and per customer

The key says which **server** spent; every request the agent sends also
names the **customer** it is for, in the `x-litellm-end-user-id` header
(the account's Unix user name), and `User-Agent: Elpan/… (ai-agent)`. From
this box:

```sh
./llmctl key list               # per server
./llmctl customer utest1        # one customer, across servers
```

or the admin UI (below). The customer travels in a header, not in the
OpenAI `user` field, on purpose: LiteLLM forwards the body's `user` to the
provider (Anthropic receives it as `metadata.user_id`), which would hand the
provider your customer list. The header stops here.

## The admin UI

LiteLLM's UI (keys, spend, logs of calls without their content) listens
on `ADMIN_BIND:4000`, plain HTTP, loopback by default:

```sh
ssh -L 4000:127.0.0.1:4000 llm.example.net
# http://127.0.0.1:4000/ui, user UI_USERNAME, password UI_PASSWORD from .env
```

To publish it instead, see *Extending*. Without `UI_USERNAME` and
`UI_PASSWORD` it takes the master key itself as the login.

## Security

- **The master key** (`LITELLM_MASTER_KEY` in `.env`) can call any model
  and mint keys. `./llmctl` uses it from inside the proxy's container; no
  server ever gets it. `.env` also holds every provider key: mode 0600, never
  in git.
- **The public endpoint** passes only what the agent calls (`caddy/Caddyfile`)
  and answers 404 to the rest, so key management and spend are not reachable
  from the internet even with a stolen key. If your servers' addresses are
  stable, allow only them (*Extending*).
- **Prompts and replies are never logged** (`turn_off_message_logging`).
  The agent's conversations carry customers' files, configuration and
  command output, from every server you run; this box is the wrong place to
  collect them. Do not add a logging callback without deciding that.
- **Provider keys** are rotated in `.env` and `./llmctl restart`: one edit
  re-keys every server.
- **LiteLLM's proxy server had a bad 2026**: about eighteen advisories
  since April, several exploited in the wild (a pre-auth SQL injection in
  key verification, command injection in the MCP test endpoint, a
  guardrail sandbox escape, an `allowed_routes` bypass), and three
  releases that stole credentials (1.82.7 and 1.82.8 on PyPI; 1.107.0 on
  PyPI and as images).
  This box holds every provider key of your fleet, so:
  - **pin a fixed version** (`compose.yaml` does) and never follow
    `main-latest` or `main-stable`;
  - **check the image's digest before upgrading**: pull the new tag, read
    its digest (`podman image inspect --format '{{.RepoDigests}}'`), compare
    it with the one the release notes or GitHub's package page publish, and
    write it into `compose.yaml` (`image: ghcr.io/berriai/litellm:<tag>@sha256:<digest>`)
    so a re-pushed tag cannot change what runs;
  - **keep Caddy's allowlist** (`caddy/Caddyfile`): the agent needs chat
    completions and the model catalogue, nothing else; MCP, guardrails,
    key management and the admin API stay unreachable from outside;
  - **keep the admin UI off the internet**: it listens on `ADMIN_BIND`
    (loopback by default); reach it through an ssh tunnel.

  A server that does not need a shared proxy does not need one at all: its
  panel's **Direct** mode calls the provider from the server's own agent,
  through the LiteLLM client library the agent already carries, which none
  of the advisories was in.

## Operating

| | |
|---|---|
| **Availability** | if the proxy is down, the AI assistant is down on every server, and nothing else is. A monitor can watch `https://DOMAIN/health/liveliness` |
| **Upgrading** | the LiteLLM image is pinned in `compose.yaml`. Move it deliberately: read the release notes between the two versions, then `./llmctl up` and `./llmctl check --live`. LiteLLM changes routing, pricing and headers between minor versions, and this one process stands between every server and its assistant |
| **Retries** | `num_retries` in `config.yaml`, any `router_settings.fallbacks`, and the agent's own retries multiply. Keep one layer modest |
| **Streaming and timeouts** | the agent loop streams, so nothing between it and the proxy sees a silent connection while a model works; Caddy flushes as LiteLLM writes. A long non-streamed call is bounded by `request_timeout` (600 s) |
| **Backups** | Postgres holds the keys and the spend; `config.yaml` and `.env` hold everything else. Losing the database means minting every server a new key |
| **Logs** | `./llmctl logs [litellm\|caddy\|postgres]` |

## Extending

Nothing in the repository needs editing. `./llmctl init` creates the files
that are yours; none is committed:

| Path | Read by | For |
|---|---|---|
| `.env` | everything | the settings in `.env.example` |
| `config.yaml` | LiteLLM | models, prices, routing (from `config.example.yaml`) |
| `local/caddy/global/*.caddy` | Caddy | global options (an ACME CA of your own) |
| `local/caddy/site/*.caddy` | Caddy | inside the public site, ahead of the allowlist |
| `local/caddy/sites/*.caddy` | Caddy | more sites |
| `compose.override.yaml` | Compose | anything else: another service, a limit, a mount |

Examples:

- **Only your servers may connect** (`local/caddy/site/allow.caddy`):

  ```caddy
  @strangers not remote_ip 203.0.113.10 203.0.113.11 2001:db8::/64
  handle @strangers {
  	respond "not here" 404
  }
  ```

- **Everything, the admin UI included, for one address**
  (`local/caddy/site/admin.caddy`):

  ```caddy
  @admin remote_ip 198.51.100.7
  handle @admin {
  	reverse_proxy litellm:4000
  }
  ```

- **Another provider**: uncomment the native provider or Alibaba Cloud
  ModelStudio lines in a model's anchor under `x-models` in `config.yaml`,
  and set its key in `.env` under the name `config.yaml` reads
  (`os.environ/NAME`).

A fork that wants its configuration in git can drop `config.yaml` (never
`.env`) from `.gitignore`.

## Tests

`tests/smoke.sh` runs on this box, through the public endpoint, as a
server's agent would: it mints a throwaway key, reads the catalogue, sends a
tiny request to every alias and checks its cost, streams one, checks that
key management and a wrong or revoked key are refused, and revokes the key.
It spends a few tiny requests' worth.

## License

Apache License 2.0: the [LICENSE](LICENSE) and [NOTICE](NOTICE) files. It covers
the code, not the Elpan name and logos, which are trademarks of PT Elpan
Solusi Digital.
