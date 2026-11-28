"""Differential checks between the Lean contract model and Python engine behavior."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from engine.actions import ActionType, GameAction
from engine.game_state import GameState
from engine.legal_actions import legal_actions
from engine.pieces import Berserker, Dragoon, Ranger


ROOT = Path(__file__).resolve().parents[1]
LEAN_ORACLE = ROOT / ".lake" / "build" / "bin" / "redwar-oracle"


def _oracle(*arguments: str) -> str:
    if not LEAN_ORACLE.is_file():
        message = (
            "Lean runtime oracle is missing. Build it with "
            "'lake build redwar-oracle' before running this test."
        )
        if os.environ.get("REDWAR_REQUIRE_LEAN_ORACLE") == "1":
            pytest.fail(message)
        pytest.skip(message)

    completed = subprocess.run(
        [str(LEAN_ORACLE), *arguments],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 0, (
        f"Lean oracle failed for {arguments!r}: "
        f"stdout={completed.stdout!r}, stderr={completed.stderr!r}"
    )
    output = completed.stdout.strip()
    assert output, f"Lean oracle returned no result for {arguments!r}"
    return output


@pytest.mark.parametrize("stun_timer", range(6))
def test_lean_can_act_matches_python_piece_contract(stun_timer: int):
    piece = Berserker("brancas")
    piece.stun_timer = stun_timer

    expected = "true" if piece.can_act() else "false"

    assert _oracle("can-act", str(stun_timer)) == expected


@pytest.mark.parametrize(
    ("actor_team", "target_team"),
    [
        ("brancas", "brancas"),
        ("brancas", "pretas"),
        ("pretas", "brancas"),
        ("pretas", "pretas"),
    ],
)
def test_lean_enemy_relation_matches_python_piece_contract(
    actor_team: str, target_team: str
):
    actor = Berserker(actor_team)
    target = Ranger(target_team)
    expected = "true" if actor.is_enemy(target) else "false"

    assert _oracle("is-enemy", actor_team, target_team) == expected


@pytest.mark.parametrize("active_team", ["brancas", "pretas"])
@pytest.mark.parametrize("actor_team", ["brancas", "pretas"])
def test_lean_active_team_rule_matches_engine_action_generation(
    active_team: str, actor_team: str
):
    state = GameState()
    state.board = [[None for _ in range(8)] for _ in range(8)]
    state.tile_effects = [[None for _ in range(8)] for _ in range(8)]
    state.white_to_move = active_team == "brancas"

    state.board[4][4] = Ranger(actor_team)
    generated_actions = legal_actions(state)
    engine_allows_actor = any(action.start == (4, 4) for action in generated_actions)

    lean_allows_actor = (
        _oracle("may-act", active_team, actor_team) == "true"
    )

    assert engine_allows_actor is lean_allows_actor


@pytest.mark.parametrize("initial_stun_timer", range(6))
def test_lean_second_stun_rule_matches_python_game_state_transition(
    initial_stun_timer: int,
):
    state = GameState()
    state.board = [[None for _ in range(8)] for _ in range(8)]
    state.tile_effects = [[None for _ in range(8)] for _ in range(8)]
    state.white_to_move = True

    attacker = Berserker("brancas")
    defender = Dragoon("pretas")
    defender.stun_timer = initial_stun_timer
    state.board[4][4] = attacker
    state.board[4][5] = defender

    state.make_action(
        (4, 4),
        (4, 5),
        ActionType.STUN.value,
        affected_area=[(4, 5)],
    )

    lean_result = _oracle("attack-result", str(initial_stun_timer))
    remaining_pieces = [
        piece for row in state.board for piece in row if piece is not None
    ]

    if lean_result == "eliminated":
        assert defender not in remaining_pieces
        assert state.board[4][5] is None
    else:
        assert lean_result == "stunned"
        assert defender in remaining_pieces
        # The STUN transition sets 2; turn advancement immediately decrements
        # the newly active team's timer to 1.
        assert defender.stun_timer == 1
        assert state.board[4][5] is defender
