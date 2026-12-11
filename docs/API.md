# Dashboard API

The dashboard at `http://127.0.0.1:7777` is also an API. Requests must come from `127.0.0.1` or `localhost`. Streaming endpoints answer with server-sent events: lines of `data: {json}` separated by blank lines.

## Status

`GET /api/status`

```json
{ "model": "qwen4", "state": "ready", "model_rss_gb": 15.1, "tok_s": 24.3,
  "memory": { "total_gb": 24.0, "used_gb": 19.6 },
  "tor": { "enabled": true, "running": true, "ip": "185.220.x.x", "is_tor": true },
  "sandbox": "/Users/you/local-ai/workspace" }
```

`GET /api/models` lists the models in `server/models.json` and whether each is installed.

## Models

`POST /api/load` `{"model": "deepseek"}` loads a model, stopping the current one first. Returns when it answers.

`POST /api/unload` frees the memory.

## Chat

`POST /api/chat` (stream)

```json
{ "model": "qwen4", "messages": [{"role": "user", "content": "hi"}],
  "max_tokens": 4096, "temperature": 0.6 }
```

Events: `status`, `think` (reasoning text), `text` (answer text), `done` with `tok_s`, `error`.

```bash
curl -N http://127.0.0.1:7777/api/chat -H 'content-type: application/json' \
  -d '{"model":"deepseek","messages":[{"role":"user","content":"hello"}]}'
```

## Council

`POST /api/council` (stream) `{"messages": [...], "drafter": "deepseek", "judge": "qwen4"}`

Events: `status`, `draft` (drafter text), `text` (final answer), `done`, `error`.

## Agent

`POST /api/agent/start` `{"task": "...", "model": "qwen4u", "folder": "~/code/project", "auto": true, "net": "off", "max_steps": 40}` returns `{"id": "..."}`. `net` is `"off"` (no network for commands) or `"tor"` (only the Tor port).

`GET /api/agent/events/<id>` (stream). Events: `step`, `token` (`part` is `think` or `text`), `tool` (`name`, `args`), `approve` (`id`, `name`, `args`, `why` is `manual` or `tainted`, `taint`), `taint` (`reason`, `step`, `tool`), `redacted` (`name`, `count`), `result`, `final`, `changes`, `undo`, `error`, `stopped`, `done`.

`POST /api/agent/undo` `{"id": "<job>"}` puts the folder back to before the task.

`POST /api/agent/approve` `{"id": "<job>", "approval": "<approve id>", "ok": true}`

`POST /api/agent/stop` `{"id": "<job>"}`

## Tor

`POST /api/tor` `{"enabled": true}` turns routing on or off. `{"check": true}` asks check.torproject.org through the current route and returns the status.

`GET /api/tor/status` returns `{daemon, enabled, proxy, bootstrap, control_port, isolation, exit_ip, exit_country, is_tor, checked_at, error}`. Bootstrap and country are null without a control port.

`POST /api/tor/leaktest` returns `{pass, checks: [{check, pass, detail}]}`.

`POST /api/tor/newnym` returns `{ok}` or `{ok: false, error}`. Never called automatically.

## Setup

`GET /api/setup` returns `{hardware, plan}`: the detected machine and the models that fit, also fit, or do not fit, each with a reason.

## The model backend directly

The loaded model also serves the plain OpenAI API on `http://127.0.0.1:8801/v1`. Use model name `qwen4u` or `deepseek`.
