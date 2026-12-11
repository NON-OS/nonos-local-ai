/-
  Approval and taint for agent jobs.

  A job is a list of tool calls. The job starts untainted. The decision for
  call number j uses the taint left by calls 0 .. j-1, the same order as the
  server loop: decide, run the tool, then update taint.

  After a call, taint becomes `taint || (ran && (isTainting tool || flagged))`.
  `ran` is false when the user refused the call (the loop skips the taint
  update then). `flagged` stands for the code's second taint source, an
  instruction-like phrase found in the tool output; the model does not look
  inside outputs, it takes the flag as given.
-/

namespace Nonos.Approval

inductive Tool where
  | tree | search | read_file | edit_file | write_file | run | web_fetch
  | other (name : String)
  deriving DecidableEq, Repr

def Tool.ofString : String → Tool
  | "tree" => .tree
  | "search" => .search
  | "read_file" => .read_file
  | "edit_file" => .edit_file
  | "write_file" => .write_file
  | "run" => .run
  | "web_fetch" => .web_fetch
  | s => .other s

/-- NEEDS_APPROVAL = {run, write_file, edit_file, web_fetch} -/
def inNeedsApproval : Tool → Bool
  | .run | .write_file | .edit_file | .web_fetch => true
  | _ => false

/-- MUTATING = {run, write_file, edit_file} -/
def mutating : Tool → Bool
  | .run | .write_file | .edit_file => true
  | _ => false

def isTainting : Tool → Bool
  | .web_fetch => true
  | _ => false

def readOnly : Tool → Bool
  | .tree | .search | .read_file => true
  | _ => false

/-- needs_approval(tool, auto, tainted) -/
def needsApproval (t : Tool) (auto tainted : Bool) : Bool :=
  inNeedsApproval t && (!auto || (tainted && mutating t))

structure Call where
  tool : Tool
  ran : Bool := true
  flagged : Bool := false
  deriving DecidableEq, Repr

/-- Does this call taint the job? -/
def Call.taints (c : Call) : Bool := c.ran && (isTainting c.tool || c.flagged)

def taintStep (taint : Bool) (c : Call) : Bool := taint || c.taints

/-- Taint after running the calls `cs`, starting from `t0`. -/
def taintAfter (t0 : Bool) (cs : List Call) : Bool := cs.foldl taintStep t0

/-- The approval decision of each call in a job. -/
def decisions (auto : Bool) : Bool → List Call → List Bool
  | _, [] => []
  | t, c :: cs => needsApproval c.tool auto t :: decisions auto (taintStep t c) cs

/-! ## Taint is monotone -/

theorem taintAfter_true : ∀ (cs : List Call), taintAfter true cs = true
  | [] => rfl
  | _ :: cs => by simp [taintAfter, taintStep]; exact taintAfter_true cs

theorem taintAfter_append (t : Bool) (xs ys : List Call) :
    taintAfter t (xs ++ ys) = taintAfter (taintAfter t xs) ys := by
  simp [taintAfter, List.foldl_append]

/-- Taint is never cleared: extending a tainted trace keeps it tainted. -/
theorem taint_monotone {t : Bool} {xs : List Call} (h : taintAfter t xs = true)
    (ys : List Call) : taintAfter t (xs ++ ys) = true := by
  rw [taintAfter_append, h]; exact taintAfter_true ys

/-- A web_fetch that ran taints the job. -/
theorem web_fetch_taints (flagged : Bool) : (Call.mk .web_fetch true flagged).taints = true := rfl

/-- Any tainting call in a trace leaves the trace tainted. -/
theorem taint_of_mem : ∀ {t : Bool} {xs : List Call} {c : Call},
    c ∈ xs → c.taints = true → taintAfter t xs = true
  | t, x :: xs, c, hm, hc => by
    rcases List.mem_cons.mp hm with e | hm
    · subst e
      show taintAfter (taintStep t c) xs = true
      simp only [taintStep, hc, Bool.or_true]
      exact taintAfter_true xs
    · exact taint_of_mem (t := taintStep t x) hm hc

/-- Taint as a function of position: if the trace is tainted after its first
    i calls, it is tainted after its first j calls for every j ≥ i. -/
theorem taint_monotone_index {t : Bool} {cs : List Call} {i j : Nat} (hij : i ≤ j)
    (h : taintAfter t (cs.take i) = true) : taintAfter t (cs.take j) = true := by
  have e1 : (cs.take j).take i = cs.take i := by
    rw [List.take_take, Nat.min_eq_left hij]
  have : cs.take j = cs.take i ++ (cs.take j).drop i := by
    conv => lhs; rw [← List.take_append_drop i (cs.take j)]
    rw [e1]
  rw [this]; exact taint_monotone h _

/-! ## Decisions along a trace -/

theorem decisions_length (auto t : Bool) :
    ∀ cs : List Call, (decisions auto t cs).length = cs.length
  | [] => rfl
  | _ :: cs => by simp [decisions, decisions_length auto _ cs]

theorem decisions_get (auto : Bool) :
    ∀ (t : Bool) (cs : List Call) (j : Nat) (hj : j < cs.length),
      (decisions auto t cs)[j]'(by rw [decisions_length]; exact hj)
        = needsApproval cs[j].tool auto (taintAfter t (cs.take j))
  | t, c :: cs, 0, _ => rfl
  | t, c :: cs, j + 1, hj => by
    simp only [decisions, List.getElem_cons_succ, List.take_succ_cons]
    exact decisions_get auto (taintStep t c) cs j (by simpa using hj)

/-! ## Main approval theorems -/

/-- Once tainted, every mutating call requires approval, auto or not. -/
theorem tainted_mutating_needs_approval {c : Tool} (hm : mutating c = true)
    (auto : Bool) : needsApproval c auto true = true := by
  cases c <;> simp_all [needsApproval, mutating, inNeedsApproval]

/-- Trace form: after any tainting call at position i, every mutating call at
    a later position j needs approval, whatever auto is. -/
theorem after_taint_mutating_needs_approval (auto : Bool) (cs : List Call)
    {i j : Nat} (hi : i < j) (hj : j < cs.length)
    (htaint : (cs[i]'(by omega)).taints = true) (hmut : mutating cs[j].tool = true) :
    (decisions auto false cs)[j]'(by rw [decisions_length]; exact hj) = true := by
  rw [decisions_get]
  have hmem : cs[i]'(by omega) ∈ cs.take j := by
    rw [List.mem_iff_getElem]
    exact ⟨i, by simp; omega, by simp⟩
  rw [taint_of_mem hmem htaint]
  exact tainted_mutating_needs_approval hmut auto

/-- Append form: a tainted prefix forces approval of every later mutating call. -/
theorem tainted_prefix_forces_approval {pre mid : List Call} {c : Tool}
    (h : taintAfter false pre = true) (hm : mutating c = true) (auto : Bool) :
    needsApproval c auto (taintAfter false (pre ++ mid)) = true := by
  rw [taint_monotone h mid]
  exact tainted_mutating_needs_approval hm auto

/-- With auto off, every call in NEEDS_APPROVAL requires approval. -/
theorem manual_mode_needs_approval {c : Tool} (h : inNeedsApproval c = true)
    (tainted : Bool) : needsApproval c false tainted = true := by
  simp [needsApproval, h]

/-- Read-only tools never require approval. -/
theorem readonly_never_needs_approval {c : Tool} (h : readOnly c = true)
    (auto tainted : Bool) : needsApproval c auto tainted = false := by
  cases c <;> simp_all [needsApproval, readOnly, inNeedsApproval]

/-- And the three read-only tools are exactly tree, search, read_file. -/
theorem readonly_tools :
    readOnly .tree = true ∧ readOnly .search = true ∧ readOnly .read_file = true := by
  decide

/-- Unknown tool names never require approval (they are refused elsewhere). -/
theorem other_never_needs_approval (s : String) (auto tainted : Bool) :
    needsApproval (.other s) auto tainted = false := rfl

/-- What auto mode does skip, stated so it is visible: with auto on and no
    taint, nothing requires approval, and web_fetch itself never does. -/
theorem auto_untainted_no_approval (c : Tool) : needsApproval c true false = false := by
  cases c <;> rfl

theorem auto_web_fetch_no_approval (tainted : Bool) :
    needsApproval .web_fetch true tainted = false := by
  cases tainted <;> rfl

/-- Tool.ofString sends each named tool to its constructor. -/
theorem ofString_names :
    Tool.ofString "run" = .run ∧ Tool.ofString "write_file" = .write_file ∧
    Tool.ofString "edit_file" = .edit_file ∧ Tool.ofString "web_fetch" = .web_fetch := by
  decide

end Nonos.Approval
