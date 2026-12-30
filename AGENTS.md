# elpan-llm-proxy

The central LLM proxy for Elpan servers' AI agents: a compose stack (Caddy,
LiteLLM, Postgres) that serves the four purpose aliases (`elpan/assistant`,
`elpan/summarizer`, `elpan/classifier`, `elpan/condenser`) to every server,
one virtual key each. A reference implementation users fork and extend;
README.md is its documentation and must stay true.

What it serves is fixed by the agent, elpan-ai-agent: the aliases it asks
for, `/v1/model/info` (the real model, every `*cost*` price, the context
window; `daemon/models.py`), the `x-litellm-response-cost` header, the
`x-litellm-end-user-id` header it sends. When the agent and this repository
disagree, find out which side is wrong.

## Layout

| Path | What |
|---|---|
| `compose.yaml` | the stack; images pinned |
| `llmctl` | the operator's CLI (init, up, restart, key, customer, check) |
| `tools/llmtool.py` | llmctl's admin-API half; piped into the litellm container (standard library only) |
| `caddy/Caddyfile` | TLS and the public path allowlist |
| `config.example.yaml` | the reference model configuration; `llmctl init` copies it to `config.yaml` |
| `tests/smoke.sh` | end to end through the public endpoint |
| `.env`, `config.yaml`, `generated/`, `local/`, `compose.override.yaml` | the operator's, not committed |

## In the elpan-dev lab

The lab runs this clone in the `llm` instance (`/opt/elpan-llm-proxy`,
podman + docker-compose), at `https://llm.lab.test`, with svc's mock LLM
behind every alias (the lab's `config.yaml`, `.env` and `local/` are written
by elpan-dev's `provision/llm.sh`). The admin UI is
`http://llm.lab.test:4000/ui` (admin / elpan). From the elpan-dev root:

```
./elpan-dev instance exec llm --root -- bash -c 'cd /opt/elpan-llm-proxy && LLMCTL_COMPOSE="podman compose" ./llmctl check --live'
./elpan-dev instance exec llm --root -- bash -c 'cd /opt/elpan-llm-proxy && LLMCTL_COMPOSE="podman compose" tests/smoke.sh'
```

The test VM's agent still talks to svc's own proxy, not to this one.

## Rules

- Every change keeps `tests/smoke.sh` passing in the lab, and `./llmctl
  check` passing against `config.example.yaml`'s shape.
- Never commit `.env` or a key.
- Nothing that logs prompts or replies: they carry customers' data.
- A price in `config.example.yaml` is per token, and every alias has input,
  output and cache prices.
