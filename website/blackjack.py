"""Blackjack rules for the gambling page. Pure functions: website/gambling_state.py keeps the hands and the credits.

Six decks, shuffled afresh for every hand. The dealer stands on every 17, a blackjack pays 3 to 2 and a player may
double on their first two cards. There is no splitting and no insurance.
"""

from __future__ import annotations

import secrets
from collections import Counter
from collections.abc import Sequence

RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SUITS = ("S", "H", "D", "C")
DECKS = 6
DEALER_STANDS_ON = 17


def draw(dealt: Sequence[str]) -> str:
    """A random card from the shoe, without the cards already dealt this hand."""
    gone = Counter(dealt)
    shoe = [card for rank in RANKS for suit in SUITS for card in [rank + suit] * (DECKS - gone[rank + suit])]
    return secrets.choice(shoe)


def total(cards: Sequence[str]) -> int:
    """The best total: an ace counts 11 unless that would bust the hand."""
    values = [11 if card[:-1] == "A" else 10 if card[:-1] in ("J", "Q", "K") else int(card[:-1]) for card in cards]
    result, aces = sum(values), values.count(11)
    while result > 21 and aces:
        result, aces = result - 10, aces - 1
    return result


def is_blackjack(cards: Sequence[str]) -> bool:
    return len(cards) == 2 and total(cards) == 21


def play_dealer(player: Sequence[str], dealer: Sequence[str]) -> list[str]:
    """The dealer's finished hand."""
    hand = list(dealer)
    while total(hand) < DEALER_STANDS_ON:
        hand.append(draw([*player, *hand]))
    return hand


def result(player: Sequence[str], dealer: Sequence[str]) -> str:
    """"blackjack", "win", "push" or "loss" for the player, once both hands are finished."""
    if is_blackjack(player) or is_blackjack(dealer):
        if is_blackjack(player) and is_blackjack(dealer):
            return "push"
        return "blackjack" if is_blackjack(player) else "loss"
    ours, theirs = total(player), total(dealer)
    if ours > 21:
        return "loss"
    if theirs > 21 or ours > theirs:
        return "win"
    return "push" if ours == theirs else "loss"


def payout(outcome: str, stake: int) -> int:
    """Credits handed back, the stake included; half credits round down."""
    return {"blackjack": stake + stake * 3 // 2, "win": 2 * stake, "push": stake}.get(outcome, 0)
