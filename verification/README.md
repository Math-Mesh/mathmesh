# Trusted Lean / Mathlib smoke suite

This suite compiles the exact four training statements in `training.json`. It is a development test of actual Lean and the axiom acceptance parser. It does not accept user-submitted code or establish Docker isolation.

Pins: Lean `leanprover/lean4:v4.19.0`; Mathlib `c44e0c8ee63ca166450922a373c7409c5d26b00b` (release `v4.19.0`). Mathlib's committed `lake-manifest.json` pins its transitive Lean packages. The suite checks the checkout revision and compiler toolchain before compiling. It also tests an invalid proof and an admitted theorem; both must be refused acceptance.

Install Lean through the [official instructions](https://lean-lang.org/install/manual/). In a separate working directory:

```sh
git clone --depth 1 --branch v4.19.0 https://github.com/leanprover-community/mathlib4.git mathlib
cd mathlib
lake exe cache get
```

From the MathMesh root:

```sh
python3 scripts/lean_smoke.py --mathlib-dir /absolute/path/to/mathlib --report /absolute/path/to/lean-smoke.json
```

On the qualification Mac, the compiled cache helper failed at launch due to the system linker. Running `lake env lean --run Cache/Main.lean get` inside the Mathlib checkout retrieved the same official cache successfully; actual proof compilation then passed. Linux CI uses the normal cache command.

Linux CI also builds the pinned operator image and runs `scripts/worker_smoke.py` using its inspected image ID. All four valid and two negative controls pass through the actual Docker checker. This verifies trusted fixtures, not hostile public-worker isolation.

The JSON records exact statements' generated-source hashes, compiler version, revision, exit codes and diagnostics. Accepted fixtures are known training results; they are not new discoveries. [Verification policy](../docs/VERIFICATION.md) describes the production limits.
