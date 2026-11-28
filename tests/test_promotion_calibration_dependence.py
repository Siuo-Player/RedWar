import pytest

from tools.analytics.promotion_calibration import (
    challenger_probability,
    result_to_dict,
    run_calibration,
    simulate_paired_games,
)
from tools.analytics.strength_statistics import BootstrapInterval, evaluate_promotion


def test_challenger_probability_matches_binary_bradley_terry():
    assert challenger_probability(0.0) == pytest.approx(0.5)
    assert challenger_probability(400.0) == pytest.approx(10.0 / 11.0)
    assert challenger_probability(-400.0) == pytest.approx(1.0 / 11.0)


def test_simulation_is_binary_and_colour_inverted():
    games = simulate_paired_games(0.0, pairs=4, seed=11)
    assert len(games) == 8
    assert {game.outcome for game in games} <= {"challenger", "baseline"}
    for pair_index in range(4):
        pair = games[pair_index * 2 : pair_index * 2 + 2]
        assert pair[0].opening_seed == pair[1].opening_seed
        assert (pair[0].challenger_colour, pair[1].challenger_colour) == ("white", "black")


def test_calibration_is_deterministic_for_fixed_seed():
    first = run_calibration(0.0, experiments=8, pairs=256, bootstrap_replicates=40, seed=17)
    second = run_calibration(0.0, experiments=8, pairs=256, bootstrap_replicates=40, seed=17)
    assert first == second


def test_null_false_accept_rate_is_controlled():
    result = run_calibration(0.0, experiments=40, pairs=256, bootstrap_replicates=100, seed=23)

    # Calibration sanity check only. This does not define a minimum practical Elo
    # improvement: the production rule is simply lower_bound_elo > 0.
    assert result.accept_rate <= 0.10
    assert result.accept_count + result.reject_count + result.continue_count == result.experiments


def test_calibration_detects_a_clear_positive_signal():
    result = run_calibration(200.0, experiments=40, pairs=256, bootstrap_replicates=100, seed=31)

    # A large synthetic signal should be detected reliably, but +200 Elo is NOT
    # the production promotion threshold.
    assert result.accept_rate >= 0.80
    assert result.reject_count + result.accept_count + result.continue_count == result.experiments


def test_calibration_rejects_a_clear_negative_signal():
    result = run_calibration(-200.0, experiments=40, pairs=256, bootstrap_replicates=100, seed=41)

    # A clearly weaker challenger should be rejected reliably at the hard budget.
    assert result.reject_rate >= 0.80
    assert result.reject_count + result.accept_count + result.continue_count == result.experiments


def test_positive_lower_bound_is_sufficient_regardless_of_effect_size():
    games = simulate_paired_games(0.0, pairs=256, seed=71)

    # The important contract is that +2 Elo in the lower bound accepts even when
    # the point estimate is only +9.
    import tools.analytics.strength_statistics as strength_statistics

    original = strength_statistics.paired_bootstrap_delta
    try:
        strength_statistics.paired_bootstrap_delta = lambda *args, **kwargs: BootstrapInterval(
            lower=2.0,
            median=9.0,
            upper=16.0,
            confidence=0.975,
            replicates=kwargs.get("replicates", 100),
            cluster_count=256,
        )
        decision = evaluate_promotion(games, bootstrap_replicates=100, bootstrap_seed=72)
    finally:
        strength_statistics.paired_bootstrap_delta = original

    assert decision.decision == "accept"
    assert decision.lower_bound_elo == pytest.approx(2.0)


def test_non_positive_lower_bound_does_not_accept():
    games = simulate_paired_games(0.0, pairs=256, seed=73)

    import tools.analytics.strength_statistics as strength_statistics

    original = strength_statistics.paired_bootstrap_delta
    try:
        strength_statistics.paired_bootstrap_delta = lambda *args, **kwargs: BootstrapInterval(
            lower=0.0,
            median=9.0,
            upper=18.0,
            confidence=0.975,
            replicates=kwargs.get("replicates", 100),
            cluster_count=256,
        )
        decision = evaluate_promotion(games, bootstrap_replicates=100, bootstrap_seed=74)
    finally:
        strength_statistics.paired_bootstrap_delta = original

    assert decision.decision != "accept"


def test_result_serialization_uses_json_safe_stopping_counts():
    result = run_calibration(0.0, experiments=2, pairs=256, bootstrap_replicates=40, seed=51)
    payload = result_to_dict(result)
    assert set(payload["stopping_games"]).issubset({"96", "192", "320", "512"})
    assert payload["experiments"] == 2


def test_pair_shared_logit_effect_increases_within_pair_concordance():
    games = simulate_paired_games(
        0.0,
        pairs=4096,
        seed=101,
        pair_logit_sd=1.2,
        pair_ar1_rho=0.0,
        challenger_white_advantage_elo=0.0,
    )
    concordant = 0
    for pair_index in range(4096):
        pair = games[pair_index * 2 : pair_index * 2 + 2]
        concordant += pair[0].outcome == pair[1].outcome

    # Independent Bernoulli games at the null have expected concordance 0.5.
    # A shared pair-level random effect must produce positive within-pair dependence.
    assert concordant / 4096 > 0.55


def test_ar1_dependence_is_correlated_within_stage_and_resets_at_boundaries():
    stage_sizes = (300, 300, 300, 300)
    games = simulate_paired_games(
        0.0,
        pairs=sum(stage_sizes),
        seed=103,
        pair_logit_sd=1.5,
        pair_ar1_rho=0.9,
        challenger_white_advantage_elo=0.0,
        stage_pair_counts=stage_sizes,
    )
    pair_scores = [
        sum(game.outcome == "challenger" for game in games[i * 2 : i * 2 + 2]) / 2.0
        for i in range(sum(stage_sizes))
    ]

    def correlation(left, right):
        mean_left = sum(left) / len(left)
        mean_right = sum(right) / len(right)
        covariance = sum(
            (a - mean_left) * (b - mean_right) for a, b in zip(left, right)
        ) / len(left)
        variance_left = sum((a - mean_left) ** 2 for a in left) / len(left)
        variance_right = sum((b - mean_right) ** 2 for b in right) / len(right)
        return covariance / (variance_left * variance_right) ** 0.5

    within_pairs = [
        (pair_scores[i], pair_scores[i + 1])
        for start, size in zip(
            (0, 300, 600, 900),
            stage_sizes,
        )
        for i in range(start, start + size - 1)
    ]
    boundary_pairs = [
        (pair_scores[299], pair_scores[300]),
        (pair_scores[599], pair_scores[600]),
        (pair_scores[899], pair_scores[900]),
    ]

    within_correlation = correlation(
        [pair[0] for pair in within_pairs],
        [pair[1] for pair in within_pairs],
    )
    boundary_correlation = sum(a * b for a, b in boundary_pairs) / len(boundary_pairs)
    assert within_correlation > 0.10
    assert boundary_correlation < within_correlation


def test_colour_advantage_is_applied_in_opposite_directions():
    games = simulate_paired_games(
        0.0,
        pairs=4096,
        seed=107,
        challenger_white_advantage_elo=100.0,
    )
    white_scores = [
        game.outcome == "challenger"
        for game in games
        if game.challenger_colour == "white"
    ]
    black_scores = [
        game.outcome == "challenger"
        for game in games
        if game.challenger_colour == "black"
    ]

    assert sum(white_scores) / len(white_scores) > 0.60
    assert sum(black_scores) / len(black_scores) < 0.40


def test_stage_pair_schedule_defaults_to_the_four_promotion_batches():
    from tools.analytics.promotion_calibration import (
        DEFAULT_STAGE_PAIR_COUNTS,
        _normalise_stage_pair_counts,
    )

    assert DEFAULT_STAGE_PAIR_COUNTS == (48, 48, 64, 96)
    assert _normalise_stage_pair_counts(256, None) == (48, 48, 64, 96)
    assert _normalise_stage_pair_counts(20, None) == (20,)
    with pytest.raises(ValueError, match="summing to pairs"):
        _normalise_stage_pair_counts(256, (48, 48, 64, 95))


def test_false_accept_rate_reports_a_binomial_upper_confidence_bound():
    from tools.analytics.promotion_calibration import binomial_upper_confidence_bound

    # With zero events in 40 experiments the uncertainty bound is still above
    # five percent: a 40-run sanity check cannot establish a 5% type-I error rate.
    assert 0.07 < binomial_upper_confidence_bound(0, 40, confidence=0.95) < 0.08
    assert binomial_upper_confidence_bound(0, 1000, confidence=0.95) < 0.005


def test_calibration_records_dependence_model_and_stage_schedule():
    result = run_calibration(
        0.0,
        experiments=2,
        pairs=256,
        bootstrap_replicates=20,
        seed=109,
        pair_logit_sd=0.8,
        pair_ar1_rho=0.7,
        challenger_white_advantage_elo=25.0,
    )
    payload = result_to_dict(result)

    assert payload["pair_logit_sd"] == 0.8
    assert payload["pair_ar1_rho"] == 0.7
    assert payload["challenger_white_advantage_elo"] == 25.0
    assert payload["stage_pair_counts"] == [48, 48, 64, 96]
    assert 0.0 <= payload["accept_rate_upper_95"] <= 1.0
