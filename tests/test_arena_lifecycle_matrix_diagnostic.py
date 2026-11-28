from __future__ import annotations

import copy

import pytest

from tools.analytics import arena_lifecycle_matrix_diagnostic as diagnostic


class _FakeBridge:
    def __init__(self, events: list[tuple[str, int]], bot_id: int):
        self.events = events
        self.bot_id = bot_id

    def close(self):
        self.events.append(("close", self.bot_id))


class _FakeBot:
    def __init__(self, events: list[tuple[str, int]], bot_id: int, **kwargs):
        self.bridge = _FakeBridge(events, bot_id)
        events.append(("create", bot_id))


def _install_fake_engine(monkeypatch):
    events: list[tuple[str, int]] = []
    calls = {"count": 0}
    next_id = {"value": 0}

    def create_bot(**kwargs):
        bot_id = next_id["value"]
        next_id["value"] += 1
        return _FakeBot(events, bot_id, **kwargs)

    def fake_match(white_bot, black_bot, opening_index, opening_seed):
        game_index = calls["count"]
        calls["count"] += 1
        winner = "Brancas venceu" if game_index % 2 == 0 else "Brancas venceu"
        return {
            "winner": winner,
            "valid": True,
            "termination_reason": "game_over",
            "plies": 4,
            "final_rwen": f"state-{game_index}",
            "actions": [{"ply": 1, "type": "move", "index": game_index}],
        }

    clear_calls: list[int] = []

    def fake_clear(bot):
        clear_calls.append(bot.bridge.bot_id)

    monkeypatch.setattr(diagnostic, "CppEngineBot", create_bot)
    monkeypatch.setattr(diagnostic, "run_headless_match", fake_match)
    monkeypatch.setattr(diagnostic, "_clear_transposition_table", fake_clear)
    return events, clear_calls


def test_opening_seed_parser_accepts_historical_and_full_promotion_banks():
    assert diagnostic.parse_opening_seeds("101,211") == (101, 211)
    assert diagnostic.parse_opening_seeds("1,2,3") == (1, 2, 3)
    assert len(diagnostic.DEFAULT_OPENING_SEEDS) == 256
    assert len(set(diagnostic.DEFAULT_OPENING_SEEDS)) == 256

    for raw in ("", "1,1", "-1,2", "1,x"):
        with pytest.raises(ValueError):
            diagnostic.parse_opening_seeds(raw)


def test_parse_stage_sizes_requires_complete_even_pair_batches():
    assert diagnostic.parse_stage_sizes("2,4,6", 12) == (2, 4, 6)

    for raw, games in (
        ("2,3,7", 12),
        ("2,4", 8),
        ("0,4", 4),
        ("2,-2,4", 4),
        ("", 0),
    ):
        with pytest.raises(ValueError):
            diagnostic.parse_stage_sizes(raw, games)


@pytest.mark.parametrize(
    ("mode", "expected_bots", "expected_clears"),
    [
        ("fresh_per_game", 8, 0),
        ("persistent_clearhash_per_game", 2, 8),
        ("persistent_per_stage", 4, 0),
        ("persistent_entire_run", 2, 0),
    ],
)
def test_each_lifecycle_mode_has_the_declared_process_and_tt_policy(
    monkeypatch, mode, expected_bots: int, expected_clears: int
):
    events, clear_calls = _install_fake_engine(monkeypatch)

    series = diagnostic._play_series(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        lifecycle_mode=mode,
        stage_sizes=(2, 2),
    )

    created = [event for event in events if event[0] == "create"]
    closed = [event for event in events if event[0] == "close"]
    assert len(created) == expected_bots
    assert len(closed) == expected_bots
    assert len(clear_calls) == expected_clears
    assert series["games"] == 4
    assert [record["game_index"] for record in series["records"]] == [0, 1, 2, 3]


def test_stage_lifecycle_recreates_both_bots_only_at_declared_boundaries(monkeypatch):
    events, clear_calls = _install_fake_engine(monkeypatch)

    diagnostic._play_series(
        "challenger",
        "baseline",
        nodes=100,
        games=6,
        opening_seeds=(101, 211, 307),
        lifecycle_mode="persistent_per_stage",
        stage_sizes=(2, 4),
    )

    created_ids = [bot_id for event, bot_id in events if event == "create"]
    closed_ids = [bot_id for event, bot_id in events if event == "close"]
    assert created_ids == [0, 1, 2, 3]
    assert closed_ids == [0, 1, 2, 3]
    assert clear_calls == []


def test_run_matrix_uses_identical_colour_and_opening_schedule_in_all_modes(monkeypatch):
    _install_fake_engine(monkeypatch)

    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=8,
        opening_seeds=(101, 211, 307, 401),
        stage_sizes=(2, 2, 4),
        seed=17,
    )

    assert set(payload["modes"]) == set(diagnostic.LIFECYCLE_MODES)
    assert set(payload["comparisons"]) == {
        "persistent_clearhash_per_game",
        "persistent_per_stage",
        "persistent_entire_run",
    }
    for series in payload["modes"].values():
        assert [r["challenger_color"] for r in series["records"]] == [
            "white", "black", "white", "black",
            "white", "black", "white", "black",
        ]
        assert [r["seed"] for r in series["records"]] == [
            101, 101, 211, 211, 307, 307, 401, 401,
        ]
    diagnostic.validate_matrix_payload(payload)


def test_matrix_validator_rejects_mismatched_colour_schedule(monkeypatch):
    _install_fake_engine(monkeypatch)
    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        stage_sizes=(2, 2),
        seed=5,
    )
    malformed = copy.deepcopy(payload)
    malformed["modes"]["persistent_per_stage"]["records"][1]["challenger_color"] = "white"

    with pytest.raises(ValueError, match="invalid colour assignment"):
        diagnostic.validate_matrix_payload(malformed)


def test_matrix_validator_rejects_invalid_games_marked_as_valid(monkeypatch):
    _install_fake_engine(monkeypatch)
    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        stage_sizes=(2, 2),
        seed=5,
    )
    malformed = copy.deepcopy(payload)
    malformed["modes"]["persistent_entire_run"]["records"][0]["valid"] = False

    with pytest.raises(ValueError, match="inconsistent validity"):
        diagnostic.validate_matrix_payload(malformed)


def test_matrix_validator_rejects_duplicate_opening_seeds(monkeypatch):
    _install_fake_engine(monkeypatch)
    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        stage_sizes=(2, 2),
        seed=5,
    )
    malformed = copy.deepcopy(payload)
    malformed["parameters"]["opening_seeds"] = [101, 101]

    with pytest.raises(ValueError, match="unique non-negative"):
        diagnostic.validate_matrix_payload(malformed)


def test_matrix_validator_rejects_colour_summary_mismatch(monkeypatch):
    _install_fake_engine(monkeypatch)
    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        stage_sizes=(2, 2),
        seed=5,
    )
    malformed = copy.deepcopy(payload)
    malformed["modes"]["persistent_entire_run"]["challenger_outcomes_by_colour"]["white"]["baseline"] += 1

    with pytest.raises(ValueError, match="challenger_outcomes_by_colour disagrees"):
        diagnostic.validate_matrix_payload(malformed)


def test_matrix_validator_rejects_comparison_drift(monkeypatch):
    _install_fake_engine(monkeypatch)
    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        stage_sizes=(2, 2),
        seed=5,
    )
    malformed = copy.deepcopy(payload)
    malformed["comparisons"]["persistent_entire_run"]["matched_game_count"] = 0

    with pytest.raises(ValueError, match="comparison summary"):
        diagnostic.validate_matrix_payload(malformed)


def test_each_colour_inverted_pair_requires_its_own_opening_seed(monkeypatch):
    _install_fake_engine(monkeypatch)
    with pytest.raises(ValueError, match="one unique opening seed per pair"):
        diagnostic._play_series(
            "challenger",
            "baseline",
            nodes=100,
            games=4,
            opening_seeds=(101,),
            lifecycle_mode="fresh_per_game",
            stage_sizes=(2, 2),
        )


def test_matrix_validator_rejects_wrong_stage_assignment(monkeypatch):
    _install_fake_engine(monkeypatch)
    payload = diagnostic.run_matrix(
        "challenger",
        "baseline",
        nodes=100,
        games=4,
        opening_seeds=(101, 211),
        stage_sizes=(2, 2),
        seed=5,
    )
    malformed = copy.deepcopy(payload)
    malformed["modes"]["persistent_per_stage"]["records"][2]["stage_index"] = 0

    with pytest.raises(ValueError, match="invalid stage_index"):
        diagnostic.validate_matrix_payload(malformed)
