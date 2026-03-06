"""
Human player input handler — mirrors the AI agent interface so the game
controller can treat both players identically.
"""

from typing import List, Optional, Dict, Any
from .game_engine import GameState, Phase
from .display import (
    console, print_full_status, print_map_view, print_territory_details,
    prompt_player_action, prompt_int, prompt_text
)
from .logger import get_logger, log_game_event

log = get_logger("HumanPlayer")


class HumanPlayer:
    def __init__(self, player_id: str):
        self.player_id = player_id

    def decide_setup_placement(self, state: GameState) -> Optional[str]:
        """Human chooses a territory during setup."""
        print_map_view(state)
        player = state.players[self.player_id]
        unclaimed = [tid for tid, t in state.territories.items() if t.owner is None]
        owned = [tid for tid, t in state.territories.items() if t.owner == self.player_id]

        console.print(f"\n[bold green]{player.name}[/bold green] — Setup phase. Armies to place: [bold]{player.armies_to_place}[/bold]")

        candidates = unclaimed + owned
        if not candidates:
            return None

        choices = []
        for tid in candidates[:20]:
            t = state.territories[tid]
            status = "(unclaimed)" if t.owner is None else f"(owned, {t.armies} armies)"
            choices.append(f"{t.name} [{tid}] {status}")

        chosen = prompt_player_action("Choose territory to place army:", choices)
        if chosen == "skip":
            # Auto-choose first unclaimed or first owned
            return unclaimed[0] if unclaimed else (owned[0] if owned else None)

        # Extract territory ID from choice string
        import re
        match = re.search(r"\[(\w+)\]", chosen)
        if match:
            return match.group(1)
        return unclaimed[0] if unclaimed else None

    def decide_card_trade(self, state: GameState) -> Optional[List[int]]:
        """Human decides whether to trade cards."""
        player = state.players[self.player_id]
        options = state.get_card_trade_options(self.player_id)
        must_trade = len(player.cards) >= 5

        if not options:
            return None

        console.print(f"\n[bold]Cards in hand:[/bold] {[c.value for c in player.cards]}")
        console.print(f"Valid trade combinations: {len(options)}")

        if must_trade:
            console.print("[yellow]You MUST trade (5+ cards in hand)[/yellow]")

        choices = [str(opt) for opt in options[:5]]
        choices_display = [f"Trade cards at indices {opt}" for opt in options[:5]]

        if not must_trade:
            chosen = prompt_player_action("Trade cards for bonus armies?", choices_display + ["Don't trade"])
            if "Don't" in chosen or chosen == "skip":
                return None
        else:
            chosen = prompt_player_action("Choose card set to trade:", choices_display)

        # Parse chosen
        import re
        match = re.search(r"\[(\d+), (\d+), (\d+)\]", chosen)
        if match:
            return [int(match.group(1)), int(match.group(2)), int(match.group(3))]
        if options:
            return options[0]
        return None

    def decide_reinforcements(self, state: GameState) -> List[Dict[str, Any]]:
        """Human places reinforce armies."""
        print_map_view(state)
        print_territory_details(state, self.player_id)

        player = state.players[self.player_id]
        my_territories = {tid: t for tid, t in state.territories.items() if t.owner == self.player_id}
        placements = []
        remaining = player.armies_to_place

        console.print(f"\n[bold green]{player.name}[/bold green] — Reinforce phase. Armies to place: [bold]{remaining}[/bold]")

        while remaining > 0:
            choices = [
                f"{t.name} [{tid}] (currently {t.armies} armies)"
                for tid, t in sorted(my_territories.items(), key=lambda x: x[1].name)
            ]
            chosen = prompt_player_action(
                f"Place armies ({remaining} remaining). Choose territory:", choices
            )
            if chosen == "skip":
                # Auto-place remaining on highest-threat territory
                if my_territories:
                    best = max(
                        my_territories.values(),
                        key=lambda t: sum(1 for nid in state.get_neighbors(t.id)
                                         if state.territories[nid].owner != self.player_id)
                    )
                    placements.append({"territory_id": best.id, "armies": remaining})
                break

            import re
            match = re.search(r"\[(\w+)\]", chosen)
            if not match:
                continue
            tid = match.group(1)
            if tid not in my_territories:
                continue

            count = prompt_int(f"How many armies to place on {my_territories[tid].name}?", 1, remaining, default=remaining)
            placements.append({"territory_id": tid, "armies": count})
            remaining -= count

        return placements

    def decide_attacks(self, state: GameState) -> List[Dict[str, Any]]:
        """Human makes attack decisions. Returns list of attacks performed."""
        print_map_view(state)
        print_territory_details(state, self.player_id)

        player = state.players[self.player_id]
        attacks_done = []

        console.print(f"\n[bold green]{player.name}[/bold green] — Attack phase.")

        while True:
            # Build available attacks
            possible = []
            for tid, t in state.territories.items():
                if t.owner != self.player_id or t.armies < 2:
                    continue
                for nid in state.get_neighbors(tid):
                    nt = state.territories[nid]
                    if nt.owner != self.player_id:
                        possible.append((tid, nid))

            if not possible:
                console.print("[dim]No attacks possible.[/dim]")
                break

            choices = [
                f"Attack: {state.territories[a].name}({state.territories[a].armies}) → "
                f"{state.territories[d].name}({state.territories[d].armies}) "
                f"[owner: {state.players[state.territories[d].owner].name if state.territories[d].owner else 'None'}]"
                for a, d in possible[:15]
            ]
            chosen = prompt_player_action("Choose attack (or skip to end attacks):", choices)

            if chosen == "skip":
                break

            import re
            # Find the index of chosen in choices
            try:
                idx = choices.index(chosen)
                from_id, to_id = possible[idx]
            except ValueError:
                break

            max_dice = min(3, state.territories[from_id].armies - 1)
            dice = prompt_int(f"Attacker dice (1-{max_dice})?", 1, max_dice, default=max_dice)

            result = state.resolve_attack(from_id, to_id, dice)
            attacks_done.append({"from": from_id, "to": to_id, "dice": dice})

            console.print(
                f"[bold]Attack result:[/bold] "
                f"Attacker rolled {result.attacker_dice} | Defender rolled {result.defender_dice}\n"
                f"Attacker lost [red]{result.attacker_losses}[/red] | "
                f"Defender lost [red]{result.defender_losses}[/red] | "
                f"{'[green]TERRITORY CAPTURED![/green]' if result.territory_captured else '[dim]Defended.[/dim]'}"
            )

            if state.check_winner():
                return attacks_done

        return attacks_done

    def decide_fortify(self, state: GameState) -> Optional[Dict[str, Any]]:
        """Human decides on fortification."""
        print_map_view(state)
        player = state.players[self.player_id]

        console.print(f"\n[bold green]{player.name}[/bold green] — Fortify phase.")

        my_territories = {tid: t for tid, t in state.territories.items() if t.owner == self.player_id}
        if not my_territories:
            return None

        choices = [
            f"{t.name} [{tid}] ({t.armies} armies)"
            for tid, t in sorted(my_territories.items(), key=lambda x: x[1].name)
            if t.armies >= 2
        ]
        if not choices:
            return None

        chosen_from = prompt_player_action("Move armies FROM (or skip):", choices)
        if chosen_from == "skip":
            return None

        import re
        match = re.search(r"\[(\w+)\]", chosen_from)
        if not match:
            return None
        from_id = match.group(1)

        # Show connected territories
        # BFS to find connected owned territories
        visited = {from_id}
        queue = [from_id]
        connected = []
        while queue:
            curr = queue.pop()
            for nid in state.get_neighbors(curr):
                if nid not in visited and state.territories[nid].owner == self.player_id:
                    visited.add(nid)
                    connected.append(nid)
                    queue.append(nid)

        if not connected:
            console.print("[dim]No connected territories to move to.[/dim]")
            return None

        to_choices = [
            f"{state.territories[tid].name} [{tid}] ({state.territories[tid].armies} armies)"
            for tid in connected
        ]
        chosen_to = prompt_player_action("Move armies TO:", to_choices)
        if chosen_to == "skip":
            return None

        match = re.search(r"\[(\w+)\]", chosen_to)
        if not match:
            return None
        to_id = match.group(1)

        max_move = state.territories[from_id].armies - 1
        count = prompt_int(f"How many to move (1-{max_move})?", 1, max_move, default=1)
        return {"from": from_id, "to": to_id, "count": count}
