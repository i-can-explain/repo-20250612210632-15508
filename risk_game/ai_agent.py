"""
AI Agent for Risk game.
Each AI player has:
  - Full perception of game state (converted to LLM-readable text)
  - Chain-of-Thought reasoning session at the start of each phase
  - Structured action output matching human player capabilities
  - Same management capabilities as a human player
"""

import json
import re
from typing import List, Optional, Dict, Any
from .game_engine import GameState, Phase, AttackResult
from .map_analyzer import describe_map_state
from .gemini_client import call_gemini
from .logger import get_logger, log_cot_session, log_game_event

log = get_logger("AIAgent")


# ---- Prompt Templates ----

COT_SYSTEM_PROMPT = """You are an expert Risk board game strategist playing as {player_name} (Player {player_id}).
Your difficulty level is: {difficulty}

You are about to plan your strategy for the {phase} phase (Turn {turn}, Round {round}).

Think through:
1. Current strategic position — territories, continents, army counts
2. Threats — who is most dangerous? Who might attack you?
3. Opportunities — which territories can you capture? Can you complete a continent?
4. Objectives for this phase — what is the single most important goal?
5. Specific actions — enumerate exactly what you plan to do (reinforce X with Y armies, attack A->B, etc.)

Difficulty guidance:
- easy: Make suboptimal plays, ignore some threats, be somewhat random
- normal: Play competently, pursue continent bonuses, balance offense/defense
- hard: Play optimally, think several turns ahead, coordinate strategy, eliminate threats early

Be specific and decisive. End your analysis with a clear PLAN section listing your intended actions.
"""

COT_SETUP_PROMPT = """
{system}

CURRENT GAME STATE:
{map_state}

This is the SETUP phase. Unclaimed territories are shown as owner=None.
Plan which territory to claim/reinforce next. Consider:
- Claiming territories in groups to form future continents
- Avoiding spreading too thin
- Blocking opponents from completing continents

Respond with your chain-of-thought reasoning and plan.
"""

COT_REINFORCE_PROMPT = """
{system}

CURRENT GAME STATE:
{map_state}

You have {armies_to_place} armies to place this turn.
{cards_info}

Plan your reinforcement. Consider:
- Which territories need defense?
- Which territories need armies to attack from?
- Can you complete a continent this turn?
- Should you trade cards for bonus armies?

Respond with your chain-of-thought reasoning and plan.
"""

COT_ATTACK_PROMPT = """
{system}

CURRENT GAME STATE:
{map_state}

You are in the ATTACK phase. You may attack as many times as you want, or pass.

Consider:
- Which attacks are favorable (more armies = better odds)?
- Can you eliminate a player this turn (get their cards)?
- Can you complete a continent?
- Don't overextend — leave territories defended
- When to stop attacking

Respond with your chain-of-thought reasoning and plan.
"""

COT_FORTIFY_PROMPT = """
{system}

CURRENT GAME STATE:
{map_state}

You are in the FORTIFY phase. You may move armies once between connected territories, or pass.

Consider:
- Shore up exposed borders
- Consolidate for next turn's attack
- Pull armies away from safe interior territories

Respond with your chain-of-thought reasoning and plan.
"""


# ---- Action Decision Prompts ----

ACTION_SETUP_PROMPT = """
Based on your plan, choose ONE territory to place your next army on.

Rules:
- You can claim any unclaimed territory (owner=None)
- You can reinforce any territory you already own

Return JSON:
{{"action": "place", "territory_id": "territory_id_here"}}

Available territories (unclaimed):
{unclaimed}

Your owned territories:
{owned}
"""

ACTION_REINFORCE_PROMPT = """
Based on your plan, decide how to place your {armies} armies.
Return a list of placements. The total armies must exactly equal {armies}.

Return JSON:
{{"placements": [{{"territory_id": "id", "armies": N}}, ...]}}

Your territories:
{territories}

{trade_info}
"""

ACTION_CARDS_PROMPT = """
You have {card_count} cards. You {must_trade} trade cards this turn.
Valid trade combinations (by index):
{options}

If you want to trade, return: {{"trade": true, "card_indices": [i, j, k]}}
If you don't want to trade: {{"trade": false}}

(You MUST trade if you have 5+ cards)
"""

ACTION_ATTACK_PROMPT = """
Based on your plan, choose your next attack or end attacks.

Available attacks (from -> to):
{attacks}

Return JSON for one attack:
{{"action": "attack", "from": "territory_id", "to": "territory_id", "dice": N}}

Or to end attacks:
{{"action": "end_attack"}}

N = number of attacker dice (1-3, max = your armies in from territory - 1)
"""

ACTION_FORTIFY_PROMPT = """
Based on your plan, decide whether and how to fortify.

Return JSON to fortify:
{{"action": "fortify", "from": "territory_id", "to": "territory_id", "count": N}}

Or to skip:
{{"action": "pass"}}

Your territories and their army counts:
{territories}
"""


class AIAgent:
    """
    An AI player agent that uses Gemini to make decisions.
    Maintains its own reasoning state across turns.
    """

    def __init__(self, player_id: str, difficulty: str = "normal"):
        self.player_id = player_id
        self.difficulty = difficulty
        self._last_cot = ""
        self._plan = ""

    def _get_system_prompt(self, state: GameState, phase: str) -> str:
        player = state.players[self.player_id]
        return COT_SYSTEM_PROMPT.format(
            player_name=player.name,
            player_id=self.player_id,
            difficulty=self.difficulty,
            phase=phase,
            turn=state.turn_number,
            round=state.round_number,
        )

    def _run_cot(self, state: GameState, phase: str) -> str:
        """Run a chain-of-thought reasoning session. Returns the COT text."""
        player = state.players[self.player_id]
        map_state = describe_map_state(state, self.player_id)
        system = self._get_system_prompt(state, phase)

        template_map = {
            Phase.SETUP.value: COT_SETUP_PROMPT,
            Phase.DRAFT.value: COT_SETUP_PROMPT,
            Phase.REINFORCE.value: COT_REINFORCE_PROMPT,
            Phase.ATTACK.value: COT_ATTACK_PROMPT,
            Phase.FORTIFY.value: COT_FORTIFY_PROMPT,
        }
        template = template_map.get(phase, COT_REINFORCE_PROMPT)

        cards_info = ""
        if state.settings.cards_enabled and player.cards:
            opts = state.get_card_trade_options(self.player_id)
            cards_info = f"You have {len(player.cards)} cards. Valid trade combos available: {len(opts)}"

        prompt = template.format(
            system=system,
            map_state=map_state,
            armies_to_place=player.armies_to_place,
            cards_info=cards_info,
        )

        log.info(f"[AI] {player.name} running CoT for {phase} phase...")
        cot_text = call_gemini(prompt)
        self._last_cot = cot_text
        self._plan = self._extract_plan(cot_text)

        # Log COT session
        log_cot_session(
            player_id=self.player_id,
            player_name=player.name,
            phase=phase,
            turn=state.turn_number,
            cot_text=cot_text,
        )
        return cot_text

    def _extract_plan(self, cot_text: str) -> str:
        """Extract the PLAN section from CoT text."""
        match = re.search(r"PLAN[:\s]+(.*?)(?:\n\n|\Z)", cot_text, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        # Just return last paragraph as plan
        paragraphs = [p.strip() for p in cot_text.split("\n\n") if p.strip()]
        return paragraphs[-1] if paragraphs else cot_text

    def _call_action(self, action_prompt: str, state: GameState) -> dict:
        """Ask Gemini for a structured action decision."""
        map_state = describe_map_state(state, self.player_id)
        full_prompt = (
            f"You are playing Risk as {state.players[self.player_id].name}.\n"
            f"Your recent plan was:\n{self._plan}\n\n"
            f"Current game state summary:\n{map_state}\n\n"
            f"{action_prompt}\n\n"
            f"IMPORTANT: Return ONLY valid JSON, no markdown fences."
        )
        raw = call_gemini(full_prompt)
        raw = re.sub(r"^```(?:json)?\s*", "", raw.strip(), flags=re.MULTILINE)
        raw = re.sub(r"```\s*$", "", raw.strip(), flags=re.MULTILINE)
        raw = raw.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            match = re.search(r"\{[^{}]*\}", raw, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group())
                except Exception:
                    pass
            log.warning(f"[AI] Could not parse action JSON: {raw[:200]}")
            return {}

    # ---- Public action methods (same interface as human player actions) ----

    def decide_setup_placement(self, state: GameState) -> Optional[str]:
        """Return territory_id to place army on during setup."""
        player = state.players[self.player_id]
        unclaimed = [tid for tid, t in state.territories.items() if t.owner is None]
        owned = [tid for tid, t in state.territories.items() if t.owner == self.player_id]

        # Run COT only at start of setup phase
        if not self._last_cot or state.turn_number == 0:
            self._run_cot(state, Phase.SETUP.value)

        prompt = ACTION_SETUP_PROMPT.format(
            unclaimed=json.dumps(unclaimed[:30]),
            owned=json.dumps([{"id": tid, "armies": state.territories[tid].armies} for tid in owned[:20]]),
        )
        result = self._call_action(prompt, state)
        tid = result.get("territory_id") or result.get("territory")

        # Validate
        if tid and tid in state.territories:
            t = state.territories[tid]
            if t.owner is None or t.owner == self.player_id:
                return tid

        # Fallback: pick best unclaimed or lowest-army owned
        if unclaimed:
            return random.choice(unclaimed[:5])
        if owned:
            return min(owned, key=lambda x: state.territories[x].armies)
        return None

    def decide_card_trade(self, state: GameState) -> Optional[List[int]]:
        """Decide whether to trade cards. Returns indices or None."""
        import random
        player = state.players[self.player_id]
        options = state.get_card_trade_options(self.player_id)
        must_trade = len(player.cards) >= 5

        if not options:
            return None
        if not must_trade and self.difficulty == "easy":
            # Easy AI often skips optional trades
            if random.random() < 0.6:
                return None

        prompt = ACTION_CARDS_PROMPT.format(
            card_count=len(player.cards),
            must_trade="MUST" if must_trade else "MAY",
            options=json.dumps(options),
        )
        result = self._call_action(prompt, state)

        if result.get("trade") and "card_indices" in result:
            indices = result["card_indices"]
            if len(indices) == 3 and all(isinstance(i, int) for i in indices):
                return indices

        if must_trade and options:
            return options[0]
        return None

    def decide_reinforcements(self, state: GameState) -> List[Dict[str, Any]]:
        """
        Run COT then decide where to place reinforce armies.
        Returns list of {"territory_id": str, "armies": int}
        """
        self._run_cot(state, Phase.REINFORCE.value)

        player = state.players[self.player_id]
        armies = player.armies_to_place
        my_territories = [
            {"id": tid, "name": state.territories[tid].name, "armies": state.territories[tid].armies,
             "hostile_neighbors": sum(1 for nid in state.get_neighbors(tid)
                                      if state.territories[nid].owner != self.player_id)}
            for tid, t in state.territories.items() if t.owner == self.player_id
        ]

        if not my_territories:
            return []

        trade_info = ""
        trade_options = state.get_card_trade_options(self.player_id)
        if trade_options:
            trade_info = f"Note: You have {len(player.cards)} cards with {len(trade_options)} valid trade options."

        prompt = ACTION_REINFORCE_PROMPT.format(
            armies=armies,
            territories=json.dumps(my_territories[:30]),
            trade_info=trade_info,
        )
        result = self._call_action(prompt, state)
        placements = result.get("placements", [])

        # Validate
        valid = []
        remaining = armies
        for p in placements:
            tid = p.get("territory_id") or p.get("id")
            count = p.get("armies", 1)
            if tid and tid in state.territories and state.territories[tid].owner == self.player_id:
                count = min(count, remaining)
                if count > 0:
                    valid.append({"territory_id": tid, "armies": count})
                    remaining -= count
            if remaining <= 0:
                break

        # If there are armies left to place, put them on highest-threat territory
        if remaining > 0 and my_territories:
            best = max(my_territories, key=lambda x: x["hostile_neighbors"])
            valid.append({"territory_id": best["id"], "armies": remaining})

        return valid

    def decide_attacks(self, state: GameState) -> List[Dict[str, Any]]:
        """
        Run COT then decide on attacks.
        Returns list of attack dicts: [{"from": id, "to": id, "dice": N}, ...]
        An empty list means no attacks.
        """
        self._run_cot(state, Phase.ATTACK.value)
        attacks = []
        max_attacks = 20 if self.difficulty == "hard" else (10 if self.difficulty == "normal" else 5)

        for _ in range(max_attacks):
            # Build list of possible attacks
            possible = []
            for tid, t in state.territories.items():
                if t.owner != self.player_id or t.armies < 2:
                    continue
                for nid in state.get_neighbors(tid):
                    nt = state.territories[nid]
                    if nt.owner != self.player_id:
                        possible.append({
                            "from": tid,
                            "from_name": t.name,
                            "from_armies": t.armies,
                            "to": nid,
                            "to_name": nt.name,
                            "to_armies": nt.armies,
                            "to_owner": state.players[nt.owner].name if nt.owner else "None",
                            "max_dice": min(3, t.armies - 1),
                        })

            if not possible:
                break

            prompt = ACTION_ATTACK_PROMPT.format(
                attacks=json.dumps(possible[:20]),
            )
            result = self._call_action(prompt, state)

            if result.get("action") == "end_attack" or not result:
                break

            if result.get("action") == "attack":
                from_id = result.get("from")
                to_id = result.get("to")
                dice = result.get("dice", 3)
                if not from_id or not to_id:
                    break
                # Validate
                if (from_id in state.territories and to_id in state.territories
                        and state.territories[from_id].owner == self.player_id
                        and state.territories[to_id].owner != self.player_id
                        and to_id in state.get_neighbors(from_id)
                        and state.territories[from_id].armies >= 2):
                    attacks.append({"from": from_id, "to": to_id, "dice": dice})
                    # Execute the attack immediately so subsequent decisions see updated state
                    result_obj = state.resolve_attack(from_id, to_id, dice)
                    if state.check_winner():
                        return attacks
                    # Re-run COT if a territory was just captured (optional, only on hard)
                    if result_obj.territory_captured and self.difficulty == "hard":
                        pass  # Could re-run COT here; skip for performance
                else:
                    break  # Invalid attack, stop

        return attacks

    def decide_fortify(self, state: GameState) -> Optional[Dict[str, Any]]:
        """
        Run COT then decide on fortification.
        Returns {"from": id, "to": id, "count": N} or None.
        """
        self._run_cot(state, Phase.FORTIFY.value)

        my_territories = [
            {"id": tid, "name": t.name, "armies": t.armies,
             "neighbors": state.get_neighbors(tid)}
            for tid, t in state.territories.items() if t.owner == self.player_id
        ]

        prompt = ACTION_FORTIFY_PROMPT.format(
            territories=json.dumps(my_territories[:30]),
        )
        result = self._call_action(prompt, state)

        if result.get("action") == "pass" or not result:
            return None

        if result.get("action") == "fortify":
            from_id = result.get("from")
            to_id = result.get("to")
            count = result.get("count", 1)
            if from_id and to_id and count:
                return {"from": from_id, "to": to_id, "count": count}
        return None


import random  # needed for fallback decisions
