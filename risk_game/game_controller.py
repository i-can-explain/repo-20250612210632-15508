"""
Game Controller: orchestrates the full Risk game loop.
Manages phase transitions, player turns, setup, and victory checks.
Both human and AI players go through the same controller interface.
"""

import time
from typing import Dict, Optional
from .game_engine import GameState, Phase, GameSettings
from .ai_agent import AIAgent
from .human_player import HumanPlayer
from .display import (
    console, print_full_status, print_map_view,
    print_territory_details, render_game_header
)
from .logger import get_logger, log_game_event, print_log_file_paths
from rich.rule import Rule
from rich.panel import Panel

log = get_logger("GameController")


class GameController:
    """
    Manages the full game lifecycle:
    - Setup (territory claiming + initial army placement)
    - Main loop (reinforce -> attack -> fortify)
    - Victory detection
    """

    def __init__(self, state: GameState):
        self.state = state
        self.agents: Dict[str, AIAgent | HumanPlayer] = {}
        self._setup_agents()

    def _setup_agents(self):
        for pid, player in self.state.players.items():
            if player.is_ai:
                self.agents[pid] = AIAgent(pid, self.state.settings.ai_difficulty)
                log.info(f"AI agent created for {player.name} (difficulty: {self.state.settings.ai_difficulty})")
            else:
                self.agents[pid] = HumanPlayer(pid)
                log.info(f"Human player interface created for {player.name}")

    def run(self):
        """Run the full game from start to finish."""
        print_log_file_paths()
        log_game_event("GAME_START", f"Game starting with {self.state.settings.num_players} players",
                       ai_players=self.state.settings.ai_players,
                       territories=len(self.state.territories))

        console.print(render_game_header(self.state))
        console.print(f"[bold]Map:[/bold] {self.state.map_def.get('map_description', 'Custom map')}")
        console.print(f"[bold]Territories:[/bold] {len(self.state.territories)} | "
                      f"[bold]Continents:[/bold] {len(self.state.map_def['continents'])} | "
                      f"[bold]Players:[/bold] {self.state.settings.num_players}")

        # Setup phase
        self._run_setup()
        if self.state.check_winner():
            self._end_game()
            return

        # Main game loop
        self.state.phase = Phase.REINFORCE
        self.state.turn_number = 1

        while True:
            winner = self.state.check_winner()
            if winner:
                break

            current_pid = self.state.current_player
            player = self.state.players[current_pid]

            if player.eliminated:
                self.state.advance_player()
                continue

            console.print(Rule(
                f"[bold]Turn {self.state.turn_number} — Round {self.state.round_number} — "
                f"{player.name}{'[yellow](AI)[/yellow]' if player.is_ai else '[cyan](Human)[/cyan]'}[/bold]"
            ))
            print_full_status(self.state)

            self._run_turn(current_pid)

            winner = self.state.check_winner()
            if winner:
                break

            self.state.advance_player()
            self.state.turn_number += 1

        self._end_game()

    def _run_setup(self):
        """
        Setup phase: players take turns claiming territories and placing armies.
        If all territories are unclaimed, they claim one at a time.
        """
        log.info("Starting setup phase")
        self.state.phase = Phase.SETUP

        # Check if we should auto-distribute
        unclaimed = [tid for tid, t in self.state.territories.items() if t.owner is None]
        total_territories = len(self.state.territories)
        active_players = self.state.get_active_players()

        if not active_players:
            return

        console.print(Rule("[bold yellow]SETUP PHASE[/bold yellow]"))
        console.print(f"[dim]Players will take turns claiming territories and placing initial armies.[/dim]\n")

        # Round 1: claim all territories
        round_num = 0
        while True:
            unclaimed = [tid for tid, t in self.state.territories.items() if t.owner is None]
            if not unclaimed:
                break

            round_num += 1
            for pid in active_players:
                unclaimed = [tid for tid, t in self.state.territories.items() if t.owner is None]
                if not unclaimed:
                    break
                player = self.state.players[pid]
                if player.armies_to_place <= 0:
                    continue

                agent = self.agents[pid]
                if player.is_ai:
                    tid = agent.decide_setup_placement(self.state)
                    if tid:
                        self.state.setup_place_army(pid, tid)
                else:
                    console.print(f"\n[bold cyan]{player.name}[/bold cyan] — Claim a territory:")
                    tid = agent.decide_setup_placement(self.state)
                    if tid:
                        self.state.setup_place_army(pid, tid)

        # Round 2+: place remaining armies on owned territories
        log.info("All territories claimed, placing remaining armies...")
        while any(p.armies_to_place > 0 and not p.eliminated for p in self.state.players.values()):
            for pid in active_players:
                player = self.state.players[pid]
                while player.armies_to_place > 0:
                    agent = self.agents[pid]
                    if player.is_ai:
                        tid = agent.decide_setup_placement(self.state)
                        if tid:
                            self.state.setup_place_army(pid, tid)
                        else:
                            # Fallback: place on random owned territory
                            import random
                            owned = [t for t in self.state.territories.values() if t.owner == pid]
                            if owned:
                                self.state.setup_place_army(pid, random.choice(owned).id)
                            else:
                                player.armies_to_place = 0
                    else:
                        tid = agent.decide_setup_placement(self.state)
                        if tid:
                            self.state.setup_place_army(pid, tid)
                        else:
                            player.armies_to_place = 0
                    break  # One placement per turn in this simplified setup

        log.info("Setup complete")
        print_full_status(self.state)

    def _run_turn(self, player_id: str):
        """Run a full turn for one player: cards/reinforce -> attack -> fortify."""
        player = self.state.players[player_id]
        agent = self.agents[player_id]
        self.state.conquered_this_turn = False

        # --- REINFORCE phase ---
        self.state.phase = Phase.REINFORCE
        armies = self.state.count_reinforcements(player_id)
        player.armies_to_place = armies
        log_game_event("TURN_START", f"{player.name}'s turn begins",
                       player=player_id, reinforcements=armies)

        # Card trade (optional, or mandatory if 5+ cards)
        if self.state.settings.cards_enabled:
            trade_indices = agent.decide_card_trade(self.state)
            if trade_indices:
                try:
                    bonus = self.state.trade_cards(player_id, trade_indices)
                    console.print(f"[bold green]{player.name} traded cards for {bonus} bonus armies![/bold green]")
                except Exception as e:
                    log.warning(f"Card trade failed: {e}")

        console.print(f"\n[bold]{player.name}[/bold] reinforces with [bold green]{player.armies_to_place}[/bold green] armies.")

        placements = agent.decide_reinforcements(self.state)
        for p in placements:
            self.state.reinforce_place(player_id, p["territory_id"], p["armies"])

        # Safety: if armies_to_place > 0, place them somewhere
        if player.armies_to_place > 0:
            owned = [t for t in self.state.territories.values() if t.owner == player_id]
            if owned:
                import random
                t = random.choice(owned)
                self.state.reinforce_place(player_id, t.id, player.armies_to_place)

        # --- ATTACK phase ---
        self.state.phase = Phase.ATTACK
        log_game_event("PHASE", f"{player.name} enters attack phase", player=player_id)

        if player.is_ai:
            # AI agent runs COT + decides attacks in one call (attacks are executed inside)
            agent.decide_attacks(self.state)
        else:
            agent.decide_attacks(self.state)

        # Draw card if territory was captured
        if self.state.conquered_this_turn and self.state.settings.cards_enabled:
            self.state.draw_card(player_id)

        if self.state.check_winner():
            return

        # --- FORTIFY phase ---
        self.state.phase = Phase.FORTIFY
        log_game_event("PHASE", f"{player.name} enters fortify phase", player=player_id)

        fortify = agent.decide_fortify(self.state)
        if fortify:
            success = self.state.fortify_connected(
                player_id, fortify["from"], fortify["to"], fortify["count"]
            )
            if not success:
                log.warning(f"Fortify failed for {player.name}: {fortify}")

        log_game_event("TURN_END", f"{player.name}'s turn ends", player=player_id)

    def _end_game(self):
        """Display end-of-game summary."""
        console.print(Rule("[bold magenta]GAME OVER[/bold magenta]"))
        print_full_status(self.state)

        if self.state.winner:
            winner = self.state.players[self.state.winner]
            wc = f"bold {'red' if self.state.winner == '1' else 'blue' if self.state.winner == '2' else 'green'}"
            territories = sum(1 for t in self.state.territories.values() if t.owner == self.state.winner)
            armies = sum(t.armies for t in self.state.territories.values() if t.owner == self.state.winner)
            console.print(Panel(
                f"[{wc}]{winner.name}[/{wc}] wins!\n"
                f"Territories: {territories} | Total armies: {armies}\n"
                f"Final turn: {self.state.turn_number} | Rounds: {self.state.round_number}",
                title="[bold magenta]Winner![/bold magenta]",
                border_style="magenta",
            ))

        print_log_file_paths()
        log_game_event("GAME_END", "Game complete", turns=self.state.turn_number,
                       rounds=self.state.round_number, winner=self.state.winner)
