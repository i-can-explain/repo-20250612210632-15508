#!/usr/bin/env python3
"""
Risk: AI Map Generator
======================
Upload any map image → Gemini AI segments it into Risk territories (water = impassable)
→ Play a full Risk game with configurable AI/human players.

Usage:
    python main.py                          # Interactive setup wizard
    python main.py --map path/to/map.jpg    # Use specific map image
    python main.py --demo                   # Run an AI-vs-AI demo (no image needed)
    python main.py --help                   # Show all options

Log files are written to ./logs/ — AI chain-of-thought is in ai_cot_*.log
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.prompt import Confirm

from risk_game.game_engine import GameState, GameSettings, PLAYER_COLORS, PLAYER_NAMES
from risk_game.game_controller import GameController
from risk_game.map_analyzer import analyze_map
from risk_game.display import console, prompt_int, prompt_text
from risk_game.logger import get_logger, log_game_event, print_log_file_paths

log = get_logger("Main")

DEMO_MAP_DEF = {
    "territories": [
        {"id": "north_land", "name": "North Land", "continent": "northern", "color": "red", "center_x": 0.2, "center_y": 0.15},
        {"id": "east_reach", "name": "East Reach", "continent": "eastern", "color": "blue", "center_x": 0.75, "center_y": 0.2},
        {"id": "central_plains", "name": "Central Plains", "continent": "central", "color": "green", "center_x": 0.5, "center_y": 0.45},
        {"id": "west_hills", "name": "West Hills", "continent": "northern", "color": "yellow", "center_x": 0.15, "center_y": 0.5},
        {"id": "south_coast", "name": "South Coast", "continent": "southern", "color": "orange", "center_x": 0.45, "center_y": 0.82},
        {"id": "east_bay", "name": "East Bay", "continent": "eastern", "color": "purple", "center_x": 0.85, "center_y": 0.65},
        {"id": "high_mountain", "name": "High Mountain", "continent": "central", "color": "cyan", "center_x": 0.6, "center_y": 0.3},
        {"id": "lowlands", "name": "Lowlands", "continent": "southern", "color": "lime", "center_x": 0.3, "center_y": 0.7},
        {"id": "iron_coast", "name": "Iron Coast", "continent": "northern", "color": "teal", "center_x": 0.05, "center_y": 0.3},
        {"id": "golden_vale", "name": "Golden Vale", "continent": "central", "color": "gold", "center_x": 0.65, "center_y": 0.6},
        {"id": "dark_forest", "name": "Dark Forest", "continent": "northern", "color": "brown", "center_x": 0.35, "center_y": 0.25},
        {"id": "desert_waste", "name": "Desert Waste", "continent": "southern", "color": "coral", "center_x": 0.7, "center_y": 0.85},
    ],
    "water_regions": [
        {"id": "great_sea", "name": "Great Sea", "center_x": 0.5, "center_y": 0.05},
        {"id": "inland_lake", "name": "Inland Lake", "center_x": 0.5, "center_y": 0.55},
    ],
    "continents": [
        {"id": "northern", "name": "The North", "bonus_armies": 3, "territories": ["north_land", "west_hills", "iron_coast", "dark_forest"]},
        {"id": "eastern", "name": "East Reaches", "bonus_armies": 2, "territories": ["east_reach", "east_bay"]},
        {"id": "central", "name": "Central Realm", "bonus_armies": 4, "territories": ["central_plains", "high_mountain", "golden_vale"]},
        {"id": "southern", "name": "The South", "bonus_armies": 3, "territories": ["south_coast", "lowlands", "desert_waste"]},
    ],
    "adjacencies": [
        ["north_land", "dark_forest"], ["north_land", "iron_coast"], ["north_land", "east_reach"],
        ["dark_forest", "iron_coast"], ["dark_forest", "central_plains"], ["dark_forest", "west_hills"],
        ["east_reach", "high_mountain"], ["east_reach", "east_bay"],
        ["central_plains", "high_mountain"], ["central_plains", "west_hills"],
        ["central_plains", "lowlands"], ["central_plains", "golden_vale"],
        ["high_mountain", "east_bay"], ["high_mountain", "golden_vale"],
        ["west_hills", "iron_coast"], ["west_hills", "lowlands"],
        ["south_coast", "lowlands"], ["south_coast", "desert_waste"],
        ["lowlands", "golden_vale"], ["golden_vale", "east_bay"],
        ["golden_vale", "desert_waste"],
    ],
    "map_description": "Demo fantasy map: 12 territories across 4 continents, separated by the Great Sea and Inland Lake (impassable water).",
}


def print_banner():
    console.print(Panel(
        "[bold bright_blue]Risk: AI Map Generator[/bold bright_blue]\n"
        "[dim]Upload any map → Gemini AI carves it into territories → Play Risk with AI/Human players[/dim]\n"
        "[dim]Water regions are auto-detected and made impassable. AI agents use chain-of-thought reasoning.[/dim]",
        border_style="bright_blue",
    ))


def setup_wizard() -> dict:
    """Interactive setup wizard. Returns config dict."""
    console.print(Rule("[bold]Game Setup[/bold]"))

    config = {}

    # Map image
    console.print("\n[bold cyan]Step 1: Map Image[/bold cyan]")
    console.print("Provide a path to a map image (JPG/PNG), or press Enter to use the built-in demo map.")
    map_path = prompt_text("Map image path (or Enter for demo): ", "")
    config["map_path"] = map_path if map_path and Path(map_path).exists() else None

    if config["map_path"]:
        console.print(f"[green]Using map: {config['map_path']}[/green]")
        config["user_instructions"] = prompt_text(
            "Any instructions for map segmentation? (e.g. 'divide into 6 regions', or Enter to skip): ", ""
        )
        config["num_territories"] = prompt_int("Target number of territories?", 6, 100, default=30)
    else:
        console.print("[yellow]Using built-in demo map (12 territories)[/yellow]")
        config["num_territories"] = 12

    # Players
    console.print("\n[bold cyan]Step 2: Players[/bold cyan]")
    num_players = prompt_int("How many players? (2-6)", 2, 6, default=2)
    config["num_players"] = num_players

    ai_players = []
    for i in range(num_players):
        pid = str(i + 1)
        name = PLAYER_NAMES[i] if i < len(PLAYER_NAMES) else f"Player{i+1}"
        is_ai = Confirm.ask(f"  Is [bold]{name}[/bold] an AI player?", default=(i > 0))
        if is_ai:
            ai_players.append(pid)
    config["ai_players"] = ai_players

    # AI settings
    if ai_players:
        console.print("\n[bold cyan]Step 3: AI Settings[/bold cyan]")
        difficulty_map = {"1": "easy", "2": "normal", "3": "hard"}
        console.print("  AI Difficulty: [1] Easy  [2] Normal  [3] Hard")
        d = prompt_text("Choose (1-3, default 2): ", "2")
        config["ai_difficulty"] = difficulty_map.get(d, "normal")

    # Game settings
    console.print("\n[bold cyan]Step 4: Game Settings[/bold cyan]")
    config["cards_enabled"] = Confirm.ask("  Enable territory cards?", default=True)
    config["max_turns"] = prompt_int("Max turns (0 = unlimited)", 0, 1000, default=200)

    return config


def build_game(config: dict) -> GameController:
    """Build a GameController from a config dict."""
    # Get or build map definition
    if config.get("map_path"):
        log.info(f"Analyzing map image: {config['map_path']}")
        map_def = analyze_map(
            image_path=config["map_path"],
            user_instructions=config.get("user_instructions", ""),
            num_territories=config.get("num_territories", 30),
        )
        # Save map definition for inspection
        map_out = Path("logs") / "last_map_definition.json"
        with open(map_out, "w") as f:
            json.dump(map_def, f, indent=2)
        log.info(f"Map definition saved to {map_out}")
    else:
        map_def = DEMO_MAP_DEF
        log.info("Using built-in demo map")

    settings = GameSettings(
        num_players=config["num_players"],
        ai_players=config.get("ai_players", []),
        ai_difficulty=config.get("ai_difficulty", "normal"),
        cards_enabled=config.get("cards_enabled", True),
        max_turns=config.get("max_turns", 200),
    )

    state = GameState(map_def, settings)
    return GameController(state)


def main():
    parser = argparse.ArgumentParser(
        description="Risk: AI Map Generator — Play Risk on any map image with AI opponents",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--map", "-m", type=str, help="Path to map image (JPG/PNG/GIF/WebP)")
    parser.add_argument("--players", "-p", type=int, default=None, help="Number of players (2-6)")
    parser.add_argument("--ai", type=str, default=None,
                        help="Comma-separated player IDs that are AI (e.g. '1,2,3')")
    parser.add_argument("--difficulty", choices=["easy", "normal", "hard"], default="normal",
                        help="AI difficulty level")
    parser.add_argument("--territories", "-t", type=int, default=30,
                        help="Target number of territories when analyzing map")
    parser.add_argument("--instructions", "-i", type=str, default="",
                        help="Map segmentation instructions for the AI")
    parser.add_argument("--no-cards", action="store_true", help="Disable territory cards")
    parser.add_argument("--max-turns", type=int, default=200, help="Maximum turns (0=unlimited)")
    parser.add_argument("--demo", action="store_true", help="Run AI-vs-AI demo with built-in map")
    parser.add_argument("--load-map", type=str, help="Load a previously saved map definition JSON")
    args = parser.parse_args()

    print_banner()

    try:
        if args.demo:
            # Quick demo: 2 AI players on built-in map
            log.info("Running demo mode: 2 AI players, built-in map")
            config = {
                "map_path": None,
                "num_players": 2,
                "ai_players": ["1", "2"],
                "ai_difficulty": "normal",
                "cards_enabled": True,
                "max_turns": 100,
                "num_territories": 12,
            }
        elif args.map or args.players:
            # CLI args mode
            num_players = args.players or 2
            ai_list = [x.strip() for x in args.ai.split(",")] if args.ai else [str(i+1) for i in range(1, num_players)]
            config = {
                "map_path": args.map,
                "num_players": num_players,
                "ai_players": ai_list,
                "ai_difficulty": args.difficulty,
                "cards_enabled": not args.no_cards,
                "max_turns": args.max_turns,
                "num_territories": args.territories,
                "user_instructions": args.instructions,
            }
            if args.load_map:
                with open(args.load_map) as f:
                    config["_preloaded_map"] = json.load(f)
        else:
            # Interactive wizard
            config = setup_wizard()

        if "_preloaded_map" in config:
            map_def = config.pop("_preloaded_map")
            settings = GameSettings(
                num_players=config["num_players"],
                ai_players=config.get("ai_players", []),
                ai_difficulty=config.get("ai_difficulty", "normal"),
                cards_enabled=config.get("cards_enabled", True),
                max_turns=config.get("max_turns", 200),
            )
            state = GameState(map_def, settings)
            controller = GameController(state)
        else:
            controller = build_game(config)

        controller.run()

    except KeyboardInterrupt:
        console.print("\n[yellow]Game interrupted.[/yellow]")
        print_log_file_paths()
        sys.exit(0)
    except Exception as e:
        log.exception(f"Fatal error: {e}")
        console.print(f"[bold red]Fatal error:[/bold red] {e}")
        raise


if __name__ == "__main__":
    main()
