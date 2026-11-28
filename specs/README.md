# RedWar formal specifications

This folder contains a Lean 4 model of selected normative RedWar rules.

## Verification boundary

A successful `lake build` establishes that the Lean declarations and proofs
type-check under the pinned Lean toolchain. It does **not** establish that the
Python or C++ game engines implement the same behavior.

The current model is an independent specification and formal oracle. Runtime
conformance must be demonstrated separately, initially through differential and
property-based tests that compare engine behavior against the model on the same
inputs. Any later claim that production code is formally verified requires an
explicit refinement relation between that implementation and this specification.

## Runtime differential oracle

`RedWarOracle.lean` exposes a small executable built as
`.lake/build/bin/redwar-oracle`. It returns results from the formal model for
the following contracts:

- whether a unit with a given stun timer can act;
- whether two teams are opponents;
- whether an actor belongs to the active team;
- whether a hit stuns or eliminates a defender based on the existing stun timer.

`tests/test_lean_runtime_conformance.py` compares those outputs with the actual
Python engine: `Piece.can_act`, `Piece.is_enemy`, action generation via
`legal_actions`, and the `GameState.make_action(STUN)` transition.

The normal `test_suite.yml` workflow builds the executable and sets
`REDWAR_REQUIRE_LEAN_ORACLE=1`, so CI fails rather than silently skipping the
differential checks when the binary is missing. Developers running pytest
without building Lean may see these tests skipped locally.

This is an initial conformance slice, not a proof of full engine refinement.
It deliberately compares only rules whose engine semantics are currently
unambiguous. More complex areas (spells, tile effects, terminal outcomes,
draft validation and cross-language C++ behavior) need their own explicit
contracts before being connected to this oracle.

## Current modeled contracts

- team opposition is involutive;
- board positions are dimension-parametric and in-bounds by construction;
- only the active team may act;
- friendly pieces cannot be attack targets;
- stunned pieces cannot act;
- a second hit against an already stunned defender eliminates it;
- draft validity uses a configurable budget;
- a single game is win/loss only, while a two-game color-swapped pair has
  victory/draw/defeat outcomes; one win and one loss is a paired draw.

The model is deliberately small and dependency-free. New theorems should be
added for approved product rules, not to duplicate implementation details.
