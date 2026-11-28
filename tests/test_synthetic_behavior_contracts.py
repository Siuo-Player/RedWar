"""Reusable contracts for composable, data-driven hero behavior.

These tests create temporary synthetic units through the same HERO_DEFS ->
criar_peca_por_nome -> DataPiece -> BehaviorCompiler path used by the game.
They deliberately do not add synthetic units to the production roster.
"""
from __future__ import annotations

import pytest

from engine.pieces import HERO_DEFS, criar_peca_por_nome


SYNTHETIC_HERO = "SyntheticBehaviorProbe"


def _board(rows: int = 8, cols: int = 8):
    return [[None for _ in range(cols)] for _ in range(rows)]


def _effects(rows: int = 8, cols: int = 8):
    return [[None for _ in range(cols)] for _ in range(rows)]


def _piece(
    monkeypatch,
    behavior: dict,
    team: str = "brancas",
    spells: list[str] | None = None,
):
    """Build a throwaway hero using the production data-driven factory path."""
    monkeypatch.setitem(
        HERO_DEFS,
        SYNTHETIC_HERO,
        {
            "cost": 1,
            "acronym": "SP",
            "draftable": False,
            "spells": list(spells or []),
            "behavior": behavior,
        },
    )
    return criar_peca_por_nome(SYNTHETIC_HERO, team)


@pytest.mark.parametrize(
    ("movement_type", "expected"),
    [
        (
            "orthogonal",
            {
                (3, 4), (5, 4), (4, 3), (4, 5),
            },
        ),
        (
            "diagonal",
            {
                (3, 3), (3, 5), (5, 3), (5, 5),
            },
        ),
        (
            "adjacent",
            {
                (3, 3), (3, 4), (3, 5),
                (4, 3),         (4, 5),
                (5, 3), (5, 4), (5, 5),
            },
        ),
        (
            "knight",
            {
                (2, 3), (2, 5), (3, 2), (3, 6),
                (5, 2), (5, 6), (6, 3), (6, 5),
            },
        ),
    ],
)
def test_synthetic_hero_compiles_standard_movement_geometries(
    monkeypatch, movement_type: str, expected: set[tuple[int, int]]
):
    piece = _piece(monkeypatch, {"movement": {"type": movement_type}})
    board = _board()

    assert set(piece.get_valid_moves(4, 4, board)) == expected


def test_synthetic_hero_uses_max_steps_for_sliding_movement(monkeypatch):
    piece = _piece(
        monkeypatch,
        {"movement": {"type": "orthogonal", "max_steps": 3}},
    )

    moves = set(piece.get_valid_moves(4, 4, _board()))

    assert moves == {
        (1, 4), (2, 4), (3, 4),
        (5, 4), (6, 4), (7, 4),
        (4, 1), (4, 2), (4, 3),
        (4, 5), (4, 6), (4, 7),
    }


@pytest.mark.parametrize("blocker_team", ["brancas", "pretas"])
def test_non_ghost_movement_stops_at_any_occupied_square(
    monkeypatch, blocker_team: str
):
    piece = _piece(
        monkeypatch,
        {"movement": {"type": "diagonal", "max_steps": 3}},
    )
    board = _board()
    board[4][4] = piece
    board[3][3] = criar_peca_por_nome("Bone", blocker_team)

    moves = set(piece.get_valid_moves(4, 4, board))

    assert (3, 3) not in moves
    assert (2, 2) not in moves
    assert (1, 1) not in moves


def test_ghost_movement_passes_over_allies_and_enemies_but_never_lands_on_them(
    monkeypatch,
):
    piece = _piece(
        monkeypatch,
        {
            "movement": {
                "type": "diagonal",
                "max_steps": 3,
                "ghost_move": True,
            }
        },
    )
    board = _board()
    board[4][4] = piece
    board[3][3] = criar_peca_por_nome("Bone", "brancas")
    board[2][2] = criar_peca_por_nome("Bone", "pretas")

    moves = set(piece.get_valid_moves(4, 4, board))

    assert (3, 3) not in moves
    assert (2, 2) not in moves
    assert (1, 1) in moves


def test_synthetic_movement_is_clipped_to_rectangular_board_dimensions(
    monkeypatch,
):
    piece = _piece(
        monkeypatch,
        {
            "movement": {
                "type": "ray",
                "dirs": [[0, 1], [1, 0], [1, 1]],
            }
        },
    )
    board = _board(rows=6, cols=10)

    moves = set(piece.get_valid_moves(0, 0, board))

    assert moves
    assert all(0 <= row < 6 and 0 <= col < 10 for row, col in moves)
    assert (0, 9) in moves
    assert (5, 0) in moves
    assert (5, 5) in moves


def test_ice_stops_synthetic_sliding_movement_before_the_affected_square(
    monkeypatch,
):
    piece = _piece(
        monkeypatch,
        {"movement": {"type": "orthogonal", "max_steps": 4}},
    )
    board = _board()
    effects = _effects()
    effects[4][3] = {"type": "ice"}

    moves = set(piece.get_valid_moves(4, 1, board, effects))

    assert (4, 2) in moves
    assert (4, 3) not in moves
    assert (4, 4) not in moves
    assert (4, 5) not in moves


def test_forward_cone_is_mirrored_for_the_two_teams(monkeypatch):
    behavior = {
        "forward_dir_by_team": True,
        "movement": {
            "type": "forward_cone",
            "deltas": [[1, 0], [1, 1], [1, -1]],
        },
    }
    white_piece = _piece(monkeypatch, behavior, "brancas")
    black_piece = _piece(monkeypatch, behavior, "pretas")
    board = _board()

    white_moves = set(white_piece.get_valid_moves(4, 4, board))
    black_moves = set(black_piece.get_valid_moves(4, 4, board))

    assert white_moves == {(3, 4), (3, 3), (3, 5)}
    assert black_moves == {(5, 4), (5, 3), (5, 5)}


def test_synthetic_attack_respects_minimum_range_and_ghost_attack(
    monkeypatch,
):
    piece = _piece(
        monkeypatch,
        {
            "attack": {
                "type": "ray",
                "dirs": [[0, 1]],
                "min_steps": 2,
                "ghost_attack": True,
            }
        },
    )
    board = _board()
    board[4][4] = piece
    board[4][5] = criar_peca_por_nome("Bone", "brancas")
    board[4][6] = criar_peca_por_nome("Bone", "pretas")

    attacks = set(piece.get_valid_attacks(4, 4, board))

    assert (4, 5) not in attacks
    assert (4, 6) in attacks


def test_attack_geometry_declared_as_spell_does_not_leak_into_normal_attacks(
    monkeypatch,
):
    spell_name = "synthetic_bolt"
    piece = _piece(
        monkeypatch,
        {
            "attack": {
                "type": "orthogonal",
                "max_steps": 2,
                "attack_action": "spell",
                "spell_name": spell_name,
            },
        },
        spells=[spell_name],
    )
    board = _board()
    board[4][4] = piece
    board[4][5] = criar_peca_por_nome("Bone", "pretas")

    assert piece.get_valid_attacks(4, 4, board) == []
    assert piece.get_valid_spells(4, 4, board) == [
        {"target": (4, 5), "spell_type": spell_name}
    ]


def test_stunned_synthetic_hero_cannot_generate_component_actions(monkeypatch):
    piece = _piece(
        monkeypatch,
        {
            "movement": {"type": "orthogonal", "max_steps": 2},
            "attack": {"type": "orthogonal", "max_steps": 2},
        },
    )
    piece.stun_timer = 1

    assert piece.get_valid_moves(4, 4, _board()) == []
    assert piece.get_valid_attacks(4, 4, _board()) == []


def test_sliding_movement_respects_configured_minimum_range(monkeypatch):
    piece = _piece(
        monkeypatch,
        {
            "movement": {
                "type": "ray",
                "dirs": [[0, 1]],
                "min_steps": 3,
            }
        },
    )

    moves = set(piece.get_valid_moves(4, 1, _board()))

    assert (4, 2) not in moves
    assert (4, 3) not in moves
    assert (4, 4) in moves


def test_invalid_movement_range_is_rejected_during_hero_construction(monkeypatch):
    with pytest.raises((TypeError, ValueError, RuntimeError)):
        _piece(
            monkeypatch,
            {
                "movement": {
                    "type": "orthogonal",
                    "max_steps": -1,
                }
            },
        )


def test_all_generated_synthetic_moves_stay_inside_every_rectangular_board_edge(
    monkeypatch,
):
    piece = _piece(
        monkeypatch,
        {
            "movement": {
                "type": "ray",
                "dirs": [
                    [-1, -1], [-1, 0], [-1, 1],
                    [0, -1],             [0, 1],
                    [1, -1],  [1, 0],   [1, 1],
                ],
            }
        },
    )
    board = _board(rows=6, cols=10)

    for row in range(6):
        for col in range(10):
            moves = piece.get_valid_moves(row, col, board)
            assert all(
                0 <= target_row < 6 and 0 <= target_col < 10
                for target_row, target_col in moves
            ), f"out-of-bounds move generated from {(row, col)}: {moves}"


@pytest.mark.parametrize(
    ("movement_type", "expected"),
    [
        (
            "orthogonal",
            {
                (2, 4), (6, 4), (4, 2), (4, 6),
                (1, 4), (7, 4), (4, 1), (4, 7),
            },
        ),
        (
            "diagonal",
            {
                (2, 2), (2, 6), (6, 2), (6, 6),
                (1, 1), (1, 7), (7, 1), (7, 7),
            },
        ),
        (
            "adjacent",
            {
                (2, 2), (2, 4), (2, 6),
                (4, 2),         (4, 6),
                (6, 2), (6, 4), (6, 6),
                (1, 1), (1, 4), (1, 7),
                (4, 1),         (4, 7),
                (7, 1), (7, 4), (7, 7),
            },
        ),
    ],
)
def test_minimum_movement_range_applies_to_standard_geometries(
    monkeypatch, movement_type: str, expected: set[tuple[int, int]]
):
    piece = _piece(
        monkeypatch,
        {
            "movement": {
                "type": movement_type,
                "max_steps": 3,
                "min_steps": 2,
            }
        },
    )

    assert set(piece.get_valid_moves(4, 4, _board())) == expected


def test_minimum_movement_range_applies_to_forward_cone(monkeypatch):
    piece = _piece(
        monkeypatch,
        {
            "forward_dir_by_team": True,
            "movement": {
                "type": "forward_cone",
                "max_steps": 3,
                "min_steps": 2,
                "deltas": [[1, -1], [1, 0], [1, 1]],
            },
        },
        "pretas",
    )

    assert set(piece.get_valid_moves(4, 4, _board())) == {
        (6, 2), (6, 4), (6, 6),
        (7, 1), (7, 4), (7, 7),
    }


def test_minimum_movement_range_greater_than_maximum_is_rejected(monkeypatch):
    with pytest.raises(RuntimeError, match="min_steps"):
        _piece(
            monkeypatch,
            {
                "movement": {
                    "type": "orthogonal",
                    "max_steps": 2,
                    "min_steps": 3,
                }
            },
        )
