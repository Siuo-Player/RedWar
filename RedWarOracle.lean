import RedWarInvariants

open RedWar

def boolString (value : Bool) : String :=
  if value then "true" else "false"

def parseNatArgument (raw : String) : IO Nat :=
  match raw.toNat? with
  | some value => pure value
  | none => throw <| IO.userError s!"Expected a non-negative integer, got {raw}"

def parseTeam (raw : String) : Option Team :=
  match raw with
  | "white" | "brancas" => some .White
  | "black" | "pretas" => some .Black
  | _ => none

def parseTeamArgument (raw : String) : IO Team :=
  match parseTeam raw with
  | some team => pure team
  | none => throw <| IO.userError s!"Unknown team: {raw}"

def runOracle (args : List String) : IO String := do
  match args with
  | ["can-act", rawTimer] =>
      let timer ← parseNatArgument rawTimer
      pure (boolString (RedWar.canAct timer))
  | ["may-act", rawActive, rawActor] =>
      let active ← parseTeamArgument rawActive
      let actor ← parseTeamArgument rawActor
      pure (boolString (RedWar.mayAct active actor))
  | ["is-enemy", rawActor, rawTarget] =>
      let actor ← parseTeamArgument rawActor
      let target ← parseTeamArgument rawTarget
      pure (boolString (RedWar.isEnemy actor target))
  | ["attack-result", rawTimer] =>
      let timer ← parseNatArgument rawTimer
      let defender : RedWar.Piece := {
        name := "oracle-defender"
        team := .Black
        cost := 0
        stunTimer := timer
      }
      match RedWar.resolveAttackOnDefender defender with
      | .Stunned => pure "stunned"
      | .Eliminated => pure "eliminated"
  | _ =>
      throw <| IO.userError
        "Usage: redwar-oracle can-act N | may-act TEAM TEAM | is-enemy TEAM TEAM | attack-result N"

def main (args : List String) : IO Unit := do
  let output ← runOracle args
  IO.println output
