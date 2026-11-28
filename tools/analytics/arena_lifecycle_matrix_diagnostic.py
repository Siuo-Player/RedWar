"""Factorial Arena lifecycle diagnostic for Ares process/TT state.

The diagnostic compares four execution policies on the same ordered,
colour-inverted opening schedule:
- fresh engine subprocesses for every game;
- persistent processes with clearhash after every game;
- processes created anew for each experimental stage, retained within a stage;
- processes retained for the whole run without clearing TT.

This is observational methodology evidence only. It never makes a strength or
promotion decision and must not be used as a promotion gate.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.bot import CppEngineBot
from tools.analytics.arena_lifecycle_diagnostic import (
    _action_trace_sha256,
    compare_modes,
    summarize,
)
from tools.analytics.arena_lifecycle_tt_isolation_diagnostic import (
    _clear_transposition_table,
)
from tools.analytics.arena_tournament import (
    _winner_side,
    run_headless_match,
)
from tools.analytics.opening_book import PROMOTION_OPENING_SEEDS

LIFECYCLE_MODES = (
    "fresh_per_game",
    "persistent_clearhash_per_game",
    "persistent_per_stage",
    "persistent_entire_run",
)
DEFAULT_OPENING_SEEDS = tuple(PROMOTION_OPENING_SEEDS)


def parse_opening_seeds(raw: str) -> tuple[int, ...]:
    """Parse any non-empty, unique, non-negative opening seed schedule."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("opening seeds must be a non-empty comma-separated list")
    try:
        seeds = tuple(int(token.strip()) for token in raw.split(","))
    except ValueError as exc:
        raise ValueError("opening seeds must contain only integers") from exc
    if not seeds:
        raise ValueError("at least one opening seed is required")
    if len(set(seeds)) != len(seeds) or any(seed < 0 for seed in seeds):
        raise ValueError("opening seeds must be unique non-negative integers")
    return seeds


def parse_stage_sizes(raw: str, games: int) -> tuple[int, ...]:
    """Parse stage sizes; every boundary must fall between complete pairs."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("stage sizes must be a non-empty comma-separated list")
    try:
        sizes = tuple(int(token.strip()) for token in raw.split(","))
    except ValueError as exc:
        raise ValueError("stage sizes must contain only integers") from exc
    if not sizes or any(size <= 0 or size % 2 for size in sizes):
        raise ValueError("every stage size must be a positive even integer")
    if sum(sizes) != games:
        raise ValueError(f"stage sizes sum to {sum(sizes)}, not games={games}")
    return sizes


def _close_pair(pair: tuple[CppEngineBot, CppEngineBot] | None) -> None:
    if pair is None:
        return
    for bot in pair:
        bot.bridge.close()


def _play_series(
    challenger_engine: str,
    baseline_engine: str,
    *,
    nodes: int,
    games: int,
    opening_seeds: tuple[int, ...],
    lifecycle_mode: str,
    stage_sizes: tuple[int, ...],
) -> dict[str, object]:
    """Run one lifecycle condition over an identical game schedule."""
    if lifecycle_mode not in LIFECYCLE_MODES:
        raise ValueError(f"unknown lifecycle mode: {lifecycle_mode}")
    if games <= 0 or games % 2:
        raise ValueError("games must be a positive even integer")
    if sum(stage_sizes) != games or any(size <= 0 or size % 2 for size in stage_sizes):
        raise ValueError("stage_sizes must partition games into positive even stages")
    if len(opening_seeds) < games // 2:
        raise ValueError(
            f"need at least one unique opening seed per pair: "
            f"{games // 2} pairs, {len(opening_seeds)} seeds"
        )

    stage_starts: set[int] = set()
    stage_by_game: dict[int, int] = {}
    cursor = 0
    for stage_index, size in enumerate(stage_sizes):
        stage_starts.add(cursor)
        for game_index in range(cursor, cursor + size):
            stage_by_game[game_index] = stage_index
        cursor += size

    active_pair: tuple[CppEngineBot, CppEngineBot] | None = None
    records: list[dict[str, object]] = []

    def create_pair() -> tuple[CppEngineBot, CppEngineBot]:
        return (
            CppEngineBot(nodes=nodes, executable_path=challenger_engine),
            CppEngineBot(nodes=nodes, executable_path=baseline_engine),
        )

    try:
        if lifecycle_mode in {
            "persistent_clearhash_per_game",
            "persistent_entire_run",
        }:
            active_pair = create_pair()

        for game_index in range(games):
            if lifecycle_mode == "fresh_per_game":
                active_pair = create_pair()
            elif lifecycle_mode == "persistent_per_stage" and game_index in stage_starts:
                _close_pair(active_pair)
                active_pair = create_pair()
            elif active_pair is None:
                active_pair = create_pair()

            challenger, baseline = active_pair
            pair_id = game_index // 2
            opening_index = pair_id
            opening_seed = opening_seeds[opening_index]

            if game_index % 2 == 0:
                challenger_colour = "white"
                game = run_headless_match(
                    challenger, baseline, opening_index, opening_seed
                )
            else:
                challenger_colour = "black"
                game = run_headless_match(
                    baseline, challenger, opening_index, opening_seed
                )

            winner_side = _winner_side(game.get("winner"))
            if not game.get("valid", False):
                outcome = "invalid"
            elif winner_side == challenger_colour:
                outcome = "challenger"
            else:
                outcome = "baseline"

            records.append(
                {
                    "game_index": game_index,
                    "pair_id": pair_id,
                    "stage_index": stage_by_game[game_index],
                    "opening_index": opening_index,
                    "seed": opening_seed,
                    "challenger_color": challenger_colour,
                    "winner_side": winner_side,
                    "outcome": outcome,
                    "valid": bool(game.get("valid", False)),
                    "termination_reason": game.get("termination_reason"),
                    "plies": game.get("plies"),
                    "final_rwen": str(game.get("final_rwen", "")),
                    "action_trace_sha256": _action_trace_sha256(
                        game.get("actions", [])
                    ),
                }
            )

            if lifecycle_mode == "persistent_clearhash_per_game":
                _clear_transposition_table(challenger)
                _clear_transposition_table(baseline)

            if lifecycle_mode == "fresh_per_game":
                _close_pair(active_pair)
                active_pair = None

    finally:
        _close_pair(active_pair)

    return summarize(records)


def validate_matrix_payload(payload: dict[str, Any]) -> None:
    """Fail closed on mismatched schedules or incomplete lifecycle output."""
    if payload.get("schema_version") != "redwar-arena-lifecycle-matrix-v1":
        raise ValueError("unexpected lifecycle matrix schema")
    if payload.get("diagnostic_status") != "observational_no_strength_or_promotion_decision":
        raise ValueError("unexpected diagnostic status")

    parameters = payload.get("parameters")
    if not isinstance(parameters, dict):
        raise ValueError("parameters must be an object")
    games = parameters.get("games")
    nodes = parameters.get("nodes")
    if type(games) is not int or games <= 0 or games % 2:
        raise ValueError("games must be a positive even integer")
    if type(nodes) is not int or nodes <= 0:
        raise ValueError("nodes must be a positive integer")

    stage_sizes = parameters.get("stage_sizes")
    if (
        not isinstance(stage_sizes, list)
        or not stage_sizes
        or any(type(size) is not int or size <= 0 or size % 2 for size in stage_sizes)
        or sum(stage_sizes) != games
    ):
        raise ValueError("stage_sizes must partition games into positive even stages")

    seeds = parameters.get("opening_seeds")
    if (
        not isinstance(seeds, list)
        or not seeds
        or any(type(seed) is not int or seed < 0 for seed in seeds)
        or len(set(seeds)) != len(seeds)
    ):
        raise ValueError("opening_seeds must be a non-empty list of unique non-negative integers")

    modes = payload.get("modes")
    if not isinstance(modes, dict) or set(modes) != set(LIFECYCLE_MODES):
        raise ValueError("modes must contain exactly the four declared lifecycle modes")

    expected_records: dict[str, dict[int, dict[str, Any]]] = {}
    for mode in LIFECYCLE_MODES:
        series = modes[mode]
        if not isinstance(series, dict):
            raise ValueError(f"{mode} must be an object")
        records = series.get("records")
        if not isinstance(records, list) or len(records) != games:
            raise ValueError(f"{mode} must contain exactly {games} records")
        if series.get("games") != games:
            raise ValueError(f"{mode}.games disagrees with parameters")
        totals = series.get("totals")
        if not isinstance(totals, dict) or set(totals) != {
            "challenger", "baseline", "invalid"
        }:
            raise ValueError(f"{mode}.totals has invalid keys")
        if any(type(value) is not int or value < 0 for value in totals.values()):
            raise ValueError(f"{mode}.totals must be non-negative integers")
        if sum(totals.values()) != games:
            raise ValueError(f"{mode}.totals do not sum to games")

        by_index: dict[int, dict[str, Any]] = {}
        computed_totals = {"challenger": 0, "baseline": 0, "invalid": 0}
        for record in records:
            if not isinstance(record, dict):
                raise ValueError(f"{mode} contains a malformed game record")
            index = record.get("game_index")
            if type(index) is not int or not 0 <= index < games or index in by_index:
                raise ValueError(f"{mode} has an invalid or duplicate game_index")
            expected_colour = "white" if index % 2 == 0 else "black"
            expected_pair = index // 2
            expected_opening_index = expected_pair
            stage_cursor = 0
            expected_stage_index = None
            for stage_index, stage_size in enumerate(stage_sizes):
                if stage_cursor <= index < stage_cursor + stage_size:
                    expected_stage_index = stage_index
                    break
                stage_cursor += stage_size
            if record.get("pair_id") != expected_pair:
                raise ValueError(f"{mode} has an invalid pair_id at game {index}")
            if record.get("stage_index") != expected_stage_index:
                raise ValueError(f"{mode} has an invalid stage_index at game {index}")
            if record.get("challenger_color") != expected_colour:
                raise ValueError(f"{mode} has an invalid colour assignment at game {index}")
            if record.get("opening_index") != expected_opening_index:
                raise ValueError(f"{mode} has an invalid opening_index at game {index}")
            if record.get("seed") != seeds[expected_opening_index]:
                raise ValueError(f"{mode} has an invalid seed at game {index}")
            outcome = record.get("outcome")
            if outcome not in computed_totals:
                raise ValueError(f"{mode} has an invalid outcome at game {index}")
            valid = outcome != "invalid"
            if record.get("valid") is not valid:
                raise ValueError(f"{mode} has inconsistent validity at game {index}")
            winner_side = record.get("winner_side")
            if valid:
                if record.get("termination_reason") != "game_over":
                    raise ValueError(f"{mode} has a valid game without game_over at game {index}")
                if winner_side not in ("white", "black"):
                    raise ValueError(f"{mode} has a valid game without a winner at game {index}")
                expected_outcome = (
                    "challenger"
                    if winner_side == expected_colour
                    else "baseline"
                )
                if outcome != expected_outcome:
                    raise ValueError(f"{mode} has a winner/outcome mismatch at game {index}")
            elif record.get("termination_reason") == "game_over" and winner_side in ("white", "black"):
                # The Arena validity contract requires game_over plus a declared winner;
                # a record marked invalid despite both conditions would be inconsistent.
                raise ValueError(f"{mode} marks a complete terminal result invalid at game {index}")
            if type(record.get("plies")) is not int or record["plies"] < 0:
                raise ValueError(f"{mode} has an invalid ply count at game {index}")
            if not isinstance(record.get("final_rwen"), str) or not record["final_rwen"]:
                raise ValueError(f"{mode} has no final state at game {index}")
            digest = record.get("action_trace_sha256")
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)
            ):
                raise ValueError(f"{mode} has an invalid action trace digest")
            computed_totals[outcome] += 1
            by_index[index] = record

        if set(by_index) != set(range(games)):
            raise ValueError(f"{mode} does not contain every game index")
        if computed_totals != totals:
            raise ValueError(f"{mode}.totals disagrees with raw records")
        if series.get("valid_games") != games - computed_totals["invalid"]:
            raise ValueError(f"{mode}.valid_games disagrees with raw records")

        computed_colours = {
            colour: {"challenger": 0, "baseline": 0, "invalid": 0}
            for colour in ("white", "black")
        }
        for record in records:
            computed_colours[record["challenger_color"]][record["outcome"]] += 1
        if series.get("challenger_outcomes_by_colour") != computed_colours:
            raise ValueError(f"{mode}.challenger_outcomes_by_colour disagrees with raw records")
        expected_records[mode] = by_index

    reference = expected_records["fresh_per_game"]
    for mode in LIFECYCLE_MODES:
        candidate = expected_records[mode]
        if set(candidate) != set(reference):
            raise ValueError(f"{mode} has a different game-index schedule")
        for index in reference:
            for field in ("pair_id", "stage_index", "opening_index", "seed", "challenger_color"):
                if candidate[index][field] != reference[index][field]:
                    raise ValueError(
                        f"{mode} schedule differs from fresh_per_game at game {index}: {field}"
                    )

    mode_order = payload.get("parameters", {}).get("mode_execution_order")
    if (
        not isinstance(mode_order, list)
        or len(mode_order) != len(LIFECYCLE_MODES)
        or set(mode_order) != set(LIFECYCLE_MODES)
    ):
        raise ValueError("mode_execution_order must be a permutation of all lifecycle modes")

    comparisons = payload.get("comparisons")
    expected_comparison_modes = {
        "persistent_clearhash_per_game",
        "persistent_per_stage",
        "persistent_entire_run",
    }
    if not isinstance(comparisons, dict) or set(comparisons) != expected_comparison_modes:
        raise ValueError("comparisons must contain all persistent-vs-fresh contrasts")
    reference_series = modes["fresh_per_game"]
    for mode in expected_comparison_modes:
        expected_comparison = compare_modes(modes[mode], reference_series)
        if comparisons[mode] != expected_comparison:
            raise ValueError(f"comparison summary for {mode} disagrees with raw records")


def run_matrix(
    challenger_engine: str,
    baseline_engine: str,
    *,
    nodes: int,
    games: int,
    opening_seeds: tuple[int, ...],
    stage_sizes: tuple[int, ...],
    seed: int,
) -> dict[str, Any]:
    """Run all four lifecycle modes in a reproducible randomized order."""
    mode_order = list(LIFECYCLE_MODES)
    random.Random(seed).shuffle(mode_order)
    modes: dict[str, dict[str, object]] = {}
    for mode in mode_order:
        modes[mode] = _play_series(
            challenger_engine,
            baseline_engine,
            nodes=nodes,
            games=games,
            opening_seeds=opening_seeds,
            lifecycle_mode=mode,
            stage_sizes=stage_sizes,
        )

    reference = modes["fresh_per_game"]
    comparisons = {
        mode: compare_modes(modes[mode], reference)
        for mode in LIFECYCLE_MODES
        if mode != "fresh_per_game"
    }
    payload: dict[str, Any] = {
        "schema_version": "redwar-arena-lifecycle-matrix-v1",
        "diagnostic_status": "observational_no_strength_or_promotion_decision",
        "parameters": {
            "challenger_engine": str(Path(challenger_engine).resolve()),
            "baseline_engine": str(Path(baseline_engine).resolve()),
            "nodes": nodes,
            "games": games,
            "stage_sizes": list(stage_sizes),
            "opening_seeds": list(opening_seeds),
            "pairing_policy": "adjacent-games-same-opening-with-inverted-challenger-colour",
            "fresh_process_policy": "new-process-pair-for-every-game",
            "tt_clear_policy": "clearhash-on-both-persistent-processes-after-every-game",
            "stage_process_policy": "new-process-pair-at-each-stage-boundary-no-intermediate-clearhash",
            "whole_run_process_policy": "one-process-pair-for-entire-run-no-intermediate-clearhash",
            "mode_execution_order": mode_order,
            "mode_order_seed": seed,
        },
        "modes": modes,
        "comparisons": comparisons,
        "interpretation_boundary": (
            "Differences indicate lifecycle sensitivity under this diagnostic schedule; "
            "they do not establish strength, causality beyond the tested lifecycle contrasts, "
            "or a calibrated population confidence interval."
        ),
    }
    validate_matrix_payload(payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Factorial diagnostic for Ares process and transposition-table lifecycle"
    )
    parser.add_argument("--challenger-engine", required=True)
    parser.add_argument("--baseline-engine", required=True)
    parser.add_argument("--nodes", type=int, required=True)
    parser.add_argument("--games", type=int, default=32)
    parser.add_argument("--stage-sizes", default="8,8,8,8")
    parser.add_argument("--opening-seeds", default=",".join(str(seed) for seed in DEFAULT_OPENING_SEEDS))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    if args.nodes <= 0:
        raise SystemExit("nodes must be positive")
    if args.games <= 0 or args.games % 2:
        raise SystemExit("games must be a positive even integer")
    try:
        stage_sizes = parse_stage_sizes(args.stage_sizes, args.games)
        opening_seeds = parse_opening_seeds(args.opening_seeds)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    payload = run_matrix(
        args.challenger_engine,
        args.baseline_engine,
        nodes=args.nodes,
        games=args.games,
        opening_seeds=opening_seeds,
        stage_sizes=stage_sizes,
        seed=args.seed,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload["comparisons"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
