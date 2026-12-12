"""Keep an agent conversation inside the model's context window.

A long job adds a file or a test log at every step, and the server refuses a request bigger than its
context. Before each call the conversation is fitted: the system prompt, the task and the latest steps
stay whole, and older tool results shrink to their first and last lines, oldest first.
"""
from __future__ import annotations

CHARS_PER_TOKEN = 3.2   # measured on code and logs with the Qwen tokenizers; errs on the side of more tokens
KEEP_LAST = 6           # the most recent messages are never shrunk
REPLY_ROOM = 1536       # tokens kept free for the model's own reply and tool call
SHRUNK_HEAD, SHRUNK_TAIL = 600, 400
REFIT = 0.6             # once over the budget, shrink to this share of it, so the next steps only append


def model_ctx(spec: dict, default: int = 32768) -> int:
    args = spec.get("args", [])
    if "-c" in args:
        try:
            return int(args[args.index("-c") + 1])
        except (IndexError, ValueError):
            pass
    return default


def tokens(msgs: list[dict]) -> int:
    chars = 0
    for m in msgs:
        chars += len(str(m.get("content") or "")) + 16
        for call in m.get("tool_calls") or []:
            chars += len(str(call.get("function", {}).get("arguments", ""))) + 32
    return int(chars / CHARS_PER_TOKEN) + 1


def shrink(text: str) -> str:
    if len(text) <= SHRUNK_HEAD + SHRUNK_TAIL + 80:
        return text
    cut = len(text) - SHRUNK_HEAD - SHRUNK_TAIL
    return f"{text[:SHRUNK_HEAD]}\n[... {cut} characters of this older result trimmed to fit the context ...]\n{text[-SHRUNK_TAIL:]}"


def fit(msgs: list[dict], ctx: int, tools_tokens: int = 1200) -> int:
    """Shrink older tool results in place until the request fits. Returns how many were shrunk.

    Once over the budget it shrinks down to REFIT of it, not just under it. The server reuses its
    cache for the unchanged start of the conversation, and any edit to an old message makes it
    read everything after that message again: on the 180B, 5000 tokens at 25 tok/s, over three
    minutes. Shrinking a little at every step would pay that at every step; this pays it once and
    leaves room for several steps that only append."""
    budget = ctx - REPLY_ROOM - tools_tokens
    if tokens(msgs) <= budget:
        return 0
    budget = int(budget * REFIT)
    shrunk = 0
    # 1. oldest results shrink to head and tail; 2. then the recent ones, never the newest;
    # 3. then the oldest drop to a one-line stub: the model still sees which tool ran and when
    stages = ((msgs[2:-KEEP_LAST], shrink), (msgs[2:-1], shrink), (msgs[2:-1], _stub))
    for window, cut in stages:                          # [0] system prompt, [1] the task
        for m in window:
            if tokens(msgs) <= budget:
                return shrunk
            text = str(m.get("content", ""))
            if m.get("role") == "tool" and not text.startswith(STUB):
                new = cut(text)
                if new != text:
                    m["content"] = new
                    shrunk += 1
    return shrunk


STUB = "[older result removed to fit the context"


def _stub(text: str) -> str:
    return f"{STUB}; it began: {text[:120]!r}]"


def result_cap(ctx: int, most: int = 20000) -> int:
    """Characters one tool result may hold: a third of the context, so a single result can never fill it."""
    return min(most, int(ctx * CHARS_PER_TOKEN / 3))
