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
