/-
  Axiom audit. `lake build` fails if any main theorem depends on an axiom
  other than the three in Lean core (propext, Quot.sound, Classical.choice),
  so a `sorry` (which shows up as the axiom sorryAx) or a `native_decide`
  (Lean.ofReduceBool) anywhere below them breaks the build.
-/
import Lean
import NonosFormal.Path
import NonosFormal.Approval
import NonosFormal.Network

open Lean Elab Command

elab "#assert_core_axioms " id:ident : command => do
  let n ← liftCoreM <| realizeGlobalConstNoOverloadWithInfo id
  let axs ← liftCoreM <| collectAxioms n
  let core := [``propext, ``Quot.sound, ``Classical.choice]
  for a in axs do
    unless core.contains a do
      throwError m!"{n} depends on the non-core axiom {a}"

open Nonos.Path Nonos.Approval Nonos.Network

-- Paths
#assert_core_axioms Nonos.Path.pathAllowed_spec
#assert_core_axioms Nonos.Path.allowed_inside_root
#assert_core_axioms Nonos.Path.allowed_not_protected_folded
#assert_core_axioms Nonos.Path.allowed_file_name_not_secret
#assert_core_axioms Nonos.Path.dotdot_relative_allowed_prefix
#assert_core_axioms Nonos.Path.allowed_inside_home
#assert_core_axioms Nonos.Path.allowed_not_protected
#assert_core_axioms Nonos.Path.allowed_not_secret
#assert_core_axioms Nonos.Path.dotdot_cannot_escape
#assert_core_axioms Nonos.Path.dotdot_climbs_only_through_ancestors
#assert_core_axioms Nonos.Path.no_dotdot_stays_inside
#assert_core_axioms Nonos.Path.climb_bounded
#assert_core_axioms Nonos.Path.normalize_normalized
#assert_core_axioms Nonos.Path.normalize_idem
#assert_core_axioms Nonos.Path.string_prefix_trick
#assert_core_axioms Nonos.Path.string_prefix_trick_refused
#assert_core_axioms Nonos.Path.real_child_accepted
-- Approval and taint
#assert_core_axioms Nonos.Approval.taint_monotone
#assert_core_axioms Nonos.Approval.web_fetch_taints
#assert_core_axioms Nonos.Approval.taint_monotone_index
#assert_core_axioms Nonos.Approval.tainted_mutating_needs_approval
#assert_core_axioms Nonos.Approval.after_taint_mutating_needs_approval
#assert_core_axioms Nonos.Approval.tainted_prefix_forces_approval
#assert_core_axioms Nonos.Approval.manual_mode_needs_approval
#assert_core_axioms Nonos.Approval.readonly_never_needs_approval
#assert_core_axioms Nonos.Approval.auto_untainted_no_approval
#assert_core_axioms Nonos.Approval.auto_web_fetch_no_approval
-- Network
#assert_core_axioms Nonos.Network.off_empty
#assert_core_axioms Nonos.Network.off_denies_all
#assert_core_axioms Nonos.Network.tor_singleton
#assert_core_axioms Nonos.Network.tor_allows_iff
#assert_core_axioms Nonos.Network.allowed_is_loopback
#assert_core_axioms Nonos.Network.non_loopback_never_allowed
#assert_core_axioms Nonos.Network.tor_only_9050

-- The plain listing, for a reader who wants to see it.
#print axioms Nonos.Path.allowed_inside_root
#print axioms Nonos.Path.allowed_not_protected
#print axioms Nonos.Path.dotdot_cannot_escape
#print axioms Nonos.Path.string_prefix_trick_refused
#print axioms Nonos.Approval.after_taint_mutating_needs_approval
#print axioms Nonos.Approval.manual_mode_needs_approval
#print axioms Nonos.Approval.taint_monotone_index
#print axioms Nonos.Approval.readonly_never_needs_approval
#print axioms Nonos.Network.tor_allows_iff
#print axioms Nonos.Network.allowed_is_loopback
