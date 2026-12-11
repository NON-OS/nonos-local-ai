/-
  `check`: runs the model on test cases.

  `lake exe check`        runs a few built-in cases and prints a summary.
  `lake exe check diff`   reads cases on stdin, one per line, and prints one
                          verdict line per case ("1" or "0", or a string of
                          them for a trace). Unparsable lines print "E".

  Every field is the hex of its UTF-8 bytes, so any string (spaces, tabs,
  unicode, newlines) passes through unchanged. An empty field is "-".

    P home protected fold root input resolved      path_allowed
        protected: newline-separated paths relative to home, e.g. ".ssh"
        fold:      lines "component<TAB>folded" for components whose case
                   folding is not plain ASCII lowercase (the caller supplies
                   them; everything else is ASCII-lowercased)
        resolved:  "-" means the model resolves nothing (resolve = id);
                   otherwise the absolute path the OS resolved input to.
    R home protected bans root                     project_folder accepts root
    A tool auto tainted          auto, tainted: "0" or "1" (not hex)
    T auto call,call,...         decisions along a trace, from untainted;
                                 a call is hex(tool):ran:flagged with bits
    I tool                       is_tainting
    N mode host port             port in decimal (not hex)
-/
import NonosFormal.Path
import NonosFormal.Approval
import NonosFormal.Network

open Nonos

def hexVal (c : Char) : Option Nat :=
  if '0' ≤ c ∧ c ≤ '9' then some (c.toNat - '0'.toNat)
  else if 'a' ≤ c ∧ c ≤ 'f' then some (c.toNat - 'a'.toNat + 10)
  else if 'A' ≤ c ∧ c ≤ 'F' then some (c.toNat - 'A'.toNat + 10)
  else none

def unhexBytes : List Char → Option (List UInt8)
  | [] => some []
  | a :: b :: rest => do
    let hi ← hexVal a
    let lo ← hexVal b
    let tl ← unhexBytes rest
    pure ((hi * 16 + lo).toUInt8 :: tl)
  | [_] => none

def unhex (s : String) : Option String :=
  if s = "-" then some ""
  else do
    let bs ← unhexBytes s.toList
    String.fromUTF8? (ByteArray.mk bs.toArray)

def parseBit : String → Option Bool
  | "0" => some false
  | "1" => some true
  | _ => none

def bit (b : Bool) : String := if b then "1" else "0"

def parseNat (s : String) : Option Nat :=
  if s.isEmpty || s.length > 9 then none
  else s.toList.foldlM (fun acc c =>
    if '0' ≤ c ∧ c ≤ '9' then some (acc * 10 + (c.toNat - '0'.toNat)) else none) 0

/-- Strict dotted quad: four decimal fields, 0..255, no leading zeros. -/
def parseOctet (s : String) : Option Nat := do
  let n ← parseNat s
  if n > 255 then none
  else if s.length > 1 && s.toList.head? = some '0' then none
  else some n

def parseIPv4 (s : String) : Option (Nat × Nat × Nat × Nat) :=
  match s.splitOn "." with
  | [a, b, c, d] => do
    pure (← parseOctet a, ← parseOctet b, ← parseOctet c, ← parseOctet d)
  | _ => none

def absPath (s : String) : Path.Path := Path.normalize (Path.rawComps s)

def relPaths (s : String) : List Path.Path :=
  (s.splitOn "\n").filter (· ≠ "") |>.map (fun p => Path.normalize (Path.rawComps p))

def asciiLower (s : String) : String := String.ofList (s.toList.map Char.toLower)

def foldWith (table : String) : Path.Comp → Path.Comp :=
  let pairs := (table.splitOn "\n").filterMap fun l =>
    match l.splitOn "\t" with
    | [a, b] => some (a, b)
    | _ => none
  fun c => match pairs.lookup c with
    | some f => f
    | none => asciiLower c

def evalLine (line : String) : Option String :=
  match line.splitOn " " with
  | ["P", home, prot, fold, root, input, resolved] => do
    let home ← unhex home
    let prot ← unhex prot
    let fold ← unhex fold
    let root ← unhex root
    let input ← unhex input
    let resolved ← unhex resolved
    let P : Path.Policy := { home := absPath home, protectedRel := relPaths prot, fold := foldWith fold }
    let resolve : Path.Path → Path.Path :=
      if resolved = "" then id else fun _ => absPath resolved
    pure (bit (Path.pathAllowed P resolve (absPath root) input))
  | ["R", home, prot, bans, root] => do
    let home ← unhex home
    let prot ← unhex prot
    let bans ← unhex bans
    let root ← unhex root
    let P : Path.Policy := { home := absPath home, protectedRel := relPaths prot, rootBansRel := relPaths bans }
    pure (bit (Path.rootOk P (absPath root)))
  | ["A", tool, auto, tainted] => do
    let tool ← unhex tool
    let auto ← parseBit auto
    let tainted ← parseBit tainted
    pure (bit (Approval.needsApproval (Approval.Tool.ofString tool) auto tainted))
  | ["T", auto, calls] => do
    let auto ← parseBit auto
    let cs ← (calls.splitOn ",").filter (· ≠ "") |>.mapM fun c =>
      match c.splitOn ":" with
      | [t, r, f] => do
        pure ({ tool := Approval.Tool.ofString (← unhex t), ran := ← parseBit r,
                flagged := ← parseBit f } : Approval.Call)
      | _ => none
    let ds := Approval.decisions auto false cs
    pure (String.join (ds.map bit))
  | ["I", tool] => do
    let tool ← unhex tool
    pure (bit (Approval.isTainting (Approval.Tool.ofString tool)))
  | ["N", mode, host, port] => do
    let mode ← unhex mode
    let host ← unhex host
    let port ← parseNat port
    match Network.NetMode.ofString mode, parseIPv4 host with
    | some m, some (a, b, c, d) => pure (bit (Network.netAllowed m ⟨a, b, c, d, port⟩))
    | _, _ => pure "0"   -- unknown mode or not an address: closed
  | _ => none

def stripEol (s : String) : String :=
  String.ofList ((s.toList.reverse.dropWhile (fun c => c = '\n' || c = '\r')).reverse)

partial def diffLoop (stdin : IO.FS.Stream) (stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  let l := stripEol line
  if l.isEmpty then
    diffLoop stdin stdout
  else
    stdout.putStrLn ((evalLine l).getD "E")
    diffLoop stdin stdout

def hex (s : String) : String :=
  if s.isEmpty then "-" else
  String.join (s.toUTF8.toList.map fun b =>
    let d := fun (n : Nat) => if n < 10 then Char.ofNat (48 + n) else Char.ofNat (87 + n)
    String.ofList [d (b.toNat / 16), d (b.toNat % 16)])

/-- Built-in cases: (description, line, expected verdict). -/
def selfCases : List (String × String × String) :=
  let prot := hex ".ssh\n.gnupg\nLibrary/Keychains\n.aws\n.config/gh"
  let p := fun (root input resolved : String) =>
    s!"P {hex "/h"} {prot} - {hex root} {hex input} {hex resolved}"
  let r := fun (root : String) =>
    s!"R {hex "/h"} {prot} {hex "Library\nlocal-ai/models"} {hex root}"
  [ ("child of root", p "/h/a/b" "x/y.txt" "", "1"),
    ("dotdot escape", p "/h/a/b" "../../etc/passwd" "", "0"),
    ("string prefix sibling", p "/h/a/b" "/h/a/bc/x" "", "0"),
    ("dotdot refused even if inside", p "/h/a/b" "c/../d" "", "0"),
    ("backslash dotdot refused", p "/h/a/b" "c\\..\\d" "", "0"),
    ("protected under root", p "/h/.config" "gh/hosts.yml" "", "0"),
    ("protected, other case", p "/h/.config" "GH/hosts.yml" "", "0"),
    ("secret file name", p "/h/a" "id.pem" "", "0"),
    ("secret file name, upper", p "/h/a" "id.PEM" "", "0"),
    ("secret folder name", p "/h/a" "x.key/notes" "", "0"),
    ("root ok", r "/h/a", "1"),
    ("root is home", r "/h", "0"),
    ("root outside home", r "/etc", "0"),
    ("root in Library", r "/h/Library/x", "0"),
    ("root contains .ssh", r "/h", "0"),
    ("symlink out", p "/h/a" "link/x" "/etc/x", "0"),
    ("symlink in", p "/h/a" "link/x" "/h/a/real/x", "1"),
    ("manual run", s!"A {hex "run"} 0 0", "1"),
    ("auto run clean", s!"A {hex "run"} 1 0", "0"),
    ("auto run tainted", s!"A {hex "run"} 1 1", "1"),
    ("read_file tainted", s!"A {hex "read_file"} 0 1", "0"),
    ("trace", s!"T 1 {hex "run"}:1:0,{hex "web_fetch"}:1:0,{hex "read_file"}:1:0,{hex "edit_file"}:1:0", "0001"),
    ("refused fetch does not taint", s!"T 1 {hex "web_fetch"}:0:0,{hex "run"}:1:0", "00"),
    ("flagged output taints", s!"T 1 {hex "read_file"}:1:1,{hex "write_file"}:1:0", "01"),
    ("tor ok", s!"N {hex "tor"} {hex "127.0.0.1"} 9050", "1"),
    ("tor other port", s!"N {hex "tor"} {hex "127.0.0.1"} 9051", "0"),
    ("off", s!"N {hex "off"} {hex "127.0.0.1"} 9050", "0"),
    ("tor remote", s!"N {hex "tor"} {hex "8.8.8.8"} 9050", "0") ]

def main (args : List String) : IO UInt32 := do
  match args with
  | ["diff"] =>
    diffLoop (← IO.getStdin) (← IO.getStdout)
    return 0
  | [] =>
    let mut bad := 0
    for (name, line, want) in selfCases do
      let got := (evalLine line).getD "E"
      if got != want then
        IO.println s!"FAIL {name}: got {got}, want {want}"
        bad := bad + 1
    IO.println s!"model self-check: {selfCases.length - bad}/{selfCases.length} cases as expected"
    IO.println "theorems: checked by `lake build` (see NonosFormal/Check.lean for the axiom audit)"
    return (if bad = 0 then 0 else 1)
  | _ =>
    IO.eprintln "usage: check        run the built-in cases\n       check diff   read cases on stdin"
    return 2
