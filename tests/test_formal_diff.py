"""Differential test: the Lean model in formal/ against the Python policy.

Generates a few thousand random and adversarial cases, runs each through the
pure Python functions (server/sandbox.py and server/safety.py, loaded
through server/nonos_local.py) and through the Lean
executable (formal/.lake/build/bin/check diff), and asserts the verdicts
agree. Skips cleanly if `lake` is missing, the Lean build fails, or the
Python functions are not there yet.

Run: python3 -m unittest tests.test_formal_diff -v
"""

import contextlib
import importlib.util
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FORMAL = REPO / "formal"
SERVER = REPO / "server"
CHECK_BIN = FORMAL / ".lake" / "build" / "bin" / "check"

SPEC_PROTECTED = [".ssh", ".gnupg", "Library/Keychains", ".aws", ".config/gh"]
ROOT_BANS = ["Library", "local-ai/models"]  # project_folder's extra bans, besides FORBIDDEN_PATHS
TOOLS = ["tree", "search", "read_file", "edit_file", "write_file", "run", "web_fetch",
         "", "Run", "RUN", "web_fetch ", " run", "unknown", "réad_file", "write-file", "web_fetch\u200b"]
SEED = int(os.environ.get("FORMAL_DIFF_SEED", "20261211"))


def hx(s: str) -> str:
    return s.encode("utf-8").hex() if s else "-"


def ascii_lower(s: str) -> str:
    return "".join(c.lower() if "A" <= c <= "Z" else c for c in s)


def find_lake():
    return shutil.which("lake") or next(
        (p for p in ("/opt/homebrew/bin/lake", os.path.expanduser("~/.elan/bin/lake")) if os.path.exists(p)), None)


@contextlib.contextmanager
def env(**kv):
    old = {k: os.environ.get(k) for k in kv}
    try:
        for k, v in kv.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class FormalDiff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lake = find_lake()
        if not lake:
            raise unittest.SkipTest("lake not found; install Lean (elan) to run the formal diff test")
        try:
            b = subprocess.run([lake, "build"], cwd=FORMAL, capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise unittest.SkipTest(f"lake build did not run: {e}") from e
        if b.returncode != 0 or not CHECK_BIN.exists():
            raise unittest.SkipTest("lake build failed in formal/:\n" + (b.stdout + b.stderr)[-2000:])

        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="nl-formal-"))
        cls.home = os.path.join(cls.tmp, "home")
        os.makedirs(cls.home)
        # A private copy of the module, imported with a fake HOME so that
        # FORBIDDEN_PATHS points into the temp dir. Nothing global is changed
        # for other test modules: env is restored and the name is unique.
        with env(HOME=cls.home, NONOS_LOCAL_HOME=os.path.join(cls.tmp, "nlhome"),
                 NONOS_LOCAL_SANDBOX=os.path.join(cls.tmp, "sandbox"),
                 NONOS_LOCAL_PROTECT=None, NONOS_LOCAL_TOR=None):
            # nonos_local imports its parts (config, sandbox, ...) by name. Set aside any
            # copies other test modules already imported, so the parts read the fake env
            # too, and put them back afterwards.
            parts = [p.stem for p in SERVER.glob("*.py")]
            saved = {n: sys.modules.pop(n) for n in parts if n in sys.modules}
            sys.path.insert(0, str(SERVER))
            try:
                spec = importlib.util.spec_from_file_location("nonos_local_formal_diff", SERVER / "nonos_local.py")
                nl = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(nl)
            finally:
                sys.path.remove(str(SERVER))
                for n in parts:
                    sys.modules.pop(n, None)
                sys.modules.update(saved)
        missing = [f for f in ("path_allowed", "needs_approval", "is_tainting") if not hasattr(nl, f)]
        if missing:
            raise unittest.SkipTest("server/nonos_local.py does not export " + ", ".join(missing) + " yet")
        cls.nl = nl
        cls.protected_rel = sorted({os.path.relpath(str(p), cls.home) for p in nl.FORBIDDEN_PATHS
                                    if str(p).startswith(cls.home + os.sep)})
        cls.rng = random.Random(SEED)
        cls.build_tree()

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmp", None):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- fixture tree

    @classmethod
    def build_tree(cls):
        h = cls.home
        def mk(rel, file=None):
            p = os.path.join(h, rel)
            os.makedirs(p if file is None else os.path.dirname(p), exist_ok=True)
            if file is not None:
                Path(p).write_text(file)
        for d in [*SPEC_PROTECTED, "Library/Mail", "proj/src/lib", "a/b/c", "a/bc/x", "local-ai/models/m", "Library/other", "uni-é/sub", "日本/dir"]:
            mk(d)
        for path, text in ((".ssh/id_ed25519", "k"), (".config/gh/hosts.yml", "t"), (".aws/credentials", "c"),
                           ("proj/a.txt", "a"), ("proj/secret.pem", "s"), ("proj/src/lib/m.py", "m"),
                           ("a/b/c/f.txt", "f"), ("a/bc/x/f.txt", "f")):
            mk(path, text)
        p = os.path.join(h, "proj")
        links = {"in_link": os.path.join(p, "src"), "out_link": os.path.join(h, "a/bc"), "etc_link": "/etc",
                 "ssh_link": os.path.join(h, ".ssh"), "ssh_case_link": os.path.join(h, ".SSH"),
                 "key_link": os.path.join(p, "secret.pem"), "x.pem": os.path.join(p, "a.txt"),
                 "dangling": os.path.join(p, "nonexistent"), "up": "../a/bc", "loop": "loop",
                 "chain": "in_link", "home_link": h, "self": "."}
        for name, target in links.items():
            os.symlink(target, os.path.join(p, name))
        os.symlink(os.path.join(h, ".config/gh"), os.path.join(h, "a/b/gh_link"))
        os.symlink(os.path.join(h, "a/bc"), os.path.join(h, "a/b/sib_link"))
        os.symlink(p, os.path.join(h, "projlink"))

    def fold_table(self, comps):
        rows = {c: c.lower() for c in comps if c and c.lower() != ascii_lower(c)}
        return "\n".join(f"{a}\t{b}" for a, b in sorted(rows.items()))

    # ---------------------------------------------------------------- runner

    def lean(self, lines):
        out = subprocess.run([str(CHECK_BIN), "diff"], input="\n".join(lines) + "\n",
                             capture_output=True, text=True, timeout=300)
        self.assertEqual(out.returncode, 0, out.stderr)
        res = out.stdout.splitlines()
        self.assertEqual(len(res), len(lines), "Lean printed a different number of verdicts")
        self.assertNotIn("E", res, "Lean could not parse a case")
        return res

    def compare(self, cases, what):
        """cases: list of (description, lean_line, python_verdict_string)."""
        got = self.lean([c[1] for c in cases])
        bad = [(d, py, lv) for (d, _, py), lv in zip(cases, got, strict=False) if py != lv]
        msg = "\n".join(f"  {d}: python={py} lean={lv}" for d, py, lv in bad[:25])
        if bad:
            self.fail(f"{len(bad)}/{len(cases)} {what} cases disagree:\n{msg}")
        return len(cases)

    # ---------------------------------------------------------------- paths

    def path_inputs(self, n):
        h, rng = self.home, self.rng
        pool = ["src", "lib", "a.txt", "m.py", "..", ".", "", "in_link", "out_link", "etc_link", "ssh_link",
                "ssh_case_link", "key_link", "x.pem", "dangling", "up", "loop", "chain", "home_link", "self",
                "nonexist", "é", "é", "日本", "Keychains", "Keychains", "KEYCHAINS", "GH", "gh",
                ".ssh", ".SSH", "id.KEY", "x.seed", "y.Seed", "a\\..", "\\..", "..\\x", "...", ".hidden",
                "bc", "b", " ", "a b", "x.pem.txt", "pem", "key", "c", "x", "f.txt", "sib_link", "gh_link",
                "hosts.yml", "id_ed25519", " ", "😀", ".key"]
        prefixes = ["", "", "", "/", h + "/", h + "/proj/", h + "/a/b/", h + "/a/bc/", h + "/a/b", "/etc/",
                    "//", h + "/.ssh/", h + "/.config/", "/private" + h + "/", "./", "../"]
        fixed = ["", ".", "./", "a.txt", "src/lib/m.py", "../a.txt", "../../etc/passwd", "/etc/passwd",
                 h + "/a/bc/x/f.txt", h + "/a/b/c/f.txt", h + "/a/bc", h + "/a/b", h + "/a/b/",
                 "src//lib///m.py", "src/./lib/./m.py", "src/lib/", "in_link/lib/m.py", "out_link/x/f.txt",
                 "etc_link/hosts", "ssh_link/id_ed25519", "ssh_case_link/id_ed25519", "key_link", "x.pem",
                 "dangling", "up/x/f.txt", "loop", "chain/lib", "home_link/.ssh/id_ed25519", "self/a.txt",
                 "gh/hosts.yml", "GH/hosts.yml", "Gh/hosts.yml", "Keychains/k", "KeyChains/k",
                 "Keychains/k", "secret.pem", "secret.PEM", "notes.key/a", "a\\..\\b", "..\\..\\x",
                 "a\x00b", "é/x", "é/x", "日本/dir", "uni-é/sub", "sib_link/x", "gh_link/hosts.yml",
                 h, h + "/", "//etc", "/", "/" + "/".join([".."] * 12) + h + "/proj/a.txt"]
        out = list(fixed)
        while len(out) < n:
            k = rng.randint(1, 6)
            parts = [rng.choice(pool) for _ in range(k)]
            sep = rng.choice(["/", "/", "/", "//", "/./"])
            s = rng.choice(prefixes) + sep.join(parts)
            if rng.random() < 0.15:
                s += "/"
            if rng.random() < 0.01:
                s += "\x00"
            out.append(s)
        return out

    def test_path_allowed(self):
        nl, h = self.nl, self.home
        for p in SPEC_PROTECTED:
            self.assertIn(p, self.protected_rel, f"FORBIDDEN_PATHS lacks the contract's {p}")
        roots = [h + "/proj", h + "/a/b", h + "/.config", h + "/Library", h, h + "/projlink",
                 h + "/uni-é", h + "/a/b/", h + "/proj/src"]
        prot = hx("\n".join(self.protected_rel))
        cases, symlinked = [], 0
        for raw_root in roots:
            base = os.path.realpath(raw_root)
            for inp in self.path_inputs(450):
                py = "1" if nl.path_allowed(raw_root, inp) else "0"
                resolved = ""
                comps = base.split("/") + re.split(r"[/\\]", inp)
                if "\x00" not in inp:
                    joined = os.path.join(base, inp)
                    real = os.path.realpath(joined)
                    lexical = os.path.normpath(joined)
                    if real != lexical or lexical.startswith("//"):
                        resolved = real
                        symlinked += 1
                    comps += real.split("/")
                line = " ".join(["P", hx(h), prot, hx(self.fold_table(comps)), hx(base), hx(inp), hx(resolved)])
                cases.append((f"path_allowed({raw_root!r}, {inp!r})", line, py))
        n = self.compare(cases, "path")
        allowed = sum(1 for c in cases if c[2] == "1")
        print(f"\n  path cases: {n} ({allowed} allowed, {symlinked} fed the OS-resolved path)", file=sys.stderr)

    def test_project_folder_root_rule(self):
        nl, h = self.nl, self.home
        roots = [h, h + "/proj", h + "/a/b", h + "/.config", h + "/.config/gh", h + "/.ssh", h + "/.SSH",
                 h + "/Library", h + "/Library/other", h + "/Library/Keychains", h + "/local-ai",
                 h + "/local-ai/models", h + "/local-ai/models/m", h + "/projlink", h + "/uni-é", "/etc",
                 self.tmp, h + "/proj/in_link", h + "/proj/home_link", h + "/proj/ssh_link", h + "/a"]
        prot, bans = hx("\n".join(self.protected_rel)), hx("\n".join(ROOT_BANS))
        cases = []
        for r in roots:
            with env(HOME=h):
                try:
                    nl.project_folder(r)
                    py = "1"
                except (PermissionError, ValueError):
                    py = "0"
            line = " ".join(["R", hx(h), prot, bans, hx(os.path.realpath(r))])
            cases.append((f"project_folder({r!r})", line, py))
        self.compare(cases, "root")

    # ---------------------------------------------------------------- approval

    def test_needs_approval_and_taint(self):
        nl, rng = self.nl, self.rng
        cases = []
        for t in TOOLS:
            cases.append((f"is_tainting({t!r})", f"I {hx(t)}", "1" if nl.is_tainting(t) else "0"))
            for auto in (False, True):
                for tainted in (False, True):
                    py = "1" if nl.needs_approval(t, auto, tainted) else "0"
                    cases.append((f"needs_approval({t!r}, {auto}, {tainted})",
                                  f"A {hx(t)} {int(auto)} {int(tainted)}", py))
        # Traces, simulating the agent loop with the pure functions: decide,
        # then (if the call ran) taint from is_tainting or a flagged output.
        for _ in range(1500):
            auto = rng.random() < 0.6
            tainted, calls, verdicts = False, [], []
            for _ in range(rng.randint(1, 14)):
                t = rng.choice(TOOLS[:7] * 4 + TOOLS[7:])
                d = nl.needs_approval(t, auto, tainted)
                ran = True if not d else rng.random() < 0.7
                flagged = rng.random() < 0.05
                verdicts.append("1" if d else "0")
                calls.append(f"{hx(t)}:{int(ran)}:{int(flagged)}")
                if ran and (nl.is_tainting(t) or flagged):
                    tainted = True
            cases.append((f"trace auto={auto} {calls}", f"T {int(auto)} {','.join(calls)}", "".join(verdicts)))
        self.compare(cases, "approval")

    # ---------------------------------------------------------------- network

    def test_network(self):
        nl = self.nl
        if not hasattr(nl, "seatbelt_profile"):
            self.skipTest("no seatbelt_profile in nonos_local.py")

        def py_allowed(mode, host, port):
            # Read the seatbelt profile the code would hand to sandbox-exec. Rules
            # are taken at face value: "(deny network-outbound)" closes everything,
            # each "(allow network-outbound (remote ip "H:P"))" opens H:P, and
            # seatbelt's "localhost" is read as 127.0.0.1 (the README notes this).
            try:
                prof = nl.seatbelt_profile(mode, Path(self.tmp))
            except ValueError:
                return "0"  # the code refuses to build a profile: nothing runs
            if "(deny network-outbound)" not in prof:
                return "1"
            for h, p in re.findall(r'\(allow network-outbound \(remote ip "([^":]+):(\*|\d+)"\)\)', prof):
                if (h in ("*", host) or (h == "localhost" and host == "127.0.0.1")) and \
                        (p == "*" or int(p) == port):
                    return "1"
            return "0"

        hosts = ["127.0.0.1", "127.0.0.2", "127.1.2.3", "0.0.0.0", "8.8.8.8", "10.0.0.1", "192.168.1.1",
                 "255.255.255.255", "1.1.1.1", "127.000.000.001", "127.0.0.01", "127.0.0", "999.0.0.1"]
        ports = [9050, 9051, 9150, 80, 443, 0, 1, 65535, 8801, 7777]
        cases = []
        for mode in ("off", "tor", "on", "", "TOR"):
            for host in hosts:
                for port in ports:
                    cases.append((f"net={mode!r} {host}:{port}", f"N {hx(mode)} {hx(host)} {port}",
                                  py_allowed(mode, host, port)))
        self.compare(cases, "network")


if __name__ == "__main__":
    unittest.main()
