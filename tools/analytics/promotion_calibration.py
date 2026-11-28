"""Seeded calibration harness for the binary Ares promotion gate.

This module validates the decision procedure against known synthetic strengths.
It does not measure real Ares strength and must never be treated as Arena proof.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import json
from math import exp, isfinite, log, sqrt
import random
from pathlib import Path
from typing import Iterable

from tools.analytics.promotion_gate import evaluate_sequential_promotion
from tools.analytics.strength_statistics import PairedGame, PROMOTION_STAGES

DEFAULT_STAGE_PAIR_COUNTS = tuple(
    (stage - previous) // 2
    for previous, stage in zip((0, *PROMOTION_STAGES[:-1]), PROMOTION_STAGES)
)


@dataclass(frozen=True)
class CalibrationResult:
    """Aggregate outcome of one synthetic strength cell."""

    delta_elo: float
    experiments: int
    bootstrap_replicates: int
    accept_count: int
    reject_count: int
    continue_count: int
    accept_rate: float
    reject_rate: float
    accept_rate_upper_95: float
    mean_stopping_games: float
    stopping_games: tuple[tuple[int, int], ...]
    pair_logit_sd: float
    pair_ar1_rho: float
    challenger_white_advantage_elo: float
    stage_pair_counts: tuple[int, ...]
    seed: int

    @property
    def false_accept_or_power(self) -> float:
        return self.accept_rate





def _logistic(log_odds: float) -> float:
    """Numerically stable logistic transform."""
    if log_odds >= 0.0:
        return 1.0 / (1.0 + exp(-log_odds))
    odds = exp(log_odds)
    return odds / (1.0 + odds)


def _normalise_stage_pair_counts(
    pairs: int,
    stage_pair_counts: tuple[int, ...] | None,
) -> tuple[int, ...]:
    if pairs <= 0:
        raise ValueError("pairs must be positive")
    if stage_pair_counts is None:
        if pairs == sum(DEFAULT_STAGE_PAIR_COUNTS):
            return DEFAULT_STAGE_PAIR_COUNTS
        return (pairs,)
    counts = tuple(stage_pair_counts)
    if (
        not counts
        or any(type(count) is not int or count <= 0 for count in counts)
        or sum(counts) != pairs
    ):
        raise ValueError("stage_pair_counts must be positive integers summing to pairs")
    return counts


def _binomial_cdf(successes: int, trials: int, probability: float) -> float:
    """P[X <= successes] for X~Binomial(trials, probability)."""
    if successes < 0:
        return 0.0
    if successes >= trials:
        return 1.0
    if probability <= 0.0:
        return 1.0
    if probability >= 1.0:
        return 0.0
    term = (1.0 - probability) ** trials
    total = term
    ratio = probability / (1.0 - probability)
    for index in range(1, successes + 1):
        term *= ((trials - index + 1) / index) * ratio
        total += term
    return min(1.0, total)


def binomial_upper_confidence_bound(
    successes: int,
    trials: int,
    *,
    confidence: float = 0.95,
) -> float:
    """One-sided Clopper-Pearson upper bound for a binomial event rate."""
    if trials <= 0:
        raise ValueError("trials must be positive")
    if type(successes) is not int or not 0 <= successes <= trials:
        raise ValueError("successes must be an integer between zero and trials")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between zero and one")
    if successes == trials:
        return 1.0
    alpha = 1.0 - confidence
    lower, upper = 0.0, 1.0
    for _ in range(80):
        midpoint = (lower + upper) / 2.0
        if _binomial_cdf(successes, trials, midpoint) > alpha:
            lower = midpoint
        else:
            upper = midpoint
    return upper

def challenger_probability(delta_elo: float) -> float:
    """Convert a Bradley-Terry Elo-equivalent difference into win probability."""
    return 1.0 / (1.0 + 10.0 ** (-delta_elo / 400.0))


def _generate_pair_logit_effects(
    rng: random.Random,
    stage_pair_counts: tuple[int, ...],
    pair_logit_sd: float,
    pair_ar1_rho: float,
) -> tuple[float, ...]:
    """Generate a shared latent logit effect per pair, resetting at each stage."""
    if pair_logit_sd == 0.0:
        return tuple(0.0 for _ in range(sum(stage_pair_counts)))

    innovation_sd = pair_logit_sd * sqrt(1.0 - pair_ar1_rho**2)
    effects: list[float] = []
    for stage_pair_count in stage_pair_counts:
        # A fresh stationary marginal at the start of each process stage.
        latent = rng.gauss(0.0, pair_logit_sd)
        for pair_in_stage in range(stage_pair_count):
            if pair_in_stage > 0 and pair_ar1_rho > 0.0:
                latent = (
                    pair_ar1_rho * latent
                    + innovation_sd * rng.gauss(0.0, 1.0)
                )
            effects.append(latent)
    return tuple(effects)


def simulate_paired_games(
    delta_elo: float,
    *,
    pairs: int = 256,
    seed: int = 0,
    pair_logit_sd: float = 0.0,
    pair_ar1_rho: float = 0.0,
    challenger_white_advantage_elo: float = 0.0,
    stage_pair_counts: tuple[int, ...] | None = None,
) -> list[PairedGame]:
    """Generate binary colour-inverted pairs with configurable dependence.

    One latent logit effect is shared by the two games in each pair. The pair
    effects can follow an AR(1) process within a stage and reset at stage
    boundaries, approximating process/TT carry-over inside an Arena stage.
    """
    if not isfinite(delta_elo):
        raise ValueError("delta_elo must be finite")
    if not isfinite(pair_logit_sd) or pair_logit_sd < 0.0:
        raise ValueError("pair_logit_sd must be finite and non-negative")
    if not isfinite(pair_ar1_rho) or not 0.0 <= pair_ar1_rho < 1.0:
        raise ValueError("pair_ar1_rho must be in [0, 1)")
    if not isfinite(challenger_white_advantage_elo):
        raise ValueError("challenger_white_advantage_elo must be finite")

    stage_counts = _normalise_stage_pair_counts(pairs, stage_pair_counts)
    rng = random.Random(seed)
    baseline_log_odds = delta_elo * log(10.0) / 400.0
    colour_log_odds = challenger_white_advantage_elo * log(10.0) / 400.0
    pair_logit_effects = _generate_pair_logit_effects(
        rng, stage_counts, pair_logit_sd, pair_ar1_rho
    )

    games: list[PairedGame] = []
    for pair_index, latent_pair_effect in enumerate(pair_logit_effects):
        pair_id = f"calibration-{pair_index:03d}"
        opening_seed = 1_000_000 + pair_index
        for member, colour in enumerate(("white", "black")):
            colour_sign = 1.0 if colour == "white" else -1.0
            log_odds = (
                baseline_log_odds
                + latent_pair_effect
                + colour_sign * colour_log_odds
            )
            probability = _logistic(log_odds)
            outcome = "challenger" if rng.random() < probability else "baseline"
            games.append(
                PairedGame(
                    pair_id=pair_id,
                    opening_seed=opening_seed,
                    challenger_colour=colour,
                    outcome=outcome,
                    game_index=pair_index * 2 + member,
                )
            )
    return games

def run_calibration(
    delta_elo: float,
    *,
    experiments: int = 100,
    pairs: int = 256,
    bootstrap_replicates: int = 250,
    seed: int = 0,
    pair_logit_sd: float = 0.0,
    pair_ar1_rho: float = 0.0,
    challenger_white_advantage_elo: float = 0.0,
    stage_pair_counts: tuple[int, ...] | None = None,
) -> CalibrationResult:
    """Run seeded experiments and summarize sequential promotion decisions."""
    if experiments <= 0:
        raise ValueError("experiments must be positive")
    if pairs != PROMOTION_STAGES[-1] // 2:
        raise ValueError(
            f"calibration must use exactly {PROMOTION_STAGES[-1] // 2} pairs "
            f"for MAX_GAMES={PROMOTION_STAGES[-1]}"
        )
    if bootstrap_replicates < 20:
        raise ValueError("bootstrap_replicates must be at least 20 for calibration")

    normalised_stages = _normalise_stage_pair_counts(pairs, stage_pair_counts)
    decisions = []
    for experiment_index in range(experiments):
        # Use separate deterministic streams for simulated outcomes and bootstrap
        # resampling; reusing the same numeric seed couples the two procedures.
        simulation_seed = seed + experiment_index * 2
        bootstrap_seed = simulation_seed + 1
        games = simulate_paired_games(
            delta_elo,
            pairs=pairs,
            seed=simulation_seed,
            pair_logit_sd=pair_logit_sd,
            pair_ar1_rho=pair_ar1_rho,
            challenger_white_advantage_elo=challenger_white_advantage_elo,
            stage_pair_counts=normalised_stages,
        )
        decisions.append(
            evaluate_sequential_promotion(
                games,
                bootstrap_replicates=bootstrap_replicates,
                bootstrap_seed=bootstrap_seed,
            )
        )

    counts = Counter(decision.decision for decision in decisions)
    stopping_counts = Counter(
        decision.games
        for decision in decisions
        if decision.decision in {"accept", "reject"}
    )
    terminal = [
        decision.games
        for decision in decisions
        if decision.decision in {"accept", "reject"}
    ]

    return CalibrationResult(
        delta_elo=delta_elo,
        experiments=experiments,
        bootstrap_replicates=bootstrap_replicates,
        accept_count=counts["accept"],
        reject_count=counts["reject"],
        continue_count=counts["continue"],
        accept_rate=counts["accept"] / experiments,
        reject_rate=counts["reject"] / experiments,
        accept_rate_upper_95=binomial_upper_confidence_bound(
            counts["accept"], experiments, confidence=0.95
        ),
        mean_stopping_games=sum(terminal) / len(terminal) if terminal else float("nan"),
        stopping_games=tuple(sorted(stopping_counts.items())),
        pair_logit_sd=pair_logit_sd,
        pair_ar1_rho=pair_ar1_rho,
        challenger_white_advantage_elo=challenger_white_advantage_elo,
        stage_pair_counts=normalised_stages,
        seed=seed,
    )


def run_calibration_grid(
    deltas_elo: Iterable[float] = (-200.0, -100.0, 0.0, 50.0, 100.0, 200.0),
    *,
    experiments: int = 100,
    pairs: int = 256,
    bootstrap_replicates: int = 250,
    seed: int = 0,
    pair_logit_sd: float = 0.0,
    pair_ar1_rho: float = 0.0,
    challenger_white_advantage_elo: float = 0.0,
    stage_pair_counts: tuple[int, ...] | None = None,
) -> tuple[CalibrationResult, ...]:
    """Evaluate a fixed synthetic strength grid under one dependence scenario."""
    deltas = tuple(deltas_elo)
    if not deltas:
        raise ValueError("at least one delta_elo value is required")
    return tuple(
        run_calibration(
            delta,
            experiments=experiments,
            pairs=pairs,
            bootstrap_replicates=bootstrap_replicates,
            seed=seed + index * experiments * 2,
            pair_logit_sd=pair_logit_sd,
            pair_ar1_rho=pair_ar1_rho,
            challenger_white_advantage_elo=challenger_white_advantage_elo,
            stage_pair_counts=stage_pair_counts,
        )
        for index, delta in enumerate(deltas)
    )


def result_to_dict(result: CalibrationResult) -> dict[str, object]:
    """Serialize a calibration result without exposing non-finite JSON numbers."""
    mean_stopping_games: float | None = (
        result.mean_stopping_games if isfinite(result.mean_stopping_games) else None
    )
    return {
        "delta_elo": result.delta_elo,
        "experiments": result.experiments,
        "bootstrap_replicates": result.bootstrap_replicates,
        "production_bootstrap_replicates": 2000,
        "matches_production_bootstrap_budget": result.bootstrap_replicates == 2000,
        "accept_count": result.accept_count,
        "reject_count": result.reject_count,
        "continue_count": result.continue_count,
        "accept_rate": result.accept_rate,
        "accept_rate_upper_95": result.accept_rate_upper_95,
        "reject_rate": result.reject_rate,
        "mean_stopping_games": mean_stopping_games,
        "stopping_games": {str(stage): count for stage, count in result.stopping_games},
        "pair_logit_sd": result.pair_logit_sd,
        "pair_ar1_rho": result.pair_ar1_rho,
        "challenger_white_advantage_elo": result.challenger_white_advantage_elo,
        "stage_pair_counts": list(result.stage_pair_counts),
        "base_seed": result.seed,
        "seed_policy": "simulation=base+2*i; bootstrap=base+2*i+1",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Calibrate the RedWar binary paired promotion gate")
    parser.add_argument("--deltas", nargs="+", type=float, default=[-200.0, -100.0, 0.0, 50.0, 100.0, 200.0])
    parser.add_argument("--experiments", type=int, default=100)
    parser.add_argument("--pairs", type=int, default=256)
    parser.add_argument("--bootstrap-replicates", type=int, default=250)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--pair-logit-sd", type=float, default=0.0)
    parser.add_argument("--pair-ar1-rho", type=float, default=0.0)
    parser.add_argument("--challenger-white-advantage-elo", type=float, default=0.0)
    parser.add_argument("--stage-pair-counts", type=int, nargs="+")
    parser.add_argument("--output", type=str)
    args = parser.parse_args()

    try:
        results = run_calibration_grid(
            args.deltas,
            experiments=args.experiments,
            pairs=args.pairs,
            bootstrap_replicates=args.bootstrap_replicates,
            seed=args.seed,
            pair_logit_sd=args.pair_logit_sd,
            pair_ar1_rho=args.pair_ar1_rho,
            challenger_white_advantage_elo=args.challenger_white_advantage_elo,
            stage_pair_counts=tuple(args.stage_pair_counts) if args.stage_pair_counts else None,
        )
    except ValueError as exc:
        parser.error(str(exc))
    payload = {
        "method": "synthetic-binary-paired-promotion-gate-calibration",
        "warning": "synthetic calibration is not Arena strength evidence",
        "promotion_stages_games": list(PROMOTION_STAGES),
        "stage_pair_counts": list(results[0].stage_pair_counts),
        "dependence_model": {
            "pair_logit_sd": args.pair_logit_sd,
            "pair_ar1_rho": args.pair_ar1_rho,
            "challenger_white_advantage_elo": args.challenger_white_advantage_elo,
        },
        "seed": args.seed,
        "experiments": args.experiments,
        "pairs": args.pairs,
        "bootstrap_replicates": args.bootstrap_replicates,
        "results": [result_to_dict(result) for result in results],
    }
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    print(encoded, end="")
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
