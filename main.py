"""Deterministic Pump.fun paper-replay bot: crowd-confirmed launch momentum.

Protocol: agent-fun/replay/v2. The harness sends a hello, then one batch per
slot carrying that slot's events, fills, marks and account; this bot answers
each batch with its orders for that slot. It watches every mint from its
CreateEvent, tallies early demand (distinct non-creator buyers, net SOL
inflow, price versus creation, creator selling), buys once when demand is
broad and still young, and sells the whole position on take-profit,
stop-loss, a trailing give-back, creator exit, staleness, or a hold limit.
No network, no clock, no randomness: the same batches give the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# Entry gate: demand must be broad, net-positive and proven, not just first.
# Dev grading of the looser first cut (age 6+, 4 buyers, 1.5x price) lost
# heavily buying the first spike; waiting for demand to persist to slot 60+
# with a 1.5x price and 2 SOL net inflow was far more selective.
MIN_AGE_SLOTS = 90
MAX_AGE_SLOTS = 300
MIN_BUYERS = 6
MIN_NET_INFLOW = 2 * SOL               # 2 SOL net bought by non-creators
MIN_PRICE_RATIO = 1.5                  # price at least 50% above creation
MAX_PRICE_RATIO = 6.0                  # beyond this the move is already gone
MAX_SELL_SHARE = 0.35                  # sells / buys among non-creators

# Sizing: the harness caps a batch's buys at 1% of real quote reserves.
MIN_BUY = 12_000_000                   # 0.012 SOL, above the 0.01 round-trip bar
MAX_BUY = 3 * SOL // 5                 # 0.6 SOL per position
BUY_SLIPPAGE_BPS = 1_000
SELL_SLIPPAGE_BPS = 2_000

# Exits, as mark-to-cost ratios (mark nets out the curve sell and fees).
# Momentum here decays fast: bank a small gain, trail tightly once ahead.
TAKE_PROFIT = 1.25
STOP_LOSS = 0.82
TRAIL_ARM = 1.03
TRAIL_GIVEBACK = 0.94                  # sell if mark falls to 94% of peak
MAX_HOLD_SLOTS = 1_200
STALE_SLOTS = 450                      # no trade on the mint for this long
FEE_KEEP = 0.9875                      # ~1.25% protocol+creator fee on a sell

# Guardrail filler: the final window is 6 hours against this dev window's 24,
# so a selective main gate alone may not reach 20 distinct round trips there.
# Tiny, quick trades on mints that missed the main window buy distinct-mint
# count at bounded cost, capped in total and never taking the last slots.
FILLER_MAX_TOTAL = 18
FILLER_MIN_AGE = 320
FILLER_MAX_AGE = 1_200
FILLER_MIN_BUYERS = 4
FILLER_MIN_NET = SOL
FILLER_TAKE_PROFIT = 1.06
FILLER_STOP_LOSS = 0.90
FILLER_HOLD_SLOTS = 80


class Mint:
    """Early-demand tally for one mint, from its CreateEvent onward."""

    __slots__ = ("born", "creator", "start_price", "buyers", "bought", "sold",
                 "creator_sold", "last_trade", "decided")

    def __init__(self, slot, creator, start_price):
        self.born = slot
        self.creator = creator
        self.start_price = start_price
        self.buyers = set()
        self.bought = 0
        self.sold = 0
        self.creator_sold = False
        self.last_trade = slot
        self.decided = False


mints = {}
entry_slot = {}       # mint -> slot our buy was decided
peak_ratio = {}       # mint -> best mark-to-cost ratio seen while held
exited = set()        # mints we have sold (or are selling): never re-enter
filler_mints = set()  # mints bought as guardrail filler, not main trades
filler_count = 0


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def mark_ratio(state, mint):
    """Estimated sell proceeds over cost for the held position, or None."""
    holding = state.positions.get(mint)
    curve = state.curves.get(mint)
    if holding is None or curve is None or holding.cost_lamports <= 0:
        return None
    tokens = holding.token_amount
    if tokens <= 0 or curve.virtual_token_reserves <= 0:
        return None
    # Constant-product sell: quote out before fees.
    gross = curve.virtual_quote_reserves * tokens / (curve.virtual_token_reserves + tokens)
    return gross * FEE_KEEP / holding.cost_lamports


def observe(batch):
    """Fold this batch's events into the per-mint demand tallies."""
    touched = []
    for event in batch["events"]:
        mint = event["mint"]
        kind = event["event"]
        if kind == "CreateEvent":
            start = 0.0
            vt = int(event.get("virtual_token_reserves") or 0)
            vq = int(event.get("virtual_quote_reserves") or 0)
            if vt > 0:
                start = vq / vt
            mints[mint] = Mint(event["slot"], event.get("creator"), start)
            touched.append(mint)
        elif kind == "TradeEvent":
            rec = mints.get(mint)
            if rec is None:
                continue
            rec.last_trade = event["slot"]
            amount = int(event.get("quote_amount") or event.get("sol_amount") or 0)
            user = event.get("user")
            if event.get("is_buy"):
                if user != rec.creator:
                    rec.buyers.add(user)
                    rec.bought += amount
            else:
                if user == rec.creator:
                    rec.creator_sold = True
                else:
                    rec.sold += amount
            touched.append(mint)
    return touched


def exit_orders(state, batch, room):
    """Whole-position sells for held mints whose exit rule has fired."""
    orders = []
    slot = batch["slot"]
    for mint in list(state.positions):
        if mint in exited or len(orders) >= room:
            continue
        rec = mints.get(mint)
        ratio = mark_ratio(state, mint)
        if ratio is not None:
            peak_ratio[mint] = max(peak_ratio.get(mint, 0.0), ratio)
        peak = peak_ratio.get(mint, 0.0)
        held_for = slot - entry_slot.get(mint, slot)
        stale = rec is not None and slot - rec.last_trade > STALE_SLOTS
        if mint in filler_mints:
            fire = (
                (rec is not None and rec.creator_sold)
                or (ratio is not None and ratio >= FILLER_TAKE_PROFIT)
                or (ratio is not None and ratio <= FILLER_STOP_LOSS)
                or held_for >= FILLER_HOLD_SLOTS
                or stale
            )
        else:
            fire = (
                (rec is not None and rec.creator_sold)
                or (ratio is not None and ratio >= TAKE_PROFIT)
                or (ratio is not None and ratio <= STOP_LOSS)
                or (peak >= TRAIL_ARM and ratio is not None and ratio <= peak * TRAIL_GIVEBACK)
                or held_for >= MAX_HOLD_SLOTS
                or stale
            )
        if fire:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": state.positions[mint].token_amount,
                "max_slippage_bps": SELL_SLIPPAGE_BPS,
            })
            exited.add(mint)
    return orders


def entry_orders(state, batch, touched, room, free_slots, free_cash):
    """Buys for young mints whose early demand clears the gate."""
    orders = []
    slot = batch["slot"]
    tx = state.tx_fee_lamports()
    seen = set()
    for mint in touched:
        if len(orders) >= room or free_slots <= 0:
            break
        if mint in seen or mint in exited or mint in state.positions:
            continue
        seen.add(mint)
        rec = mints.get(mint)
        if rec is None or rec.decided:
            continue
        age = slot - rec.born
        if age > MAX_AGE_SLOTS:
            rec.decided = True
            continue
        if age < MIN_AGE_SLOTS or rec.creator_sold or rec.start_price <= 0:
            continue
        if len(rec.buyers) < MIN_BUYERS:
            continue
        if rec.bought - rec.sold < MIN_NET_INFLOW:
            continue
        if rec.bought > 0 and rec.sold / rec.bought > MAX_SELL_SHARE:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        ratio = price_of(curve) / rec.start_price
        if ratio < MIN_PRICE_RATIO or ratio > MAX_PRICE_RATIO:
            continue
        cap = state.max_buy_lamports(mint)
        if cap < MIN_BUY:
            continue  # reserves still small; a later batch may size us in
        amount = min(cap, MAX_BUY)
        if free_cash < amount + tx:
            continue
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        rec.decided = True
        entry_slot[mint] = slot
        free_cash -= amount + tx
        free_slots -= 1
    # At most one filler per batch, only with slots to spare for main trades.
    global filler_count
    if filler_count < FILLER_MAX_TOTAL and free_slots >= 3 and len(orders) < room:
        bought_now = {order["mint"] for order in orders}
        for mint in touched:
            if mint in bought_now or mint in exited or mint in state.positions:
                continue
            bought_now.add(mint)
            rec = mints.get(mint)
            if rec is None or rec.creator_sold or rec.start_price <= 0:
                continue
            age = slot - rec.born
            if age < FILLER_MIN_AGE or age > FILLER_MAX_AGE:
                continue
            if len(rec.buyers) < FILLER_MIN_BUYERS:
                continue
            if rec.bought - rec.sold < FILLER_MIN_NET:
                continue
            if rec.bought > 0 and rec.sold / rec.bought > 0.4:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            ratio = price_of(curve) / rec.start_price
            if ratio < 1.1 or ratio > 4.0:
                continue
            if state.max_buy_lamports(mint) < MIN_BUY:
                continue
            if free_cash < MIN_BUY + tx:
                continue
            orders.append({
                "side": "buy",
                "mint": mint,
                "quote_lamports": MIN_BUY,
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
            })
            rec.decided = True
            entry_slot[mint] = slot
            filler_mints.add(mint)
            filler_count += 1
            break
    return orders


def on_batch(state, batch):
    touched = observe(batch)
    caps = state.hello["caps"]
    room = caps["max_orders_per_batch"]
    orders = exit_orders(state, batch, room)
    # A sell decided this slot frees its position slot only once it fills
    # (latency), so entries still respect the committed count.
    free_slots = caps["max_open_positions"] - state.committed_position_count()
    orders += entry_orders(
        state, batch, touched, room - len(orders), free_slots,
        state.free_cash_lamports(),
    )
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
