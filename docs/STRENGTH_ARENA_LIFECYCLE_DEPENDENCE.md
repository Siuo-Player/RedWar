# RedWar — Arena lifecycle dependence audit

**Original observation:** 2026-08-30  
**Latest review:** 2026-11-28  
**Evidence class:** instrument diagnostic / methodological evidence  
**Governing methodology issue:** [#617](https://github.com/Siuo-Player/RedWar/issues/617)

## Confirmed execution architecture

The canonical Arena uses persistent `CppEngineBot` objects. Each bridge keeps its C++ subprocess alive between games. The native search has process-global search state, including the transposition table (TT). History and killer structures are reset at the start of every search, while the TT is not.

The promotion collector, `tools/analytics/promotion_arena.py`, creates a challenger and baseline bot pair once per stage and reuses them across all games in that stage. It does not send `clearhash` between games. This is a **per-stage process lifecycle with persistent TT inside each stage**, not a fresh-process-per-game experiment.

Therefore colour-inverted games in one pair and adjacent pairs are not guaranteed to be independent execution contexts. Pairing controls opening and challenger colour; it does not remove process-state dependence.

## Existing diagnostics

Two separate instruments already exist:

- `arena_lifecycle_diagnostic.py`: persistent engine processes across the entire run versus fresh processes for every game. This tests overall process-lifecycle sensitivity, but cannot attribute the cause solely to TT.
- `arena_lifecycle_tt_isolation_diagnostic.py`: persistent processes with `clearhash` after every game versus fresh processes for every game. This isolates TT clearing from broader process-restart effects more closely.

The repository's historical evidence ledger and issue #617 record that the tested diagnostic protocol found process-global TT persistence sufficient to reproduce the earlier persistent-vs-fresh A/A divergence. That is a warning that lifecycle matters; it does not prove TT is the only causal mechanism, and it is not a calibrated population estimate.

## New factorial diagnostic

`arena_lifecycle_matrix_diagnostic.py` compares four policies on an identical opening and colour schedule:

| Mode | Process lifetime | TT reset between games | What it isolates |
|---|---|---|---|
| `fresh_per_game` | new process pair per game | implicit on process start | reference condition |
| `persistent_clearhash_per_game` | one pair for the run | explicit `clearhash` after each game | non-TT process state |
| `persistent_per_stage` | new pair at each stage boundary | no reset within a stage | current promotion-collector lifecycle |
| `persistent_entire_run` | one pair for the entire run | no reset | maximum process/TT carry-over |

The mode execution order is randomized from a recorded seed to reduce fixed-order bias. Stage boundaries must fall between complete colour-inverted pairs. Every pair receives its own unique opening seed (no seed reuse across pairs), and the output records each pair's stage identity. Raw per-game records, action-trace digests, mode order, process policy, and matched comparisons against the fresh-per-game reference are preserved.

The diagnostic is manual and produces **observational evidence only**. It does not feed the promotion gate and cannot authorize a strength decision.

Example small protocol:
```bash
python tools/analytics/arena_lifecycle_matrix_diagnostic.py \
  --challenger-engine ai/cpp_engine/engine \
  --baseline-engine ai/cpp_engine/engine \
  --nodes 250000 --games 32 --stage-sizes 8,8,8,8 \
  --seed 0 --output lifecycle-matrix.json
```

For a lifecycle schedule matching all four production collection stages, use 512 games with stage sizes `96,96,128,192`. A 32-game diagnostic is a screening instrument only; it is not enough to establish population-level calibration.

## Interpretation boundary

- Outcome disagreements with matched games identify lifecycle sensitivity under that schedule.
- Identical outcomes do not prove independence; the same positions may not have repeated and the experiment may lack power to reveal TT influence.
- Differences between `persistent_clearhash_per_game` and `fresh_per_game` indicate non-TT process effects or other execution-context effects.
- Differences between `persistent_per_stage` and `persistent_clearhash_per_game` are consistent with TT carry-over within a stage, but do not alone prove causality.
- Differences between `persistent_entire_run` and `persistent_per_stage` indicate sensitivity to state carried across stage boundaries.
- The randomized mode order and recorded opening set are part of the provenance; a single run does not estimate a general lifecycle effect.

The protected holdout remains untouched. Historical strength edges remain descriptive, and the promotion authority continues to be the independent, declared #372 gate.

