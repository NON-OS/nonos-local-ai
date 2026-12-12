# Formal model of the NONOS Local safety policy

This folder is a Lean 4 project. It states the agent's safety policy as
small functions, proves properties of those functions, and builds an
executable that a Python test uses to check the model against the real code
in `server/sandbox.py` (`path_allowed`, `seatbelt_profile`) and
`server/safety.py` (`needs_approval`, `is_tainting`).

Plain Lean core only, no Mathlib. The toolchain is pinned in
`lean-toolchain` (Lean 4.36.0), so a machine with that toolchain builds
offline in a few seconds.

## How to check it

    cd formal && lake build && lake exe check

`lake build` compiles every proof. It fails if a proof is missing or wrong.
`NonosFormal/Check.lean` also runs an axiom audit on every main theorem: the
build stops if any of them depends on an axiom other than the three in Lean
core (`propext`, `Quot.sound`, `Classical.choice`). A `sorry` shows up there
as the axiom `sorryAx`, and `native_decide` as an extra axiom, so neither can
slip in. The build log also prints `#print axioms` for the headline theorems.

`lake exe check` runs the model on a few dozen fixed cases and says whether
each verdict is the expected one.

The differential test, from the repository root:

    python3 -m unittest tests.test_formal_diff -v

## What is proved

Paths (`NonosFormal/Path.lean`). A path is a list of components below `/`.
`normalize` drops empty and `.` pieces and lets `..` remove one component
(nothing happens at `/`). Symlink resolution is a function `resolve` that the
theorems take as an argument, so they hold for any resolution whatsoever.

- `allowed_inside_root`: if `path_allowed` says yes, the resolved path has
  the root as a component prefix.
- `allowed_not_protected` and `allowed_not_protected_folded`: an allowed
  path never has a protected location (`~/.ssh`, `~/.gnupg`,
  `~/Library/Keychains`, `~/.aws`, `~/.config/gh`, plus whatever else the
  code lists) as a component prefix, compared exactly or after folding case.
- `allowed_not_secret` and `allowed_file_name_not_secret`: no component
  below the root, the file name included, ends in `.key`, `.pem` or `.seed`.
- `allowed_inside_home`: with a root that `project_folder` accepts, an
  allowed path is inside home and the root is not home itself.
- `dotdot_cannot_escape` and `dotdot_relative_allowed_prefix`: an allowed
  relative input never leaves the root lexically. With no symlinks, if the
  normalized join of root and input is allowed, the root is its prefix.
- `climb_bounded` and `dotdot_climbs_only_through_ancestors`: even without
  the policy, each `..` climbs at most one level, so a lexical walk can only
  leave the root by passing through one of its ancestors.
- `normalize_normalized` and `normalize_idem`: the output of `normalize`
  has no empty, `.` or `..` pieces, and normalizing twice changes nothing.
- `string_prefix_trick` and `string_prefix_trick_refused`: `/a/bc` starts
  with `/a/b` as a string, but not as a list of components, and the policy
  refuses `/h/a/bc/x` under the root `/h/a/b`. `real_child_accepted` shows
  the check is not vacuous.

Approval and taint (`NonosFormal/Approval.lean`). A job is a list of calls.
Each call records its tool, whether it ran (a refused call does not), and
whether its output was flagged as instruction-like. Taint becomes true when a
call that ran is a `web_fetch` or was flagged, and is never cleared.

- `taint_monotone` and `taint_monotone_index`: taint never goes from true
  back to false along any trace.
- `after_taint_mutating_needs_approval`: after any tainting call at
  position i, every mutating call at a later position needs approval, for
  both values of auto. `tainted_prefix_forces_approval` says the same for a
  trace split into a tainted prefix and the rest.
- `manual_mode_needs_approval`: with auto off, every tool in
  NEEDS_APPROVAL needs approval.
- `readonly_never_needs_approval`: `tree`, `search` and `read_file` never
  need approval. `other_never_needs_approval`: neither does an unknown name.
- `auto_untainted_no_approval` and `auto_web_fetch_no_approval` state what
  auto mode skips, so nobody reads more into the guarantees than is there:
  with auto on and no taint nothing waits, and `web_fetch` itself never
  waits in auto mode.

Network (`NonosFormal/Network.lean`). A destination is an IPv4 address and
a port.

- `off_empty` and `off_denies_all`: under `off` nothing is allowed.
- `tor_singleton` and `tor_allows_iff`: under `tor` the allowed set is
  exactly `127.0.0.1:9050`. `tor_only_9050`: other loopback ports are refused.
- `allowed_is_loopback` and `non_loopback_never_allowed`: no mode ever
  allows a destination outside 127.0.0.0/8.

## What is modeled and what is trusted

The proofs are about the Lean functions. They say something about the
running program only through the differential test and the assumptions
below. These are the gaps, stated plainly.

1. Python's `os.path.realpath` is trusted. The model treats resolution as
   an opaque function and checks the policy on its output. If realpath
   returned a path that does not name the file the OS will open, the proofs
   would not notice. Time-of-check to time-of-use races are outside the
   model: a symlink swapped between `path_allowed` and the `open` call is
   not covered.
2. Case folding is trusted. The code lowercases with Python's
   `str.lower()` before the protected and key-name checks, because APFS is
   case-insensitive by default. The model takes the fold as a parameter. The
   test passes Python's own lowercase forms to Lean for any component where
   they differ from ASCII lowercase, so non-ASCII folding (for example the
   Kelvin sign) is taken from Python, not checked. Whether `str.lower()`
   agrees with APFS's own folding, including Unicode normalization, is not
   checked.
3. The seatbelt profile is trusted to be enforced. The network model is the
   intended policy. The code writes it as a sandbox profile
   (`(deny network-outbound)` plus, for tor, one
   `(allow network-outbound (remote ip "localhost:PORT"))`), and macOS
   `sandbox-exec` enforces it. The test reads that profile text with a small
   interpreter and compares it to the model. It does not run anything under
   the sandbox, and it reads seatbelt's `localhost` as `127.0.0.1`. Seatbelt
   may also match `::1` for `localhost`, which the IPv4 model does not
   describe. The port comes from `NONOS_LOCAL_TOR`; the model fixes 9050,
   which is the default.
4. Symlinks are not modeled concretely. The test builds real symlinks in a
   temp folder (pointing inside, outside, at protected folders, at key
   files, dangling, looping, relative) and feeds Lean the path Python's
   realpath produced. For inputs with no symlink on the way, it feeds the
   raw input and lets the Lean `normalize` do the work.
5. Approval traces are simulated. The test drives `needs_approval` and
   `is_tainting` through a small loop in the test file that follows the
   order of the server loop (decide, run, then taint). It does not run the
   real agent loop, so a future change to that loop is not caught here.
6. The root rule is checked against `project_folder()`. The default
   sandbox from `NONOS_LOCAL_SANDBOX` does not go through `project_folder`,
   so the theorem `allowed_inside_home` covers project folders the user
   picks, not a sandbox set through that environment variable.

## Where the code goes beyond the brief

The model follows the code as it landed, which is stricter than the brief
in three places. The theorems hold either way.

- `path_allowed` refuses any input with a `..` piece, split on both `/`
  and `\`, even when the result would stay inside the root.
- The key-name check covers every component below the root and every
  piece of the raw input, not only the file name, and ignores case.
- The protected check ignores case.

## Files

- `NonosFormal/Path.lean`, `Approval.lean`, `Network.lean`: the model and
  the proofs.
- `NonosFormal/Check.lean`: the axiom audit.
- `Main.lean`: the `check` executable. `check diff` reads one case per line
  on stdin (fields are hex-encoded UTF-8) and prints one verdict per line.
- `../tests/test_formal_diff.py`: the differential test.
