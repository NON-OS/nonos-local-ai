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
    limit = budget = ctx - REPLY_ROOM - tools_tokens
    if tokens(msgs) <= budget:
        return 0
    budget = int(budget * REFIT)
    shrunk = 0
    # 1. oldest results shrink to head and tail; 2. then the recent ones, not yet the newest;
    # 3. then the older ones drop to a one-line stub: the model still sees which tool ran and when;
    # 4. last, the newest result shrinks to head and tail too, rather than the request being refused
    stages = ((msgs[2:-KEEP_LAST], shrink, budget), (msgs[2:-1], shrink, budget), (msgs[2:-1], _stub, budget),
              (msgs[2:], shrink, limit))
    for window, cut, goal in stages:                    # [0] system prompt, [1] the task
        for m in window:
            if tokens(msgs) <= goal:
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


def shrink_budget(budget_ctx: int, over, ctx: int) -> int:
    """The context to fit against after the server refused a request as too long.

    fit() estimated the request at or under budget_ctx, but the server counted over.n_prompt tokens against
    a context of over.n_ctx. Scale the budget by how far the estimate was off, with 10% more margin, and
    never below a quarter of the real context."""
    n_ctx = over.n_ctx or ctx
    if over.n_prompt <= 0:
        return max(ctx // 4, int(budget_ctx * 0.7))
    return max(ctx // 4, min(int(budget_ctx * 0.7), int(budget_ctx * n_ctx / over.n_prompt * 0.9)))


NEAR = 0.7   # past this share of the budget, the estimate is checked against the engine's exact count


def calibrated(msgs: list[dict], ctx: int, count) -> int:
    """The context to fit against, corrected by the engine's exact token count once the conversation nears the limit.

    tokens() estimates from characters, and code, logs and the chat template can run denser than it assumes.
    count(msgs) returns the exact length of the rendered request, or None. If the estimate is low by some
    factor, the context fit() sees shrinks by the same factor, so its trimming lands where the server counts."""
    est = tokens(msgs)
    if est < NEAR * ctx:
        return ctx
    exact = count(msgs)
    if not exact or exact <= est:
        return ctx
    return max(ctx // 4, int(ctx * est / exact))
