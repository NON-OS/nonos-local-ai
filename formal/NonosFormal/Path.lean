/-
  Path policy of the agent tools.

  A path is a list of components below "/". The raw input string is split on
  "/", then `normalize` folds over the pieces: "" and "." are dropped, ".."
  removes the last component (and does nothing at "/", as POSIX does), any
  other piece is appended.

  Symlink resolution is not modeled concretely. `pathAllowed` takes a
  function `resolve : Path → Path` standing for realpath, and every theorem
  below holds for every such function. The policy is checked on what
  `resolve` returns, so the theorems need no assumption on it; the one place
  normal form matters (`normalize_idem`, `normalizeFrom_of_normalized`) states
  it as a hypothesis.
-/

namespace Nonos.Path

abbrev Comp := String
abbrev Path := List Comp

/-! ## Splitting a raw string -/

/-- Split a character list on '/', keeping empty pieces (they are dropped later). -/
def splitChars : List Char → List (List Char)
  | [] => [[]]
  | c :: cs =>
    match splitChars cs with
    | [] => [[]]  -- unreachable, splitChars never returns []
    | p :: ps => if c = '/' then [] :: p :: ps else (c :: p) :: ps

def rawComps (s : String) : List Comp := (splitChars s.toList).map String.ofList

def isAbsolute (s : String) : Bool :=
  match s.toList with
  | '/' :: _ => true
  | _ => false

/-! ## Normalization -/

def step (acc : Path) (c : Comp) : Path :=
  if c = "" ∨ c = "." then acc
  else if c = ".." then acc.dropLast
  else acc ++ [c]

def normalizeFrom (acc : Path) (cs : List Comp) : Path := cs.foldl step acc

def normalize (cs : List Comp) : Path := normalizeFrom [] cs

/-- The path an input names, before symlinks are resolved: an absolute input
    stands alone, a relative one is joined onto the root. -/
def join (root : Path) (input : String) : Path :=
  if isAbsolute input then normalize (rawComps input)
  else normalizeFrom root (rawComps input)

def Normalized (p : Path) : Prop := ∀ c ∈ p, c ≠ "" ∧ c ≠ "." ∧ c ≠ ".."

/-- Number of ".." pieces in a raw component list. -/
def ups (cs : List Comp) : Nat := cs.countP (· = "..")

/-! ## The policy -/

/-- Fixed facts about the machine.
    `protectedRel`: protected locations, relative to home (FORBIDDEN_PATHS).
    `rootBansRel`: extra folders a project root may not be, be inside, or
      contain (project_folder adds ~/Library and ~/local-ai/models).
    `fold`: how components are compared for the protected and key-file checks.
      The code lowercases (APFS is case-insensitive by default); the theorems
      hold for every `fold`, including `id`. -/
structure Policy where
  home : Path
  protectedRel : List Path
  rootBansRel : List Path := []
  fold : Comp → Comp := id

def Policy.protectedAbs (P : Policy) : List Path := P.protectedRel.map (P.home ++ ·)
def Policy.rootBansAbs (P : Policy) : List Path := P.rootBansRel.map (P.home ++ ·)

/-- The protected locations named in the contract. -/
def specProtected : List Path :=
  [[".ssh"], [".gnupg"], ["Library", "Keychains"], [".aws"], [".config", "gh"]]

def charsEndWith (s suf : List Char) : Bool := suf.reverse.isPrefixOf s.reverse

def secretName (c : Comp) : Bool :=
  [".key", ".pem", ".seed"].any (fun suf => charsEndWith c.toList suf.toList)

/-- Component-wise prefix as a boolean. -/
def isPrefixB (a b : Path) : Bool := a.isPrefixOf b

/-- The raw input split on both '/' and '\\', as the code does for its ".."
    and key-name checks. -/
def splitNames : List Char → List (List Char)
  | [] => [[]]
  | c :: cs =>
    match splitNames cs with
    | [] => [[]]
    | p :: ps => if c = '/' ∨ c = '\\' then [] :: p :: ps else (c :: p) :: ps

def rawNames (s : String) : List Comp := (splitNames s.toList).map String.ofList

def hasNul (s : String) : Bool := s.toList.contains (Char.ofNat 0)

/-- The model of `path_allowed(root, path)`. `root` is the resolved root,
    `resolve` is what realpath does to the joined path. -/
def pathAllowed (P : Policy) (resolve : Path → Path) (root : Path) (input : String) : Bool :=
  let r := resolve (join root input)
  !hasNul input
    && !(rawComps input).contains ".."
    && !(rawNames input).contains ".."
    && isPrefixB root r
    && P.protectedAbs.all (fun q => !isPrefixB (q.map P.fold) (r.map P.fold))
    && !((r.drop root.length) ++ rawNames input).any (fun n => secretName (P.fold n))

/-- The root rule of `project_folder`: strictly inside home, and not equal
    to, inside, or containing a protected or banned folder. -/
def rootOk (P : Policy) (root : Path) : Bool :=
  isPrefixB P.home root && root != P.home
    && (P.protectedAbs ++ P.rootBansAbs).all (fun b => !isPrefixB b root && !isPrefixB root b)

/-- The whole policy: a root that `project_folder` accepts, and a path that
    `path_allowed` accepts under it. -/
def allowed (P : Policy) (resolve : Path → Path) (root : Path) (input : String) : Bool :=
  rootOk P root && pathAllowed P resolve root input

/-! ## Basic lemmas -/

theorem isPrefixB_iff {a b : Path} : isPrefixB a b = true ↔ a <+: b :=
  List.isPrefixOf_iff_prefix

theorem prefix_dropLast {p l : Path} (h : p <+: l) (hl : p.length < l.length) :
    p <+: l.dropLast := by
  obtain ⟨t, rfl⟩ := h
  have ht : t ≠ [] := by
    intro e; subst e; simp at hl
  rw [List.dropLast_append_of_ne_nil ht]
  exact List.prefix_append _ _

theorem normalizeFrom_cons (acc : Path) (c : Comp) (cs : List Comp) :
    normalizeFrom acc (c :: cs) = normalizeFrom (step acc c) cs := rfl

/-! ## Normal form -/

theorem step_normalized {acc : Path} (h : Normalized acc) (c : Comp) :
    Normalized (step acc c) := by
  unfold step
  by_cases h1 : c = "" ∨ c = "."
  · simp only [h1, ite_true]; exact h
  · simp only [h1, ite_false]
    by_cases h2 : c = ".."
    · simp only [h2, ite_true]
      intro x hx
      exact h x (List.dropLast_subset _ hx)
    · simp only [h2, ite_false]
      intro x hx
      rcases List.mem_append.mp hx with hx | hx
      · exact h x hx
      · have : x = c := by simpa using hx
        subst this
        refine ⟨?_, ?_, h2⟩
        · intro e; exact h1 (Or.inl e)
        · intro e; exact h1 (Or.inr e)

theorem normalizeFrom_normalized :
    ∀ (cs : List Comp) {acc : Path}, Normalized acc → Normalized (normalizeFrom acc cs)
  | [], _, h => h
  | c :: cs, _, h => normalizeFrom_normalized cs (step_normalized h c)

/-- The output of `normalize` never contains "", "." or "..". -/
theorem normalize_normalized (cs : List Comp) : Normalized (normalize cs) :=
  normalizeFrom_normalized cs (by intro c hc; simp at hc)

theorem step_of_normalized {c : Comp} (h : c ≠ "" ∧ c ≠ "." ∧ c ≠ "..") (acc : Path) :
    step acc c = acc ++ [c] := by
  unfold step
  have h1 : ¬ (c = "" ∨ c = ".") := by
    intro e; rcases e with e | e
    · exact h.1 e
    · exact h.2.1 e
  simp [h1, h.2.2]

theorem normalizeFrom_of_normalized :
    ∀ (cs : List Comp) (acc : Path), Normalized cs → normalizeFrom acc cs = acc ++ cs
  | [], acc, _ => by simp [normalizeFrom]
  | c :: cs, acc, h => by
    rw [normalizeFrom_cons, step_of_normalized (h c (by simp))]
    rw [normalizeFrom_of_normalized cs (acc ++ [c]) (fun x hx => h x (by simp [hx]))]
    simp

/-- Normalizing a normalized path changes nothing, so `normalize` is idempotent. -/
theorem normalize_idem (cs : List Comp) : normalize (normalize cs) = normalize cs := by
  show normalizeFrom [] (normalize cs) = normalize cs
  rw [normalizeFrom_of_normalized _ [] (normalize_normalized cs)]
  rfl

/-! ## How far ".." can climb -/

/-- The core lemma. If `p` is a prefix of the current position and there are
    at most `acc.length - p.length` ".." pieces left, the walk ends below `p`.
    Each ".." removes at most one component, and nothing else removes any. -/
theorem stays_below :
    ∀ (cs : List Comp) {p acc : Path},
      p <+: acc → p.length + ups cs ≤ acc.length → p <+: normalizeFrom acc cs
  | [], _, _, h, _ => h
  | c :: cs, p, acc, h, hl => by
    rw [normalizeFrom_cons]
    unfold step
    by_cases h1 : c = "" ∨ c = "."
    · simp only [h1, ite_true]
      apply stays_below cs h
      have : ups (c :: cs) = ups cs := by
        rcases h1 with e | e <;> simp [ups, e]
      omega
    · simp only [h1, ite_false]
      by_cases h2 : c = ".."
      · simp only [h2, ite_true]
        have hu : ups (c :: cs) = ups cs + 1 := by simp [ups, h2]
        apply stays_below cs (prefix_dropLast h (by omega))
        simp only [List.length_dropLast]
        omega
      · simp only [h2, ite_false]
        have hu : ups (c :: cs) = ups cs := by simp [ups, h2]
        apply stays_below cs (h.trans (List.prefix_append _ _))
        simp only [List.length_append, List.length_singleton]
        omega

/-- A relative input with no ".." never leaves the folder it is joined onto. -/
theorem no_dotdot_stays_inside (root : Path) (cs : List Comp) (h : ups cs = 0) :
    root <+: normalizeFrom root cs :=
  stays_below cs (List.prefix_refl root) (by omega)

/-- With k pieces "..", the walk can climb at most k levels: it always stays
    below the root with its last k components removed. -/
theorem climb_bounded (root : Path) (cs : List Comp) :
    root.take (root.length - ups cs) <+: normalizeFrom root cs := by
  by_cases hk : ups cs ≤ root.length
  · apply stays_below cs (List.take_prefix _ _)
    simp only [List.length_take]
    omega
  · have : root.length - ups cs = 0 := by omega
    rw [this, List.take_zero]
    exact List.nil_prefix

/-! ## Main path theorems -/

/-- Unpacking `pathAllowed` into its six facts. -/
theorem pathAllowed_spec {P : Policy} {resolve : Path → Path} {root : Path} {input : String}
    (h : pathAllowed P resolve root input = true) :
    hasNul input = false
    ∧ ".." ∉ rawComps input
    ∧ ".." ∉ rawNames input
    ∧ root <+: resolve (join root input)
    ∧ (∀ q ∈ P.protectedAbs,
        ¬ q.map P.fold <+: (resolve (join root input)).map P.fold)
    ∧ (∀ n ∈ (resolve (join root input)).drop root.length ++ rawNames input,
        secretName (P.fold n) = false) := by
  simp only [pathAllowed, Bool.and_eq_true, Bool.not_eq_true', List.all_eq_true,
    List.any_eq_false] at h
  obtain ⟨⟨⟨⟨⟨h1, h2⟩, h3⟩, h4⟩, h5⟩, h6⟩ := h
  refine ⟨h1, ?_, ?_, isPrefixB_iff.mp h4, ?_, ?_⟩
  · simpa using h2
  · simpa using h3
  · intro q hq hp
    have := h5 q hq
    rw [isPrefixB_iff.mpr hp] at this
    exact Bool.noConfusion this
  · intro n hn
    have := h6 n hn
    simpa using this

/-- (a) An allowed path resolves to a location with the root as a
    component prefix, whatever the symlinks resolve to. -/
theorem allowed_inside_root {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (h : pathAllowed P resolve root input = true) :
    root <+: resolve (join root input) :=
  (pathAllowed_spec h).2.2.2.1

/-- With a root that `project_folder` accepts, an allowed path is inside
    home, and the root is not home itself. -/
theorem allowed_inside_home {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (h : allowed P resolve root input = true) :
    P.home <+: resolve (join root input) ∧ root ≠ P.home := by
  simp only [allowed, rootOk, Bool.and_eq_true, bne_iff_ne] at h
  exact ⟨(isPrefixB_iff.mp h.1.1.1).trans (allowed_inside_root h.2), h.1.1.2⟩

/-- (b) No allowed path has a protected location as a component prefix,
    compared after folding case. -/
theorem allowed_not_protected_folded {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (h : pathAllowed P resolve root input = true) :
    ∀ q ∈ P.protectedAbs, ¬ q.map P.fold <+: (resolve (join root input)).map P.fold :=
  (pathAllowed_spec h).2.2.2.2.1

/-- (b) And so, in particular, not as an exact component prefix either. -/
theorem allowed_not_protected {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (h : pathAllowed P resolve root input = true) :
    ∀ q ∈ P.protectedAbs, ¬ q <+: resolve (join root input) :=
  fun q hq hp => allowed_not_protected_folded h q hq (hp.map P.fold)

/-- No component below the root, the file name included, ends in .key,
    .pem or .seed (after folding case). -/
theorem allowed_not_secret {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (h : pathAllowed P resolve root input = true) :
    ∀ n ∈ (resolve (join root input)).drop root.length, secretName (P.fold n) = false :=
  fun n hn => (pathAllowed_spec h).2.2.2.2.2 n (List.mem_append_left _ hn)

/-- The file name in particular: if the resolved path is below the root,
    its last component is not a key file. -/
theorem allowed_file_name_not_secret {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (h : pathAllowed P resolve root input = true) {n : Comp}
    (hlast : (resolve (join root input)).getLast? = some n)
    (hlen : root.length < (resolve (join root input)).length) :
    secretName (P.fold n) = false := by
  apply allowed_not_secret h
  generalize resolve (join root input) = r at hlast hlen
  rw [List.getLast?_eq_getElem?] at hlast
  have hr : r.length - 1 < r.length := by omega
  rw [List.getElem?_eq_getElem hr] at hlast
  cases hlast
  rw [List.mem_drop_iff_getElem]
  exact ⟨r.length - 1 - root.length, by omega, by congr 1; omega⟩

/-- (c) ".." cannot climb above the root. An allowed relative input never
    leaves the root lexically: the code refuses every ".." outright, and a
    walk with no ".." only goes down. So an escape can only come from a
    symlink, which is the realpath step's job, and (a) covers that. -/
theorem dotdot_cannot_escape {P : Policy} {resolve : Path → Path} {root : Path}
    {input : String} (hrel : isAbsolute input = false)
    (h : pathAllowed P resolve root input = true) :
    root <+: join root input := by
  have hn := (pathAllowed_spec h).2.1
  have hu : ups (rawComps input) = 0 := by
    unfold ups
    rw [List.countP_eq_zero]
    intro c hc e
    have : c = ".." := by simpa using e
    exact hn (this ▸ hc)
  simpa [join, hrel] using no_dotdot_stays_inside root (rawComps input) hu

/-- (c) The statement from the brief, with symlinks out of the picture
    (`resolve = id`): for every relative input, if normalize (root ++ input)
    is allowed then it has the root as a prefix. -/
theorem dotdot_relative_allowed_prefix {P : Policy} {root : Path} {input : String}
    (hrel : isAbsolute input = false)
    (h : pathAllowed P id root input = true) :
    root <+: normalizeFrom root (rawComps input) := by
  simpa [join, hrel] using allowed_inside_root h

/-- (c, without the ".." refusal) Even a policy that let ".." through would
    only ever reach the root, something below it, or an ancestor at most
    `ups` levels up: the walk never steps sideways out of the root without
    first climbing through one of its ancestors. -/
theorem dotdot_climbs_only_through_ancestors (root : Path) (input : String)
    (hrel : isAbsolute input = false) :
    root.take (root.length - ups (rawComps input)) <+: join root input := by
  simpa [join, hrel] using climb_bounded root (rawComps input)

/-! ## (d) The string-prefix trick -/

/-- The naive check a string-prefix implementation would make. -/
def stringPrefix (a b : String) : Bool := a.toList.isPrefixOf b.toList

/-- "/a/bc" starts with "/a/b" as a string, but ["a","bc"] does not have
    ["a","b"] as a component prefix. -/
theorem string_prefix_trick :
    stringPrefix "/a/b" "/a/bc" = true ∧ isPrefixB ["a", "b"] ["a", "bc"] = false := by
  decide

def demo : Policy := { home := ["h"], protectedRel := specProtected }

/-- The same trick against the full policy: with home /h and root /h/a/b,
    the sibling /h/a/bc/x is refused. -/
theorem string_prefix_trick_refused :
    allowed demo id ["h", "a", "b"] "/h/a/bc/x" = false := by
  decide

/-- Sanity: the real child /h/a/b/x is accepted, so the refusal above is
    not vacuous. -/
theorem real_child_accepted :
    allowed demo id ["h", "a", "b"] "/h/a/b/x" = true := by
  decide

end Nonos.Path
