"""
Terminal display using Rich. Shows:
- ASCII art map with territory labels and army counts
- Player status table
- Game phase/turn info
- Live event feed
"""

from typing import Dict, Optional
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.columns import Columns
from rich.text import Text
from rich.rule import Rule
from rich import box
from rich.align import Align

from .game_engine import GameState, Phase, Player, Territory

console = Console()


PLAYER_RICH_COLORS = {
    "1": "bold red",
    "2": "bold blue",
    "3": "bold green",
    "4": "bold yellow",
    "5": "bold magenta",
    "6": "bold bright_cyan",
}

TERRITORY_COLOR_MAP = {
    "red": "red",
    "blue": "blue",
    "green": "green",
    "yellow": "yellow",
    "orange": "dark_orange",
    "purple": "magenta",
    "cyan": "cyan",
    "magenta": "magenta",
    "lime": "bright_green",
    "pink": "hot_pink",
    "teal": "teal",
    "coral": "salmon1",
    "gold": "gold1",
    "lavender": "medium_purple",
    "brown": "dark_orange3",
}


def _player_color(player_id: Optional[str]) -> str:
    if player_id is None:
        return "dim white"
    return PLAYER_RICH_COLORS.get(player_id, "white")


def render_map_ascii(state: GameState, width: int = 100) -> str:
    """
    Render a simple ASCII art map showing territories as grid cells.
    Places territories on a rough grid based on their center_x/center_y coordinates.
    """
    rows = 20
    cols = 50
    # Build grid
    grid = [[" " * 4 for _ in range(cols)] for _ in range(rows)]
    territory_positions = {}

    for tid, t in state.territories.items():
        col = int(t.center_x * (cols - 1))
        row = int(t.center_y * (rows - 1))
        col = max(0, min(cols - 1, col))
        row = max(0, min(rows - 1, row))
        territory_positions[tid] = (row, col)

    # Build text lines
    lines = []
    # Sort territories by position for display
    by_row: Dict[int, list] = {}
    for tid, (row, col) in territory_positions.items():
        by_row.setdefault(row, []).append((col, tid))

    for r in range(rows):
        line_parts = []
        if r in by_row:
            entries = sorted(by_row[r])
            for col, tid in entries:
                t = state.territories[tid]
                owner = t.owner
                name_short = t.name[:8]
                armies = t.armies
                owner_color = _player_color(owner)
                part = f"[{owner_color}]{name_short}({armies})[/{owner_color}]"
                line_parts.append(part)
        if line_parts:
            lines.append("  ".join(line_parts))

    return "\n".join(lines) if lines else "[dim]No territories to display[/dim]"


def render_player_table(state: GameState) -> Table:
    """Render a Rich table of player status."""
    table = Table(
        title="Players",
        box=box.ROUNDED,
        border_style="dim",
        header_style="bold",
        show_lines=True,
    )
    table.add_column("Player", style="bold", width=12)
    table.add_column("Type", width=8)
    table.add_column("Territories", justify="right", width=12)
    table.add_column("Armies", justify="right", width=8)
    table.add_column("Cards", justify="right", width=6)
    table.add_column("Continents", width=30)
    table.add_column("Status", width=12)

    for pid, player in state.players.items():
        color = _player_color(pid)
        territories = [t for t in state.territories.values() if t.owner == pid]
        total_armies = sum(t.armies for t in territories)

        continents_owned = []
        for cont in state.map_def["continents"]:
            if cont["territories"] and all(
                state.territories[tid].owner == pid
                for tid in cont["territories"]
                if tid in state.territories
            ):
                continents_owned.append(f"{cont['name']}(+{cont['bonus_armies']})")

        status = "[red]ELIMINATED[/red]" if player.eliminated else (
            f"[bold green]CURRENT[/bold green]" if pid == state.current_player else "waiting"
        )

        table.add_row(
            f"[{color}]{player.name}[/{color}]",
            "[yellow]AI[/yellow]" if player.is_ai else "[cyan]Human[/cyan]",
            str(len(territories)),
            str(total_armies),
            str(len(player.cards)),
            ", ".join(continents_owned) or "-",
            status,
        )
    return table


def render_territory_list(state: GameState, player_id: Optional[str] = None) -> Table:
    """Render a list of territories, optionally filtered to a player."""
    table = Table(
        title=f"Territories{' - ' + state.players[player_id].name if player_id else ''}",
        box=box.SIMPLE,
        border_style="dim",
        show_lines=False,
    )
    table.add_column("Territory", width=22)
    table.add_column("Owner", width=12)
    table.add_column("Armies", justify="right", width=7)
    table.add_column("Borders", width=40)

    territories = list(state.territories.values())
    if player_id:
        territories = [t for t in territories if t.owner == player_id]

    territories = sorted(territories, key=lambda t: (t.continent, t.name))

    for t in territories:
        owner = state.players[t.owner].name if t.owner else "[dim]Unclaimed[/dim]"
        owner_color = _player_color(t.owner)
        neighbors = state.get_neighbors(t.id)
        border_strs = []
        for nid in neighbors:
            nt = state.territories[nid]
            ncolor = _player_color(nt.owner)
            border_strs.append(f"[{ncolor}]{nt.name}({nt.armies})[/{ncolor}]")

        table.add_row(
            f"[{TERRITORY_COLOR_MAP.get(t.color, 'white')}]{t.name}[/]",
            f"[{owner_color}]{owner}[/]",
            str(t.armies),
            ", ".join(border_strs) if border_strs else "[dim]none[/dim]",
        )
    return table


def render_game_header(state: GameState) -> Panel:
    """Render the game header panel."""
    phase_colors = {
        Phase.SETUP: "yellow",
        Phase.DRAFT: "yellow",
        Phase.REINFORCE: "green",
        Phase.ATTACK: "red",
        Phase.FORTIFY: "blue",
        Phase.GAME_OVER: "bold magenta",
    }
    phase_color = phase_colors.get(state.phase, "white")
    current = state.players.get(state.current_player)
    player_str = ""
    if current:
        pc = _player_color(state.current_player)
        ptype = "[yellow]AI[/yellow]" if current.is_ai else "[cyan]Human[/cyan]"
        player_str = f" | Current: [{pc}]{current.name}[/{pc}] ({ptype})"

    if state.phase == Phase.GAME_OVER and state.winner:
        winner = state.players[state.winner]
        wc = _player_color(state.winner)
        content = f"[bold magenta]GAME OVER[/bold magenta] — [{wc}]{winner.name}[/{wc}] WINS!"
    else:
        content = (
            f"Phase: [{phase_color}]{state.phase.value.upper()}[/{phase_color}]"
            f" | Turn: [bold]{state.turn_number}[/bold]"
            f" | Round: {state.round_number}"
            f"{player_str}"
        )

    return Panel(content, title="[bold]Risk: AI Map Generator[/bold]", border_style="bright_blue")


def print_full_status(state: GameState):
    """Print a complete game status update to the terminal."""
    console.print(render_game_header(state))
    console.print(render_player_table(state))


def print_map_view(state: GameState):
    """Print the ASCII map view."""
    map_text = render_map_ascii(state)
    console.print(Panel(
        map_text,
        title="[bold]Map View[/bold]",
        border_style="dim green",
        subtitle="[dim]territory(armies)[/dim]",
    ))


def print_territory_details(state: GameState, player_id: Optional[str] = None):
    """Print territory details table."""
    console.print(render_territory_list(state, player_id))


def prompt_player_action(prompt: str, choices: list) -> str:
    """
    Prompt the human player to choose from a list of actions.
    Returns the chosen string.
    """
    console.print(f"\n[bold cyan]{prompt}[/bold cyan]")
    for i, choice in enumerate(choices):
        console.print(f"  [{i+1}] {choice}")
    console.print(f"  [0] Skip/Pass")

    while True:
        try:
            raw = console.input("[bold]> [/bold]").strip()
            if raw == "0" or raw.lower() in ("skip", "pass", "s", "p", ""):
                return "skip"
            idx = int(raw) - 1
            if 0 <= idx < len(choices):
                return choices[idx]
            console.print("[red]Invalid choice, try again.[/red]")
        except (ValueError, KeyboardInterrupt):
            return "skip"


def prompt_int(prompt: str, min_val: int, max_val: int, default: Optional[int] = None) -> int:
    """Prompt for an integer in a range."""
    default_str = f" (default: {default})" if default is not None else ""
    while True:
        try:
            raw = console.input(f"[bold cyan]{prompt} [{min_val}-{max_val}]{default_str}: [/bold cyan]").strip()
            if not raw and default is not None:
                return default
            val = int(raw)
            if min_val <= val <= max_val:
                return val
            console.print(f"[red]Please enter a number between {min_val} and {max_val}[/red]")
        except ValueError:
            if default is not None:
                return default
            console.print("[red]Please enter a valid number[/red]")
        except KeyboardInterrupt:
            return default if default is not None else min_val


def prompt_text(prompt: str, default: str = "") -> str:
    """Prompt for text input."""
    try:
        raw = console.input(f"[bold cyan]{prompt}[/bold cyan]").strip()
        return raw if raw else default
    except KeyboardInterrupt:
        return default
