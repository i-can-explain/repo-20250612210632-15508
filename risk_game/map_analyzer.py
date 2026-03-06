"""
Map Analyzer: Uses Gemini vision to segment an uploaded map image into
Risk-style territories, identify water regions (made impassable),
determine adjacencies, and assign continents.
"""

import json
from typing import Optional
from .gemini_client import call_gemini_json, call_gemini
from .logger import get_logger

log = get_logger("MapAnalyzer")


MAP_ANALYSIS_PROMPT = """
You are an expert cartographer and board game designer. You are looking at a map image.
Your task is to divide ALL land areas of this map into Risk-style territories for a board game.

{user_instructions}

Rules:
1. Identify all WATER regions (oceans, seas, lakes, rivers). Water regions are IMPASSABLE boundaries — they cannot be territories players occupy. Land territories that are separated only by water are NOT adjacent unless they have a land border or are explicitly connected.
2. Divide ALL land into named territories. Every piece of land must belong to exactly one territory. Aim for {num_territories} territories total if possible, but prioritize complete coverage over hitting an exact number.
3. Identify continent groups (logical geographic groupings), each with a bonus_armies value (number of bonus armies per turn for controlling the whole continent, typically 2-7 based on size).
4. Determine adjacency: two territories are adjacent if they share a land border. Water regions create impassable gaps.
5. Assign each territory a color suggestion (for display) from this palette: red, blue, green, yellow, orange, purple, cyan, magenta, lime, pink, teal, coral, gold, lavender, brown.

Return a JSON object with this exact structure:
{
  "territories": [
    {
      "id": "territory_id_snake_case",
      "name": "Display Name",
      "continent": "continent_id",
      "center_x": 0.45,
      "center_y": 0.32,
      "color": "red",
      "is_water": false
    }
  ],
  "water_regions": [
    {
      "id": "water_id",
      "name": "Pacific Ocean",
      "center_x": 0.1,
      "center_y": 0.5
    }
  ],
  "continents": [
    {
      "id": "continent_id",
      "name": "Continent Name",
      "bonus_armies": 5,
      "territories": ["territory_id_1", "territory_id_2"]
    }
  ],
  "adjacencies": [
    ["territory_id_1", "territory_id_2"],
    ["territory_id_1", "territory_id_3"]
  ],
  "map_description": "Brief description of the map and how it was divided"
}

center_x and center_y are fractional coordinates (0.0 to 1.0) of the territory's visual center on the image.
Only include non-water territories in the territories list. Water regions go in water_regions.
Do NOT make water regions adjacent to anything — they are pure boundaries.
"""


def analyze_map(
    image_path: str,
    user_instructions: str = "",
    num_territories: int = 42,
) -> dict:
    """
    Analyze a map image with Gemini vision and return a structured map definition.

    Args:
        image_path: Path to the map image file
        user_instructions: Optional user instructions about how to divide the map
        num_territories: Target number of territories

    Returns:
        dict with territories, continents, adjacencies, water_regions
    """
    log.info(f"Analyzing map image: {image_path}")
    log.info(f"Target territories: {num_territories}")
    if user_instructions:
        log.info(f"User instructions: {user_instructions}")

    instructions_section = ""
    if user_instructions:
        instructions_section = f"User's additional instructions:\n{user_instructions}\n"

    prompt = MAP_ANALYSIS_PROMPT.format(
        user_instructions=instructions_section,
        num_territories=num_territories,
    )

    log.info("Sending map to Gemini for analysis (this may take a moment)...")
    try:
        result = call_gemini_json(prompt, image_path=image_path)
    except Exception as e:
        log.error(f"Map analysis failed: {e}")
        raise

    # Validate and normalize
    result = _validate_and_fix(result)

    log.info(
        f"Map analysis complete: {len(result['territories'])} territories, "
        f"{len(result['continents'])} continents, "
        f"{len(result.get('water_regions', []))} water regions, "
        f"{len(result['adjacencies'])} adjacencies"
    )
    return result


def _validate_and_fix(data: dict) -> dict:
    """Validate map data and fix common issues."""
    if "territories" not in data:
        raise ValueError("Map analysis missing 'territories'")
    if "continents" not in data:
        raise ValueError("Map analysis missing 'continents'")
    if "adjacencies" not in data:
        data["adjacencies"] = []
    if "water_regions" not in data:
        data["water_regions"] = []

    # Ensure territory IDs are unique
    seen_ids = set()
    for t in data["territories"]:
        if t["id"] in seen_ids:
            t["id"] = t["id"] + "_2"
        seen_ids.add(t["id"])
        # Defaults
        t.setdefault("color", "red")
        t.setdefault("center_x", 0.5)
        t.setdefault("center_y", 0.5)
        t.setdefault("is_water", False)

    valid_ids = {t["id"] for t in data["territories"]}

    # Filter adjacencies to only valid territory pairs
    clean_adj = []
    for pair in data["adjacencies"]:
        if len(pair) == 2 and pair[0] in valid_ids and pair[1] in valid_ids and pair[0] != pair[1]:
            normalized = tuple(sorted([pair[0], pair[1]]))
            if normalized not in {tuple(sorted(a)) for a in clean_adj}:
                clean_adj.append(list(pair))
    data["adjacencies"] = clean_adj

    # Ensure continent territories exist
    for c in data["continents"]:
        c["territories"] = [tid for tid in c.get("territories", []) if tid in valid_ids]
        c.setdefault("bonus_armies", 3)

    return data


def describe_map_state(game_state: "GameState", perspective_player: Optional[str] = None) -> str:
    """
    Convert game state into a text representation suitable for LLM prompts.
    This is the primary perceptual stream for AI agents.
    """
    from .game_engine import GameState  # avoid circular at module level

    lines = []
    lines.append("=== CURRENT MAP STATE ===")
    lines.append(f"Phase: {game_state.phase} | Turn: {game_state.turn_number} | Round: {game_state.round_number}")
    lines.append(f"Current player: {game_state.current_player}")
    lines.append("")

    # Player summaries
    lines.append("--- PLAYER SUMMARIES ---")
    for pid, player in game_state.players.items():
        territories = [t for t in game_state.territories.values() if t.owner == pid]
        total_armies = sum(t.armies for t in territories)
        continents_owned = []
        for cont in game_state.map_def["continents"]:
            if all(game_state.territories[tid].owner == pid for tid in cont["territories"] if tid in game_state.territories):
                continents_owned.append(cont["name"])
        status = f"  Player {pid} ({player.name}): {len(territories)} territories, {total_armies} total armies"
        if continents_owned:
            status += f" | Controls: {', '.join(continents_owned)}"
        if player.cards:
            status += f" | Cards in hand: {len(player.cards)}"
        if player.eliminated:
            status += " [ELIMINATED]"
        lines.append(status)
    lines.append("")

    # Territory details
    lines.append("--- TERRITORY DETAILS ---")
    # Group by continent
    for cont in game_state.map_def["continents"]:
        cont_territories = [tid for tid in cont["territories"] if tid in game_state.territories]
        if not cont_territories:
            continue
        lines.append(f"  Continent: {cont['name']} (bonus: {cont['bonus_armies']} armies/turn)")
        for tid in cont_territories:
            t = game_state.territories[tid]
            owner_name = game_state.players[t.owner].name if t.owner else "Unclaimed"
            neighbors = game_state.get_neighbors(tid)
            neighbor_strs = []
            for nid in neighbors:
                nt = game_state.territories[nid]
                nowner = game_state.players[nt.owner].name if nt.owner else "?"
                neighbor_strs.append(f"{nt.name}({nowner},{nt.armies})")
            lines.append(
                f"    {t.name} [{tid}]: owner={owner_name}, armies={t.armies}"
                f" | borders: {', '.join(neighbor_strs) if neighbor_strs else 'isolated'}"
            )
    lines.append("")

    # Highlight perspective player's territories if specified
    if perspective_player and perspective_player in game_state.players:
        lines.append(f"--- YOUR TERRITORIES (Player {perspective_player}) ---")
        my_territories = [t for t in game_state.territories.values() if t.owner == perspective_player]
        for t in my_territories:
            neighbors = game_state.get_neighbors(t.id)
            hostile = [nid for nid in neighbors if game_state.territories[nid].owner != perspective_player]
            friendly = [nid for nid in neighbors if game_state.territories[nid].owner == perspective_player]
            lines.append(
                f"  {t.name}: {t.armies} armies | "
                f"hostile neighbors: {len(hostile)} | friendly neighbors: {len(friendly)}"
            )
        lines.append("")

        # Available attacks
        lines.append(f"--- AVAILABLE ATTACKS (Player {perspective_player}) ---")
        for t in my_territories:
            if t.armies < 2:
                continue
            neighbors = game_state.get_neighbors(t.id)
            for nid in neighbors:
                nt = game_state.territories[nid]
                if nt.owner != perspective_player:
                    odds = "favorable" if t.armies > nt.armies + 1 else ("even" if t.armies > nt.armies else "risky")
                    lines.append(f"  Attack from {t.name}({t.armies}) -> {nt.name}({nt.armies}) [owner:{game_state.players[nt.owner].name if nt.owner else '?'}] [{odds}]")
        lines.append("")

    lines.append("=== END MAP STATE ===")
    return "\n".join(lines)
