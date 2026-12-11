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

`POST /api/agent/start` `{"task": "...", "model": "qwen4", "auto": false, "max_steps": 30}` returns `{"id": "..."}`.

`GET /api/agent/events/<id>` (stream). Events: `step`, `token` (`part` is `think` or `text`), `tool` (`name`, `args`), `approve` (`id`, `name`, `args`), `result`, `final`, `error`, `stopped`, `done`.

`POST /api/agent/approve` `{"id": "<job>", "approval": "<approve id>", "ok": true}`

`POST /api/agent/stop` `{"id": "<job>"}`

## Tor

`POST /api/tor` `{"enabled": true}` turns routing on or off. `{"check": true}` asks check.torproject.org through the current route and returns the status.

## The model backend directly

The loaded model also serves the plain OpenAI API on `http://127.0.0.1:8801/v1`. Use model name `qwen4` or `deepseek`; for the MLX model use `default_model`.
