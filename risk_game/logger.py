"""
Centralized logging system for the Risk game.
Logs to both console (via Rich) and rotating log files.
CoT (chain-of-thought) sessions are logged to a dedicated file.
"""

import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.text import Text

LOGS_DIR = Path("logs")
LOGS_DIR.mkdir(exist_ok=True)

_session_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
MAIN_LOG_FILE = LOGS_DIR / f"risk_game_{_session_timestamp}.log"
COT_LOG_FILE = LOGS_DIR / f"ai_cot_{_session_timestamp}.log"
GAME_LOG_FILE = LOGS_DIR / f"game_events_{_session_timestamp}.log"

# Rich console for terminal output
console = Console(highlight=True)
_cot_console = Console(file=open(COT_LOG_FILE, "a"), highlight=False, width=120)

# File handlers
_file_handler = logging.FileHandler(MAIN_LOG_FILE)
_file_handler.setLevel(logging.DEBUG)
_file_handler.setFormatter(
    logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s")
)

_game_handler = logging.FileHandler(GAME_LOG_FILE)
_game_handler.setLevel(logging.DEBUG)
_game_handler.setFormatter(
    logging.Formatter("%(asctime)s %(message)s")
)

_loggers = {}


def get_logger(name: str) -> logging.Logger:
    if name in _loggers:
        return _loggers[name]

    logger = logging.getLogger(f"risk.{name}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    # Rich terminal handler
    rich_handler = RichHandler(
        console=console,
        rich_tracebacks=True,
        show_path=False,
        markup=True,
    )
    rich_handler.setLevel(logging.INFO)
    logger.addHandler(rich_handler)

    # File handler
    logger.addHandler(_file_handler)

    _loggers[name] = logger
    return logger


# Dedicated game event logger (structured events)
_game_logger = logging.getLogger("risk.GAME")
_game_logger.setLevel(logging.DEBUG)
_game_logger.propagate = False
_game_logger.addHandler(_game_handler)
_game_logger.addHandler(_file_handler)


def log_game_event(event_type: str, message: str, **kwargs):
    """Log a structured game event."""
    extra = " | ".join(f"{k}={v}" for k, v in kwargs.items())
    full = f"[{event_type}] {message}"
    if extra:
        full += f" | {extra}"
    _game_logger.info(full)
    console.log(f"[dim]{full}[/dim]")


def log_cot_session(player_id: str, player_name: str, phase: str, turn: int, cot_text: str):
    """
    Log an AI Chain-of-Thought reasoning session.
    Written to both the COT log file and displayed in terminal.
    """
    timestamp = datetime.now().strftime("%H:%M:%S")
    header = f"[COT] Player {player_id} ({player_name}) | Phase: {phase} | Turn: {turn} | {timestamp}"

    # Write to COT log file
    _cot_console.print("=" * 80)
    _cot_console.print(header)
    _cot_console.print("-" * 80)
    _cot_console.print(cot_text)
    _cot_console.print("=" * 80)
    _cot_console.print()

    # Also write to main log file
    with open(MAIN_LOG_FILE, "a") as f:
        f.write(f"\n{'='*80}\n{header}\n{'-'*80}\n{cot_text}\n{'='*80}\n\n")

    # Display in terminal as a collapsible panel
    cot_panel = Panel(
        Text(cot_text, style="dim italic"),
        title=f"[bold cyan]AI CoT: {player_name} | {phase}[/bold cyan]",
        border_style="cyan",
        subtitle=f"[dim]{timestamp}[/dim]",
    )
    console.print(cot_panel)


def print_log_file_paths():
    """Print the paths to all log files for user reference."""
    console.print(f"\n[bold green]Log Files:[/bold green]")
    console.print(f"  Main log:       [cyan]{MAIN_LOG_FILE.absolute()}[/cyan]")
    console.print(f"  AI CoT log:     [cyan]{COT_LOG_FILE.absolute()}[/cyan]")
    console.print(f"  Game events:    [cyan]{GAME_LOG_FILE.absolute()}[/cyan]\n")
