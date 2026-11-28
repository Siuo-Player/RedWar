/-!
# RedWar formal domain specification

These declarations model selected game rules independently of the Python/C++
implementations. A theorem here proves a property of this Lean model only.
Cross-implementation conformance is a separate obligation, handled initially
through differential/property-based tests and, later, explicit refinement work.
-/

namespace RedWar

inductive Team where
  | White
  | Black
  deriving DecidableEq, Repr

def Team.opponent : Team → Team
  | .White => .Black
  | .Black => .White

theorem opponent_involutive (team : Team) :
    team.opponent.opponent = team := by
  cases team <;> rfl

/-- A board position is parameterized by its dimensions rather than fixed at 8x8. -/
abbrev Position (rows cols : Nat) := Fin rows × Fin cols

theorem position_row_in_bounds {rows cols : Nat}
    (position : Position rows cols) :
    position.1.val < rows :=
  position.1.isLt

theorem position_column_in_bounds {rows cols : Nat}
    (position : Position rows cols) :
    position.2.val < cols :=
  position.2.isLt

structure Piece where
  name : String
  team : Team
  cost : Nat
  stunTimer : Nat
  deriving DecidableEq, Repr

abbrev Board (rows cols : Nat) := Position rows cols → Option Piece

structure GameState (rows cols : Nat) where
  board : Board rows cols
  activeTeam : Team
  turnCounter : Nat

/-- The active team is the only team allowed to submit an action. -/
def mayAct (activeTeam actorTeam : Team) : Bool :=
  decide (activeTeam = actorTeam)

theorem action_requires_active_team
    (activeTeam actorTeam : Team)
    (h : mayAct activeTeam actorTeam = true) :
    activeTeam = actorTeam := by
  unfold mayAct at h
  exact of_decide_eq_true h

theorem inactive_team_cannot_act
    (activeTeam actorTeam : Team)
    (h : activeTeam ≠ actorTeam) :
    mayAct activeTeam actorTeam = false := by
  simp [mayAct, h]

/-- A generic target square is valid when empty or occupied by an opposing unit.
    Action-specific rules decide whether an empty square represents movement,
    placement, or an invalid attack destination. -/
def isLegalTarget (actor : Piece) (target : Option Piece) : Bool :=
  match target with
  | none => true
  | some targetPiece => decide (targetPiece.team ≠ actor.team)

theorem no_friendly_target
    (actor target : Piece)
    (h_ally : actor.team = target.team) :
    isLegalTarget actor (some target) = false := by
  have h_same : target.team = actor.team := h_ally.symm
  simp [isLegalTarget, h_same]

/-- Team-only enemy relation, matching the engine's Piece.is_enemy contract. -/
def isEnemy (actorTeam targetTeam : Team) : Bool :=
  decide (actorTeam ≠ targetTeam)

theorem same_team_is_not_enemy (team : Team) :
    isEnemy team team = false := by
  simp [isEnemy]

theorem opposing_teams_are_enemies (team : Team) :
    isEnemy team team.opponent = true := by
  cases team <;> rfl

/-- A unit with a positive stun timer cannot act. -/
def canAct (stunTimer : Nat) : Bool :=
  stunTimer == 0

theorem stunned_piece_cannot_act
    (stunTimer : Nat)
    (h_stunned : stunTimer > 0) :
    canAct stunTimer = false := by
  simp [canAct, Nat.ne_of_gt h_stunned]

/-- The second hit against an already stunned defender eliminates it. -/
inductive AttackResult where
  | Stunned
  | Eliminated
  deriving DecidableEq, Repr

def resolveAttackOnDefender (defender : Piece) : AttackResult :=
  if defender.stunTimer > 0 then
    .Eliminated
  else
    .Stunned

theorem second_stun_eliminates
    (defender : Piece)
    (h_stunned : defender.stunTimer > 0) :
    resolveAttackOnDefender defender = .Eliminated := by
  simp [resolveAttackOnDefender, h_stunned]

/-- Draft validity is parameterized: the budget belongs to the game mode/configuration. -/
def isValidDraft (budget : Nat) (costs : List Nat) : Prop :=
  costs.sum ≤ budget

theorem valid_draft_remains_valid_with_larger_budget
    (budget largerBudget : Nat)
    (costs : List Nat)
    (h_budget : budget ≤ largerBudget)
    (h_valid : isValidDraft budget costs) :
    isValidDraft largerBudget costs := by
  unfold isValidDraft at *
  exact Nat.le_trans h_valid h_budget

/-- A single valid game has a winner and a loser; it has no draw result. -/
inductive GameResult where
  | Win
  | Loss
  deriving DecidableEq, Repr

/-- A paired comparison consists of two games with colors swapped. -/
inductive PairResult where
  | Victory
  | Draw
  | Defeat
  deriving DecidableEq, Repr

/-- One win and one loss across the color-swapped pair is a paired draw. -/
def classifyPair (firstGame secondGame : GameResult) : PairResult :=
  match firstGame, secondGame with
  | .Win, .Win => .Victory
  | .Loss, .Loss => .Defeat
  | _, _ => .Draw

theorem paired_result_is_order_independent
    (firstGame secondGame : GameResult) :
    classifyPair firstGame secondGame =
      classifyPair secondGame firstGame := by
  cases firstGame <;> cases secondGame <;> rfl

theorem paired_draw_iff_split_result
    (firstGame secondGame : GameResult) :
    classifyPair firstGame secondGame = .Draw ↔ firstGame ≠ secondGame := by
  cases firstGame <;> cases secondGame <;> simp [classifyPair]

theorem paired_victory_iff_two_wins
    (firstGame secondGame : GameResult) :
    classifyPair firstGame secondGame = .Victory ↔
      firstGame = .Win ∧ secondGame = .Win := by
  cases firstGame <;> cases secondGame <;> simp [classifyPair]

theorem paired_defeat_iff_two_losses
    (firstGame secondGame : GameResult) :
    classifyPair firstGame secondGame = .Defeat ↔
      firstGame = .Loss ∧ secondGame = .Loss := by
  cases firstGame <;> cases secondGame <;> simp [classifyPair]

end RedWar
