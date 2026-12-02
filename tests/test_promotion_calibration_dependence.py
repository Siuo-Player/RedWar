import pytest

from tools.analytics.promotion_calibration import (
    DEFAULT_STAGE_PAIR_COUNTS,
    _normalise_stage_pair_counts,
    binomial_upper_confidence_bound,
    challenger_probability,
    result_to_dict,
    run_calibration,
    simulate_paired_games,
)


def test_pair_shared_logit_effect_increases_within_pair_concordance():
    games = simulate_paired_games(
        0.0,
        pairs=4096,
        seed=101,
        pair_logit_sd=1.2,
        pair_ar1_rho=0.0,
    )
    concordant = 0
    for pair_index in range(4096):
        pair = games[pair_index * 2 : pair_index * 2 + 2]
        concordant += pair[0].outcome == pair[1].outcome
    assert concordant / 4096 > 0.55


def test_zero_ar1_rho_generates_independent_pair_effects():
    import random
    from tools.analytics.promotion_calibration import _generate_pair_logit_effects

    stage_pair_counts = (5, 3)
    pair_logit_sd = 1.2
    seed = 101
    observed = _generate_pair_logit_effects(
        random.Random(seed), stage_pair_counts, pair_logit_sd, 0.0
    )

    rng = random.Random(seed)
    expected = tuple(
        rng.gauss(0.0, pair_logit_sd)
        for _ in range(sum(stage_pair_counts))
    )

    assert observed == pytest.approx(expected)


def test_ar1_pair_effects_are_deterministic_and_reset_by_stage():
    import random
    from tools.analytics.promotion_calibration import _generate_pair_logit_effects

    stages = (5, 5)
    sd = 1.0
    rho = 0.8
    seed = 103
    observed = _generate_pair_logit_effects(
        random.Random(seed), stages, sd, rho
    )

    rng = random.Random(seed)
    innovation_sd = sd * (1.0 - rho**2) ** 0.5
    expected = []
    for _stage_size in stages:
        latent = rng.gauss(0.0, sd)
        for index in range(_stage_size):
            if index > 0:
                latent = rho * latent + innovation_sd * rng.gauss(0.0, 1.0)
            expected.append(latent)

    assert observed == pytest.approx(expected)


def test_simulation_is_binary_and_colour_inverted():
    games = simulate_paired_games(0.0, pairs=4, seed=11)
    assert len(games) == 8
    assert {game.outcome for game in games} <= {"challenger", "baseline"}
    for pair_index in range(4):
        pair = games[pair_index * 2 : pair_index * 2 + 2]
        assert pair[0].opening_seed == pair[1].opening_seed
        assert (pair[0].challenger_colour, pair[1].challenger_colour) == (
            "white",
            "black",
        )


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
    assert DEFAULT_STAGE_PAIR_COUNTS == (48, 48, 64, 96)
    assert _normalise_stage_pair_counts(256, None) == (48, 48, 64, 96)
    assert _normalise_stage_pair_counts(20, None) == (20,)
    with pytest.raises(ValueError, match="summing to pairs"):
        _normalise_stage_pair_counts(256, (48, 48, 64, 95))


def test_false_accept_rate_reports_a_binomial_upper_confidence_bound():
    # With zero events in 40 experiments the uncertainty bound remains above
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
    assert payload["production_bootstrap_replicates"] == 2000
    assert payload["matches_production_bootstrap_budget"] is False
    assert 0.0 <= payload["accept_rate_upper_95"] <= 1.0


def test_challenger_probability_matches_binary_bradley_terry():
    assert challenger_probability(0.0) == pytest.approx(0.5)
    assert challenger_probability(400.0) == pytest.approx(10.0 / 11.0)
    assert challenger_probability(-400.0) == pytest.approx(1.0 / 11.0)


def test_ar1_pair_effects_have_positive_lag_one_dependence_within_stage():
    import random
    from tools.analytics.promotion_calibration import _generate_pair_logit_effects

    stage_sizes = (48, 48, 64, 96)
    effects = _generate_pair_logit_effects(
        random.Random(113), stage_sizes, pair_logit_sd=1.0, pair_ar1_rho=0.8
    )
    within_stage_pairs = []
    offset = 0
    for stage_size in stage_sizes:
        within_stage_pairs.extend(
            (effects[index], effects[index + 1])
            for index in range(offset, offset + stage_size - 1)
        )
        offset += stage_size

    left = [pair[0] for pair in within_stage_pairs]
    right = [pair[1] for pair in within_stage_pairs]
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    covariance = sum(
        (a - mean_left) * (b - mean_right) for a, b in zip(left, right)
    ) / len(left)
    variance_left = sum((value - mean_left) ** 2 for value in left) / len(left)
    variance_right = sum((value - mean_right) ** 2 for value in right) / len(right)
    observed_rho = covariance / (variance_left * variance_right) ** 0.5

    assert observed_rho > 0.60


def test_simulation_and_bootstrap_use_separate_deterministic_seed_streams(monkeypatch):
    from types import SimpleNamespace
    import tools.analytics.promotion_calibration as calibration

    simulation_seeds = []
    bootstrap_seeds = []

    def fake_simulate(*args, **kwargs):
        simulation_seeds.append(kwargs["seed"])
        return []

    def fake_evaluate(games, *, bootstrap_replicates, bootstrap_seed):
        bootstrap_seeds.append(bootstrap_seed)
        return SimpleNamespace(decision="continue", games=512)

    monkeypatch.setattr(calibration, "simulate_paired_games", fake_simulate)
    monkeypatch.setattr(calibration, "evaluate_sequential_promotion", fake_evaluate)

    result = calibration.run_calibration(
        0.0,
        experiments=3,
        pairs=256,
        bootstrap_replicates=20,
        seed=211,
    )

    assert simulation_seeds == [211, 213, 215]
    assert bootstrap_seeds == [212, 214, 216]
    assert result.seed == 211
    assert calibration.result_to_dict(result)["seed_policy"] == (
        "simulation=base+2*i; bootstrap=base+2*i+1"
    )
