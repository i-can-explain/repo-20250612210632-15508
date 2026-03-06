"""
Core Risk game engine: territories, players, phases, dice, armies, cards.
Implements standard Risk rules with configurable options.
"""

import random
import json
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Dict, List, Optional, Tuple
from .logger import get_logger, log_game_event

log = get_logger("GameEngine")


class Phase(str, Enum):
    SETUP = "setup"
    DRAFT = "draft"          # Place initial armies (setup phase)
    REINFORCE = "reinforce"  # Receive + place armies at start of turn
    ATTACK = "attack"        # Attack enemy territories
    FORTIFY = "fortify"      # Move armies after attacking
    GAME_OVER = "game_over"


class CardType(str, Enum):
    INFANTRY = "infantry"    # 1 army
    CAVALRY = "cavalry"      # 5 armies
    ARTILLERY = "artillery"  # 10 armies
    WILD = "wild"


CARD_SET_VALUES = {
    frozenset([CardType.INFANTRY, CardType.CAVALRY, CardType.ARTILLERY]): 10,
    frozenset([CardType.INFANTRY, CardType.INFANTRY, CardType.INFANTRY]): 4,
    frozenset([CardType.CAVALRY, CardType.CAVALRY, CardType.CAVALRY]): 6,
    frozenset([CardType.ARTILLERY, CardType.ARTILLERY, CardType.ARTILLERY]): 8,
}


@dataclass
class Territory:
    id: str
    name: str
    continent: str
    color: str
    center_x: float
    center_y: float
    owner: Optional[str] = None
    armies: int = 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "continent": self.continent,
            "owner": self.owner,
            "armies": self.armies,
        }


@dataclass
class Player:
    id: str
    name: str
    is_ai: bool = False
    color: str = "white"
    cards: List[CardType] = field(default_factory=list)
    eliminated: bool = False
    armies_to_place: int = 0
    attack_history: List[dict] = field(default_factory=list)  # log of this player's attacks

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "is_ai": self.is_ai,
            "eliminated": self.eliminated,
            "cards": len(self.cards),
            "armies_to_place": self.armies_to_place,
        }


@dataclass
class AttackResult:
    attacker_id: str
    defender_id: str
    attacker_territory: str
    defender_territory: str
    attacker_dice: List[int]
    defender_dice: List[int]
    attacker_losses: int
    defender_losses: int
    territory_captured: bool
    attacker_armies_remaining: int
    defender_armies_remaining: int


@dataclass
class GameSettings:
    num_players: int = 2
    ai_players: List[str] = field(default_factory=list)      # list of player IDs that are AI
    ai_difficulty: str = "normal"                             # easy / normal / hard
    initial_armies_per_player: Optional[int] = None          # None = use standard Risk formula
    cards_enabled: bool = True
    fog_of_war: bool = False
    capital_mode: bool = False                                # capture capital to eliminate player
    max_turns: int = 200                                      # 0 = unlimited


PLAYER_COLORS = ["red", "blue", "green", "yellow", "purple", "orange"]
PLAYER_NAMES = ["Red", "Blue", "Green", "Yellow", "Purple", "Orange"]


def standard_initial_armies(num_players: int) -> int:
    """Standard Risk initial army counts by player count."""
    table = {2: 40, 3: 35, 4: 30, 5: 25, 6: 20}
    return table.get(num_players, max(10, 50 - num_players * 5))


class GameState:
    def __init__(self, map_def: dict, settings: GameSettings):
        self.map_def = map_def
        self.settings = settings
        self.phase = Phase.SETUP
        self.turn_number = 0
        self.round_number = 0
        self.current_player_idx = 0
        self.territories: Dict[str, Territory] = {}
        self.players: Dict[str, Player] = {}
        self.player_order: List[str] = []
        self.adjacency: Dict[str, List[str]] = {}
        self.card_deck: List[CardType] = []
        self.card_set_count = 0    # how many card sets have been turned in
        self.winner: Optional[str] = None
        self.conquered_this_turn = False  # whether attacker took territory this turn
        self._setup_map()
        self._setup_players()
        self._setup_card_deck()

    def _setup_map(self):
        for t_data in self.map_def["territories"]:
            self.territories[t_data["id"]] = Territory(
                id=t_data["id"],
                name=t_data["name"],
                continent=t_data["continent"],
                color=t_data.get("color", "white"),
                center_x=t_data.get("center_x", 0.5),
                center_y=t_data.get("center_y", 0.5),
            )

        # Build adjacency map
        for pair in self.map_def.get("adjacencies", []):
            a, b = pair[0], pair[1]
            if a in self.territories and b in self.territories:
                self.adjacency.setdefault(a, []).append(b)
                self.adjacency.setdefault(b, []).append(a)

    def _setup_players(self):
        num = self.settings.num_players
        ai_list = set(self.settings.ai_players)
        for i in range(num):
            pid = str(i + 1)
            is_ai = pid in ai_list
            player = Player(
                id=pid,
                name=PLAYER_NAMES[i] if i < len(PLAYER_NAMES) else f"Player{pid}",
                is_ai=is_ai,
                color=PLAYER_COLORS[i] if i < len(PLAYER_COLORS) else "white",
            )
            self.players[pid] = player
            self.player_order.append(pid)

        # Set initial armies
        armies = self.settings.initial_armies_per_player or standard_initial_armies(num)
        for player in self.players.values():
            player.armies_to_place = armies

    def _setup_card_deck(self):
        if not self.settings.cards_enabled:
            return
        num_territories = len(self.territories)
        # Distribute card types evenly across territories
        types = [CardType.INFANTRY, CardType.CAVALRY, CardType.ARTILLERY]
        self.card_deck = []
        for i, tid in enumerate(self.territories.keys()):
            self.card_deck.append(types[i % 3])
        # Add 2 wilds
        self.card_deck.extend([CardType.WILD, CardType.WILD])
        random.shuffle(self.card_deck)

    @property
    def current_player(self) -> str:
        if not self.player_order:
            return ""
        return self.player_order[self.current_player_idx % len(self.player_order)]

    def get_neighbors(self, territory_id: str) -> List[str]:
        return self.adjacency.get(territory_id, [])

    def get_active_players(self) -> List[str]:
        return [pid for pid in self.player_order if not self.players[pid].eliminated]

    def advance_player(self):
        active = self.get_active_players()
        if not active:
            return
        curr = self.current_player
        if curr not in active:
            self.current_player_idx = 0
            return
        idx = active.index(curr)
        next_idx = (idx + 1) % len(active)
        self.current_player_idx = self.player_order.index(active[next_idx])
        if next_idx == 0:
            self.round_number += 1

    def count_reinforcements(self, player_id: str) -> int:
        """Calculate armies a player receives at start of their turn."""
        territories = [t for t in self.territories.values() if t.owner == player_id]
        base = max(3, len(territories) // 3)

        # Continent bonuses
        for cont in self.map_def["continents"]:
            if all(
                self.territories[tid].owner == player_id
                for tid in cont["territories"]
                if tid in self.territories
            ):
                base += cont["bonus_armies"]

        # Card set bonus (handled separately when cards are traded)
        return base

    def draw_card(self, player_id: str):
        """Give a player a card from the deck."""
        if not self.card_deck or not self.settings.cards_enabled:
            return
        card = self.card_deck.pop()
        self.players[player_id].cards.append(card)
        log_game_event("CARD_DRAWN", f"{self.players[player_id].name} drew a card",
                       player=player_id, cards_in_hand=len(self.players[player_id].cards))

    def trade_cards(self, player_id: str, card_indices: List[int]) -> int:
        """Trade in 3 cards, returns bonus armies."""
        player = self.players[player_id]
        if len(card_indices) != 3:
            raise ValueError("Must trade exactly 3 cards")
        cards = [player.cards[i] for i in sorted(card_indices, reverse=True)]

        # Check for wild
        non_wilds = [c for c in cards if c != CardType.WILD]
        wilds = len(cards) - len(non_wilds)

        # Determine set value
        self.card_set_count += 1
        bonus = 4 + (self.card_set_count - 1) * 2  # increasing value each set
        if self.card_set_count >= 6:
            bonus = 15 + (self.card_set_count - 6) * 5

        # Remove cards
        for i in sorted(card_indices, reverse=True):
            player.cards.pop(i)

        player.armies_to_place += bonus
        log_game_event("CARDS_TRADED", f"{player.name} traded 3 cards for {bonus} armies",
                       player=player_id, bonus=bonus)
        return bonus

    def get_card_trade_options(self, player_id: str) -> List[List[int]]:
        """Return valid card trade combinations for this player."""
        player = self.players[player_id]
        cards = player.cards
        if len(cards) < 3:
            return []
        # Find all valid 3-card combinations
        from itertools import combinations
        valid = []
        for combo in combinations(range(len(cards)), 3):
            trio = [cards[i] for i in combo]
            wilds = sum(1 for c in trio if c == CardType.WILD)
            non_wild = [c for c in trio if c != CardType.WILD]
            # All same
            if len(set(non_wild)) == 1 or wilds > 0:
                valid.append(list(combo))
            # All different
            elif len(set(non_wild)) == 3:
                valid.append(list(combo))
        return valid

    # ---- Combat ----

    def roll_dice(self, count: int) -> List[int]:
        return sorted([random.randint(1, 6) for _ in range(count)], reverse=True)

    def resolve_attack(
        self,
        attacker_territory_id: str,
        defender_territory_id: str,
        attacker_dice_count: int,  # 1-3
        defender_dice_count: Optional[int] = None,  # None = auto (max 2)
    ) -> AttackResult:
        """Resolve a single attack roll."""
        at = self.territories[attacker_territory_id]
        dt = self.territories[defender_territory_id]

        max_attacker_dice = min(3, at.armies - 1)
        attacker_dice_count = max(1, min(attacker_dice_count, max_attacker_dice))

        if defender_dice_count is None:
            defender_dice_count = min(2, dt.armies)
        defender_dice_count = max(1, min(defender_dice_count, dt.armies))

        adice = self.roll_dice(attacker_dice_count)
        ddice = self.roll_dice(defender_dice_count)

        attacker_losses = 0
        defender_losses = 0
        pairs = min(len(adice), len(ddice))
        for i in range(pairs):
            if adice[i] > ddice[i]:
                defender_losses += 1
            else:
                attacker_losses += 1

        at.armies -= attacker_losses
        dt.armies -= defender_losses

        captured = dt.armies == 0
        if captured:
            # Move armies in
            move_count = attacker_dice_count  # minimum
            at.armies -= move_count
            dt.armies = move_count
            old_owner = dt.owner
            dt.owner = at.owner
            self.conquered_this_turn = True
            log_game_event(
                "TERRITORY_CAPTURED",
                f"{self.players[at.owner].name} captured {dt.name} from "
                f"{self.players[old_owner].name if old_owner else 'nobody'}",
                attacker=at.owner, defender=old_owner, territory=dt.name,
                attacker_dice=adice, defender_dice=ddice,
            )
            # Check elimination
            if old_owner and all(t.owner != old_owner for t in self.territories.values()):
                self.players[old_owner].eliminated = True
                log_game_event("PLAYER_ELIMINATED",
                               f"{self.players[old_owner].name} has been eliminated!",
                               eliminated=old_owner, by=at.owner)
                # Winner gets eliminated player's cards
                self.players[at.owner].cards.extend(self.players[old_owner].cards)
                self.players[old_owner].cards = []
        else:
            log_game_event(
                "ATTACK",
                f"{self.players[at.owner].name} attacked {dt.name}: "
                f"attacker lost {attacker_losses}, defender lost {defender_losses}",
                from_territory=at.name, to_territory=dt.name,
                attacker_dice=adice, defender_dice=ddice,
            )

        return AttackResult(
            attacker_id=at.owner,
            defender_id=dt.owner,
            attacker_territory=attacker_territory_id,
            defender_territory=defender_territory_id,
            attacker_dice=adice,
            defender_dice=ddice,
            attacker_losses=attacker_losses,
            defender_losses=defender_losses,
            territory_captured=captured,
            attacker_armies_remaining=at.armies,
            defender_armies_remaining=dt.armies,
        )

    def check_winner(self) -> Optional[str]:
        """Returns player ID of winner if game is over, else None."""
        active = self.get_active_players()
        if len(active) == 1:
            self.winner = active[0]
            self.phase = Phase.GAME_OVER
            log_game_event("GAME_OVER", f"{self.players[active[0]].name} wins!", winner=active[0])
            return active[0]
        if self.settings.max_turns > 0 and self.turn_number >= self.settings.max_turns:
            # Determine winner by territory count
            best = max(active, key=lambda pid: sum(1 for t in self.territories.values() if t.owner == pid))
            self.winner = best
            self.phase = Phase.GAME_OVER
            log_game_event("GAME_OVER", f"Turn limit reached. {self.players[best].name} wins by territory count!",
                           winner=best)
            return best
        return None

    def setup_place_army(self, player_id: str, territory_id: str) -> bool:
        """During setup, place one army on an unclaimed or owned territory."""
        player = self.players[player_id]
        t = self.territories[territory_id]
        if player.armies_to_place <= 0:
            return False
        if t.owner is not None and t.owner != player_id:
            return False
        if t.owner is None:
            t.owner = player_id
            t.armies = 1
        else:
            t.armies += 1
        player.armies_to_place -= 1
        log_game_event("PLACE_ARMY", f"{player.name} placed army on {t.name}",
                       player=player_id, territory=territory_id, armies=t.armies)
        return True

    def reinforce_place(self, player_id: str, territory_id: str, count: int) -> bool:
        """During reinforce phase, place armies on owned territory."""
        player = self.players[player_id]
        t = self.territories[territory_id]
        if t.owner != player_id:
            return False
        if player.armies_to_place < count or count < 1:
            return False
        t.armies += count
        player.armies_to_place -= count
        log_game_event("REINFORCE", f"{player.name} reinforced {t.name} with {count} armies",
                       player=player_id, territory=territory_id, armies=t.armies)
        return True

    def fortify(self, player_id: str, from_id: str, to_id: str, count: int) -> bool:
        """Move armies from one owned territory to an adjacent owned territory."""
        ft = self.territories[from_id]
        tt = self.territories[to_id]
        if ft.owner != player_id or tt.owner != player_id:
            return False
        if to_id not in self.get_neighbors(from_id):
            return False
        if ft.armies - count < 1 or count < 1:
            return False
        ft.armies -= count
        tt.armies += count
        log_game_event("FORTIFY", f"{self.players[player_id].name} moved {count} armies {ft.name} -> {tt.name}",
                       player=player_id, from_t=from_id, to_t=to_id, count=count)
        return True

    def fortify_connected(self, player_id: str, from_id: str, to_id: str, count: int) -> bool:
        """Move armies between any connected (not just adjacent) owned territories."""
        # BFS to check connected owned path
        visited = set()
        queue = [from_id]
        while queue:
            curr = queue.pop()
            if curr == to_id:
                return self.fortify(player_id, from_id, to_id, count)
            visited.add(curr)
            for nid in self.get_neighbors(curr):
                if nid not in visited and self.territories[nid].owner == player_id:
                    queue.append(nid)
        return False

    def get_state_summary(self) -> dict:
        """Return a serializable summary of the current game state."""
        return {
            "phase": self.phase.value,
            "turn": self.turn_number,
            "round": self.round_number,
            "current_player": self.current_player,
            "winner": self.winner,
            "players": {pid: p.to_dict() for pid, p in self.players.items()},
            "territories": {tid: t.to_dict() for tid, t in self.territories.items()},
        }

    def distribute_territories_randomly(self):
        """For setup: distribute all territories randomly among players."""
        all_ids = list(self.territories.keys())
        random.shuffle(all_ids)
        active = self.get_active_players()
        for i, tid in enumerate(all_ids):
            owner = active[i % len(active)]
            self.territories[tid].owner = owner
            self.territories[tid].armies = 1
            self.players[owner].armies_to_place -= 1
