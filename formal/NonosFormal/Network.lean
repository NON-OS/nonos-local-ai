/-
  Network policy for sandboxed agent commands.

  A destination is an IPv4 address and a port. Under net = "off" nothing is
  allowed. Under net = "tor" only the local Tor SOCKS port 127.0.0.1:9050 is
  allowed. Host names are not destinations in this model: a name has to be
  resolved first, and the policy refuses anything that is not given as an
  address (see the README for what this leaves to the seatbelt profile).
-/

namespace Nonos.Network

inductive NetMode where
  | off | tor
  deriving DecidableEq, Repr

def NetMode.ofString : String → Option NetMode
  | "off" => some .off
  | "tor" => some .tor
  | _ => none

structure Dest where
  a : Nat
  b : Nat
  c : Nat
  d : Nat
  port : Nat
  deriving DecidableEq, Repr

def torDest : Dest := ⟨127, 0, 0, 1, 9050⟩

/-- The allowed set, as an explicit list. -/
def allowedSet : NetMode → List Dest
  | .off => []
  | .tor => [torDest]

def netAllowed (m : NetMode) (d : Dest) : Bool := (allowedSet m).contains d

/-- Loopback is 127.0.0.0/8. -/
def isLoopback (d : Dest) : Bool := d.a == 127

/-- Under "off" the allowed set is empty. -/
theorem off_empty : allowedSet .off = [] := rfl

theorem off_denies_all (d : Dest) : netAllowed .off d = false := rfl

/-- Under "tor" the allowed set is exactly the one Tor destination. -/
theorem tor_singleton : allowedSet .tor = [torDest] := rfl

theorem tor_allows_iff (d : Dest) : netAllowed .tor d = true ↔ d = torDest := by
  simp [netAllowed, allowedSet]

/-- No mode ever allows a destination that is not loopback. -/
theorem allowed_is_loopback {m : NetMode} {d : Dest} (h : netAllowed m d = true) :
    isLoopback d = true := by
  cases m with
  | off => exact absurd h (by simp [off_denies_all])
  | tor =>
    rw [(tor_allows_iff d).mp h]; rfl

theorem non_loopback_never_allowed (m : NetMode) (d : Dest) (h : isLoopback d = false) :
    netAllowed m d = false := by
  cases hn : netAllowed m d
  · rfl
  · rw [allowed_is_loopback hn] at h; exact h

/-- Not even other loopback ports: under "tor", 127.0.0.1 with a port other
    than 9050 is refused. -/
theorem tor_only_9050 (p : Nat) (hp : p ≠ 9050) :
    netAllowed .tor ⟨127, 0, 0, 1, p⟩ = false := by
  cases h : netAllowed .tor ⟨127, 0, 0, 1, p⟩
  · rfl
  · have := (tor_allows_iff _).mp h
    simp [torDest] at this
    exact absurd this hp

end Nonos.Network
