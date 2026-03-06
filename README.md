# Risk: AI Map Generator

Upload any map image → Gemini AI segments it into Risk-style territories (water regions are auto-detected and made impassable) → Play a full game of Risk with configurable AI and human players.

## Features

- **Map Vision Analysis** — Gemini 3.1 Pro Preview analyzes any map image, divides land into territories, identifies water regions (oceans, seas, lakes) as impassable boundaries, groups territories into continents with bonuses, and determines adjacencies.
- **Full Risk Rules** — Setup, Reinforce, Attack (dice-based), Fortify, Territory Cards, Continent bonuses, player elimination.
- **AI Players with Chain-of-Thought** — Each AI player runs a full CoT reasoning session at the start of every phase (Reinforce/Attack/Fortify). CoT is logged visibly to `logs/ai_cot_*.log` and displayed in the terminal.
- **Equal Capabilities** — AI agents have identical action capabilities and the same game state perceptual stream as human players (map state is dynamically converted to a rich text representation and embedded in prompts).
- **Rich Terminal UI** — Live map view, player status table, territory list, event feed, all rendered with color via Rich.
- **Comprehensive Logging** — Three log files per session: main log, AI CoT log, and structured game events log.

## Quick Start

```bash
pip install -r requirements.txt

# Interactive setup wizard (image optional)
python main.py

# AI-vs-AI demo (no image needed, uses built-in fantasy map)
python main.py --demo

# Use your own map image
python main.py --map /path/to/map.jpg --players 3 --ai 2,3 --difficulty hard

# Full CLI options
python main.py --help
```

## CLI Options

| Option | Description |
|--------|-------------|
| `--map PATH` | Path to map image (JPG/PNG/WebP/GIF) |
| `--players N` | Number of players (2-6) |
| `--ai 1,2,3` | Comma-separated IDs of AI players |
| `--difficulty` | AI difficulty: `easy`, `normal`, `hard` |
| `--territories N` | Target territory count when segmenting map |
| `--instructions TEXT` | Hints to Gemini for map segmentation |
| `--no-cards` | Disable territory cards |
| `--max-turns N` | Turn limit (0 = unlimited) |
| `--demo` | Run a 2-AI-player demo instantly |
| `--load-map FILE` | Load a previously saved map JSON |

## Log Files

Every session writes to `logs/`:

| File | Contents |
|------|----------|
| `risk_game_TIMESTAMP.log` | Full game log with all events |
| `ai_cot_TIMESTAMP.log` | **AI Chain-of-Thought reasoning sessions** — every AI decision |
| `game_events_TIMESTAMP.log` | Structured game events (attacks, captures, eliminations) |
| `last_map_definition.json` | The map JSON produced by Gemini (reusable with `--load-map`) |

## Architecture

```
risk_game/
  gemini_client.py   — Gemini REST API client (vision + text)
  map_analyzer.py    — Map image → territory/continent/adjacency JSON
  game_engine.py     — Core game state, rules, dice, cards
  ai_agent.py        — AI player with CoT reasoning + action decisions
  human_player.py    — Human player terminal interface
  game_controller.py — Game loop orchestrator (treats AI/human identically)
  display.py         — Rich terminal UI (map view, tables, panels)
  logger.py          — Centralized logging (main/CoT/events)
main.py              — Entry point + setup wizard
```

## Water Regions

Water regions (oceans, seas, large lakes) are detected during map analysis and treated as impassable boundaries. They:
- Are **not** territories — players cannot occupy or attack through them
- Create hard borders between land territories that touch only water
- Are listed in `map_def["water_regions"]` for reference
- Are displayed in the map description

## AI Difficulty

| Level | Behavior |
|-------|----------|
| `easy` | Suboptimal plays, ignores some threats, occasional random moves |
| `normal` | Competent play, pursues continent bonuses, balanced offense/defense |
| `hard` | Optimal play, multi-turn planning, prioritizes eliminations and continent completion |
