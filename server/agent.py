"""The agent loop: one job per task, tools with approval, checkpoints so every
step can be undone, and a signed receipt at the end."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

import power
import skills
from backend import BACKEND, ContextOverflow
from checkpoints import Checkpoints
from context import calibrated, fit, model_ctx, result_cap, shrink_budget
from config import MODELS, SANDBOX, log, receipt
from prompts import (AGENT_SYSTEM, KEEP_GOING, LAST_STEPS, NUDGE, OUT_OF_STEPS, PIN, REVIEW, SMALL_TALK,
                     SMALL_TALK_REPLY, TOOLS, USER_SAID, calls_in_text)
import jobstore
from safety import MUTATING, NEEDS_APPROVAL, fence, injection_reason, is_tainting, needs_approval, redact
from sandbox import _LOCAL, NET_MODES, fresh_folder, project_folder, seatbelt_profile
from signing import SIGNER, model_record, sign_receipt
from tools import run_tool



HARD_CAP = 300   # an autonomous job extends itself up to here, then always asks before going on


def followup(task: str, prior: dict | None) -> str:
    """A follow-up task carries the earlier task and its report, so "now add a --pretty flag" makes sense."""
    if not prior:
        return task
    return (f"This continues earlier work in this same folder.\nEarlier task: {prior['task']}\n"
            f"Your report then:\n{prior['final'][:3000]}\n\nNew task: {task}\n"
            "Start by mapping the folder to see where things stand, then do the new task in the existing project. "
            "Keep its layout and style, and keep every existing test passing.")

class Agent:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        for rec in jobstore.load_all().values():     # a restart keeps the agent history
            self.jobs[rec["id"]] = {**rec, "root": Path(rec["root"]), "done": True, "events": rec.get("events", []),
                                    "cond": threading.Condition(), "stop": threading.Event(), "inbox": [],
                                    "approvals": {}, "snaps": [], "trace": [], "nets": [], "seen": "",
                                    "tainted": False, "taint_reason": "", "plan": rec.get("plan", []),
                                    "notes": rec.get("notes", []), "brain": "", "phase": None}

    def new_job(self, task: str, model: str, auto: bool, work: Path, net: str = "off") -> dict:
        if net not in NET_MODES:
            raise ValueError(f"net must be one of {NET_MODES}")
        jid = uuid.uuid4().hex[:12]
        job = {"id": jid, "task": task, "model": model, "auto": auto, "net": net, "events": [], "done": False,
               "trace": [], "nets": [], "root": work, "snaps": [], "tainted": False, "taint_reason": "", "seen": "",
               "stop": threading.Event(), "approvals": {}, "cond": threading.Condition(), "inbox": [],
               "plan": [], "notes": [], "brain": "", "phase": None}
        self.jobs[jid] = job
        return job

    def summary(self, job: dict) -> dict:
        """What the page needs to show a job again after a reload, or to offer a follow-up."""
        final = next((e.get("text", "") for e in reversed(job["events"]) if e["kind"] == "final"), "")
        return {"id": job["id"], "task": job["task"], "folder": str(job["root"]), "net": job["net"],
                "model": job["model"], "started": job["events"][0]["t"] if job["events"] else time.time(),
                "ended": job["events"][-1]["t"] if job["events"] else time.time(),
                "done": job["done"], "final": final}

    def current(self) -> dict:
        """The running job, if any, and the last finished one that worked in a project folder."""
        jobs = sorted(self.jobs.values(), key=lambda j: j["events"][0]["t"] if j["events"] else 0)
        running = next((j for j in reversed(jobs) if not j["done"]), None)
        last = next((j for j in reversed(jobs) if j["done"] and j["root"] != SANDBOX), None)
        return {"running": self.summary(running) if running else None, "last": self.summary(last) if last else None}

    def start(self, task: str, model: str, *, auto: bool = False, max_steps: int = 60, folder: str = "",
              net: str = "off", follow: str = "", brain: str = "") -> str:
        if SMALL_TALK.match(task):        # "hey" is not a job: answer, no folder, no model, no tools
            SANDBOX.mkdir(parents=True, exist_ok=True)
            job = self.new_job(task, model, auto, SANDBOX, net)
            self.emit(job, "final", text=SMALL_TALK_REPLY)
            root = job["root"]
            if job.get("fresh") and root.parent == SANDBOX and root.is_dir() and not any(root.iterdir()):
                root.rmdir()      # a fresh folder the job never wrote to: nothing to keep
            job["done"] = True
            self.emit(job, "done")
            return job["id"]
        prev = self.jobs.get(follow) if follow else None
        if prev and (not prev["done"] or prev["root"] == SANDBOX
                     or (folder and project_folder(folder) != prev["root"])):
            prev = None                   # a follow-up continues a finished job's project, nothing else
        if prev:
            work, fresh = prev["root"], False
        else:
            work = project_folder(folder) if folder else fresh_folder(task)
            fresh = not folder
        cutoff = time.time() - 3600
        for jid in [j for j, v in self.jobs.items() if v["done"] and v["events"] and v["events"][-1]["t"] < cutoff]:
            del self.jobs[jid]   # a finished job's events hold file contents; keep them an hour, not forever
        job = self.new_job(task, model, auto, work, net)
        job["fresh"] = fresh
        job["brain"] = brain if brain and brain in MODELS and brain != model else ""
        if prev:
            job["prior"] = self.summary(prev)
        threading.Thread(target=self._run, args=(job, max_steps), daemon=True).start()
        return job["id"]

    def emit(self, job: dict, kind: str, **data) -> None:
        with job["cond"]:
            job["events"].append({"kind": kind, "t": time.time(), **data})
            n = len(job["events"])
            job["cond"].notify_all()
        if jobstore.should_save(kind, n):
            jobstore.save(job)

    def approve(self, jid: str, aid: str, ok: bool) -> None:
        job = self.jobs[jid]
        with job["cond"]:
            job["approvals"][aid] = ok
            job["cond"].notify_all()

    def say(self, jid: str, text: str) -> None:
        """A message from the user to a running job. The agent reads it at the start of its next step."""
        job = self.jobs[jid]
        text = text.strip()
        if not text:
            raise ValueError("empty message")
        if job["done"]:
            raise ValueError("this job has finished: start a follow-up instead")
        with job["cond"]:
            job["inbox"].append(text)
        self.emit(job, "said", text=text)

    def _read_inbox(self, job: dict, msgs: list) -> bool:
        """Moves the user's messages into the conversation; True when there were any."""
        with job["cond"]:
            said, job["inbox"] = job["inbox"], []
        for text in said:
            msgs.append({"role": "user", "content": USER_SAID.format(text=text)})
        return bool(said)

    def _wait_approval(self, job: dict, aid: str) -> bool:
        with job["cond"]:
            while aid not in job["approvals"] and not job["stop"].is_set():
                job["cond"].wait(timeout=1)
            return job["approvals"].get(aid, False)

    def undo(self, jid: str) -> str:
        job = self.jobs[jid]
        if not job["snaps"]:
            raise ValueError("nothing to undo")
        step, commit = job["snaps"].pop()
        Checkpoints(job["root"]).restore(commit)
        self.emit(job, "undo", step=step)
        return f"restored the folder to before step {step}"

    def _pin(self, job: dict) -> str:
        plan = "\n".join(job["plan"]) if job["plan"] else "(no plan yet; call plan to make one on a multi-step task)"
        notes = "\n".join(f"- {n}" for n in job["notes"]) if job["notes"] else "(none yet)"
        return PIN.format(plan=plan, notes=notes)

    def _repin(self, job: dict, msgs: list) -> None:
        """Keep one plan-and-notes message, always at the end, so neither is lost when old output is trimmed."""
        msgs[:] = [m for m in msgs
                   if not (m["role"] == "user" and isinstance(m.get("content"), str)
                           and m["content"].startswith("YOUR PLAN AND NOTES"))]
        if job["plan"] or job["notes"]:
            msgs.append({"role": "user", "content": self._pin(job)})

    def _active_model(self, job: dict) -> str:
        """The 180B brain for the hard moments, the fast driver otherwise."""
        return job["brain"] if job["brain"] and job["phase"] else job["model"]

    def _run(self, job: dict, max_steps: int) -> None:
        SANDBOX.mkdir(parents=True, exist_ok=True)
        _LOCAL.root, _LOCAL.net, _LOCAL.jid, _LOCAL.seen = job["root"], job["net"], job["id"], ""
        cps = Checkpoints(job["root"])
        job["start_commit"] = start_commit = cps.snap("agent start: " + job["task"][:60])
        ctx = model_ctx(MODELS.get(job["model"], {}))
        budget_ctx = ctx   # lowered when the server counts more tokens than fit() estimated
        msgs = [{"role": "system", "content": AGENT_SYSTEM.format(sandbox=job["root"], skills=skills.catalog())},
                {"role": "user", "content": followup(job["task"], job.get("prior"))}]
        nudges = 0
        # with the internet off the web tool is not even offered; run_tool refuses it as well
        tools = TOOLS if job["net"] == "tor" else [t for t in TOOLS if t["function"]["name"] != "web_fetch"]
        failed: dict[str, int] = {}
        since_edit: dict[str, str] = {}   # calls made since the last file change, and what they returned
        repeats = 0
        cap = max_steps
        try:
            step = 0
            while True:
                step += 1
                if step > cap:
                    if job["auto"] and cap < HARD_CAP:
                        cap = min(cap + max_steps, HARD_CAP)
                        self.emit(job, "extended", cap=cap)
                        msgs.append({"role": "user", "content": KEEP_GOING.format(n=step - 1)})
                    else:
                        aid = uuid.uuid4().hex[:8]
                        self.emit(job, "ask_continue", id=aid, steps=step - 1)
                        if self._wait_approval(job, aid):
                            cap = step - 1 + max_steps
                            msgs.append({"role": "user", "content": KEEP_GOING.format(n=step - 1)})
                        else:
                            msgs.append({"role": "user", "content": OUT_OF_STEPS})
                            last = BACKEND.complete(job["model"], msgs, max_tokens=1024, temperature=0.2,
                                                    stop_flag=job["stop"], think=False)
                            self.emit(job, "final",
                                      text=f"stopped after {step - 1} steps. " + last.split("DONE:", 1)[-1].strip())
                            break
                if job["stop"].is_set():
                    self.emit(job, "stopped")
                    break
                if step > 1 and (rest := power.cool_pause(power.cached_status()["thermal"])):
                    self.emit(job, "cool", seconds=rest)
                    if job["stop"].wait(rest):
                        continue
                self.emit(job, "step", n=step)
                self._read_inbox(job, msgs)
                if step == cap - 2:
                    msgs.append({"role": "user", "content": LAST_STEPS})
                self._repin(job, msgs)
                active = self._active_model(job)
                if active != job["model"]:
                    self.emit(job, "escalate", to=active, phase=job["phase"])
                ctx = model_ctx(MODELS.get(active, {}))
                reply, native = "", []
                # the token count in fit() is an estimate; the server counts exactly. If it refuses the request as too
                # long, budget against what it counted and ask again, instead of ending the job
                for attempt in range(4):
                    fit(msgs, calibrated(msgs, budget_ctx, lambda m, k=active: BACKEND.count_tokens(k, m, tools)))
                    try:
                        for kind, piece in BACKEND.stream(active, msgs, max_tokens=4096, temperature=0.2,
                                                          stop_flag=job["stop"], tools=tools, think=False,
                                                          purpose="agent"):
                            if kind == "tool_calls":
                                native = piece
                                continue
                            if kind == "text":
                                reply += piece
                            self.emit(job, "token", part="tool" if kind == "tool_delta" else kind, text=piece)
                        break
                    except ContextOverflow as over:
                        if attempt == 3 or reply or native:
                            raise
                        budget_ctx = shrink_budget(budget_ctx, over, ctx)
                        log(f"agent {job['id']}: {over.n_prompt} tokens over a {over.n_ctx} context; trimming to {budget_ctx}")
                        self.emit(job, "trim", tokens=over.n_prompt, context=over.n_ctx)
                if BACKEND.last_net:
                    job["nets"].append(BACKEND.last_net)
                job["phase"] = None
                calls = native or calls_in_text(reply)
                if calls:
                    c0 = calls[0]
                    c0["id"] = c0["id"] or f"call_{step}"
                    msgs.append({"role": "assistant", "content": reply,
                                 "tool_calls": [{"id": c0["id"], "type": "function",
                                                 "function": {"name": c0["name"], "arguments": c0["arguments"]}}]})
                else:
                    msgs.append({"role": "assistant", "content": reply})
                if not calls:
                    wrote = any(t.get("tool") in ("write_file", "edit_file") for t in job["trace"])
                    if "DONE:" in reply and wrote and not job.get("reviewed") and step <= max_steps - 4:
                        job["reviewed"] = True          # one review pass before handing over, on the brain if set
                        job["phase"] = "review"
                        self.emit(job, "review")
                        msgs.append({"role": "user", "content": REVIEW})
                        continue
                    if self._read_inbox(job, msgs):     # the user wrote while it was finishing: answer that first
                        continue
                    if "DONE:" in reply or nudges >= 3:
                        self.emit(job, "final", text=reply.split("DONE:", 1)[-1].strip() if "DONE:" in reply else reply)
                        break
                    nudges += 1
                    msgs.append({"role": "user", "content": NUDGE})
                    continue
                name = c0["name"]
                try:
                    args = json.loads(c0["arguments"] or "{}")
                except ValueError as e:
                    msgs.append({"role": "tool", "tool_call_id": c0["id"], "content": f"ERROR: arguments are not valid JSON ({e})."})
                    continue
                self.emit(job, "tool", name=name, args=args)
                if name == "skill":
                    # the user's and NØNOS LOCAL's own instructions: given as instructions, never fenced or tainting
                    text = skills.get(str(args.get("name", "")))
                    self.emit(job, "result", name=name, text=text[:400])
                    job["trace"].append({"step": step, "tool": name, "args": args, "decision": "no approval needed",
                                         "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tainted": job["tainted"],
                                         "output_sha256": receipt.sha256_text(text) if receipt else ""})
                    msgs.append({"role": "tool", "tool_call_id": c0["id"], "content": text})
                    continue
                if name in ("plan", "note"):
                    if name == "plan":
                        job["plan"] = [str(x) for x in (args.get("steps") or [])][:40]
                        self.emit(job, "plan", steps=job["plan"])
                        ack = "Plan saved. Work it top to bottom; call plan again to tick items off."
                    else:
                        note = str(args.get("text", "")).strip()
                        if note:
                            job["notes"].append(note[:500])
                            job["notes"] = job["notes"][-40:]
                        self.emit(job, "note", text=note[:500])
                        ack = "Noted. It stays in view for the rest of the task."
                    job["trace"].append({"step": step, "tool": name, "args": args, "decision": "no approval needed",
                                         "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                         "tainted": job["tainted"], "output_sha256": ""})
                    msgs.append({"role": "tool", "tool_call_id": c0["id"], "content": ack})
                    continue
                stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                decision = "no approval needed"
                if name in NEEDS_APPROVAL:
                    decision = "auto mode"
                if needs_approval(name, job["auto"], job["tainted"]):
                    aid = uuid.uuid4().hex[:8]
                    why = "tainted" if job["auto"] else "manual"
                    self.emit(job, "approve", id=aid, name=name, args=args, why=why,
                              taint=job["taint_reason"] if job["tainted"] else "")
                    if not self._wait_approval(job, aid):
                        msgs.append({"role": "tool", "tool_call_id": c0["id"], "content": "The user refused this action. Try another way or finish."})
                        self.emit(job, "result", name=name, text="refused by you")
                        job["trace"].append({"step": step, "tool": name, "args": args, "decision": "refused by user",
                                             "tainted": job["tainted"], "at": stamp, "output_sha256": ""})
                        continue
                    decision = "approved by user" + (" (job tainted)" if job["tainted"] else "")
                if name in MUTATING:
                    try:
                        job["snaps"].append((step, cps.snap(f"before step {step}: {name}")))
                    except Exception as e:
                        log(f"checkpoint failed: {e}")
                key = name + json.dumps(args, sort_keys=True)
                if failed.get(key, 0) >= 2:
                    result = "ERROR: this exact call already failed twice. Do not repeat it: try something else, or finish with DONE:."
                    job["phase"] = "stuck"      # next turn runs on the brain if one is set
                else:
                    try:
                        result = run_tool(name, args)
                    except Exception as e:
                        result = f"ERROR: {e}"
                if result.startswith("ERROR") or (name == "web_fetch" and result[:4].strip().isdigit()):
                    failed[key] = failed.get(key, 0) + 1
                elif name in MUTATING:
                    failed.clear()      # the folder changed: an old failure may pass now
                if name in ("write_file", "edit_file"):
                    since_edit.clear()
                elif since_edit.get(key) == result:
                    # the same call, the same answer, nothing edited in between: it is going round in circles
                    repeats += 1
                    result = ("NOTE: you already made this exact call since your last edit and got this same "
                              "output. Nothing changed. Do not run it again: make the next change, or if the task "
                              "is done, reply DONE: with the report.\n" + result)
                else:
                    since_edit[key] = result
                result, hidden = redact(result)
                if hidden:
                    self.emit(job, "redacted", name=name, count=hidden)
                if name != "web_fetch":
                    job["seen"] = (job["seen"] + "\n" + result)[-2_000_000:]
                    _LOCAL.seen = job["seen"]
                if not job["tainted"]:
                    marker = injection_reason(result)
                    reason = (f"read a web page ({str(args.get('url', ''))[:200]})" if is_tainting(name)
                              else f"{name} output contains an instruction-like phrase: {marker!r}" if marker else "")
                    if reason:
                        job["tainted"], job["taint_reason"] = True, reason
                        self.emit(job, "taint", reason=reason, step=step, tool=name)
                job["trace"].append({"step": step, "tool": name, "args": args, "decision": decision, "at": stamp,
                                     "tainted": job["tainted"], "output": result[:4000],
                                     "output_sha256": receipt.sha256_text(result) if receipt else ""})
                self.emit(job, "result", name=name, text=result[:4000])
                label = {"read_file": "path", "write_file": "path", "edit_file": "path", "tree": "path", "list_dir": "path",
                         "search": "pattern", "run": "command", "web_fetch": "url"}.get(name, "")
                lab = f"{label}={str(args.get(label, ''))[:160]}" if label and args.get(label) is not None else ""
                msgs.append({"role": "tool", "tool_call_id": c0["id"], "content": fence(name, lab, result[:result_cap(ctx)])})
                if repeats >= 3:
                    repeats = 0
                    msgs.append({"role": "user", "content": "You are repeating checks that already passed and changing "
                                 "nothing. Stop checking. If the task is done, reply DONE: with the report now."})
            try:
                changed = cps.git("diff", "--stat", start_commit).strip()
                cps.snap("agent end")
                changed = cps.diff(start_commit, "HEAD").strip()
                if changed:
                    self.emit(job, "changes", text=changed)
            except Exception as e:
                log(f"diff failed: {e}")
        except Exception as e:
            self.emit(job, "error", text=str(e))
        finally:
            finals = [e["text"] for e in job["events"] if e["kind"] == "final"]
            if SIGNER:
                nets = job["nets"]
                offline = all(n.get("offline") is True for n in nets) if nets else None
                r = sign_receipt({"kind": "agent", "model": model_record(job["model"]), "input": job["task"],
                                  "input_sha256": receipt.sha256_text(job["task"]),
                                  "output": finals[-1] if finals else "", "output_sha256": receipt.sha256_text(finals[-1] if finals else ""),
                                  "agent": {"auto": job["auto"], "steps": job["trace"], "sandbox": str(job["root"]),
                                            "net": job["net"], "tainted": job["tainted"], "taint_reason": job["taint_reason"],
                                            "sandbox_profile_sha256": receipt.sha256_text(seatbelt_profile(job["net"], job["root"]))},
                                  "inference_network": {"offline": offline, "snapshots": len(nets),
                                                        "sockets": sorted({s for n in nets for s in n.get("sockets", [])})}})
                if r:
                    self.emit(job, "receipt", id=r["id"], model=r["model"]["fingerprint"][:12], offline=offline,
                              steps=len(job["trace"]))
            job["done"] = True
            self.emit(job, "done")
            for k in ("root", "net", "jid", "seen"):
                _LOCAL.__dict__.pop(k, None)


AGENT = Agent()
