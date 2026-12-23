/- Repository-controlled instrumentation. Append only to trusted training fixtures.
   Direct constants in the checked theorem type and proof value, not a transitive graph.
   Never append this to unreviewed external Lean source. -/
open Lean Elab Command in
run_cmd do
  let env ← getEnv
  match env.checked.get.find? `mesh_target with
  | some (.thmInfo info) =>
    logInfo "MATHMESH_DEP_BEGIN"
    for name in info.type.getUsedConstants do
      logInfo m!"MATHMESH_TYPE_DEP {name}"
    for name in info.value.getUsedConstants do
      logInfo m!"MATHMESH_PROOF_DEP {name}"
    logInfo "MATHMESH_DEP_END"
  | _ => throwError "Expected a checked training theorem"
