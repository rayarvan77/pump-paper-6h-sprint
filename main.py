"""Six-hour pump.fun paper sprint bot.

Idea: in a short forward window the edge is pace plus discipline. Buy young
coins only after strangers (not just the creator) have pushed real SOL in
with a clear buy-side tilt, size small, then let a 2.5x target, a trailing
stop, a hard stop and a time stop decide the exit. If the clock is running
and too few distinct coins have traded, the entry bar drops so the
20-coin round-trip guardrail is met instead of admired from cash.
Deterministic, standard library only, no clock or network reads.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
STAKE = int(0.05 * SOL)          # target ticket; the 1%-of-reserves cap may shrink it
MIN_TICKET = int(0.03 * SOL)     # below this the fees eat the trade
BIRTH_PRICE = 30e9 / 1.073e15    # virtual reserves of a fresh pump.fun curve

# Entry bar (strict phase) and the loosened bar used when pace lags.
# Dev-window grading showed the loose first cut churned 146 coins at an 11%
# win rate, so the strict bar demands a crowd, a tilt and real net inflow.
STRICT = dict(age=300, trades=20, buyers=18, share=0.80, net=8.0, chase=1.7)
LOOSE = dict(age=900, trades=10, buyers=8, share=0.65, net=2.0, chase=2.2)

TAKE_PROFIT = 2.5      # sell everything at 2.5x entry price
HARD_STOP = 0.75       # sell everything at 0.75x
TRAIL_ARM = 1.5        # once up 1.5x, protect the run
TRAIL_DROP = 0.70      # exit if price falls to 70% of its peak
MAX_HOLD_SLOTS = 2700  # about 18 minutes; a 6h window rewards turnover
STALE_SLOTS = 600      # no trades for ~4 minutes: the story is over
EQUITY_FLOOR = 9.0     # stop opening new risk below this marked equity (SOL)
PACE_SLOT = 9000       # ~1h in: start checking distinct-coin pace vs 20

stats = {}   # mint -> flow record built from the event stream
held = {}    # mint -> dict(entry_price, peak, since, last_trade)
traded = set()
start_slot = None


def price(curve):
    if curve is None or not curve.virtual_token_reserves:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def note_events(batch):
    for e in batch["events"]:
        mint = e["mint"]
        rec = stats.get(mint)
        if rec is None:
            rec = stats[mint] = dict(born=None, buy=0, sell=0, buys=0, sells=0,
                                     buyers=set(), peak=0.0, last=-1)
        if e["event"] == "CreateEvent":
            rec["born"] = e["slot"]
        elif e["event"] == "TradeEvent":
            amount = int(e.get("quote_amount") or 0)
            rec["last"] = e["slot"]
            if e.get("is_buy"):
                rec["buy"] += amount
                rec["buys"] += 1
                rec["buyers"].add(e.get("user"))
            else:
                rec["sell"] += amount
                rec["sells"] += 1
    if len(stats) > 6000:  # keep memory flat on a busy window
        for mint in [m for m, r in stats.items()
                     if m not in held and batch["slot"] - r["last"] > 7200][:2000]:
            del stats[mint]


def marked_equity(state):
    total = state.cash
    for mint, pos in state.positions.items():
        total += price(state.curves.get(mint)) * pos.token_amount * 0.98
    return total / SOL


def exit_orders(state, batch, budget):
    orders = []
    slot = batch["slot"]
    for mint, pos in list(state.positions.items()):
        curve = state.curves.get(mint)
        meta = held.get(mint)
        if curve is None or meta is None:
            continue
        now = price(curve)
        meta["peak"] = max(meta["peak"], now)
        rec = stats.get(mint)
        if rec is not None:
            meta["last_trade"] = max(meta["last_trade"], rec["last"])
        multiple = now / meta["entry_price"] if meta["entry_price"] else 0.0
        reason = (
            curve.complete
            or multiple >= TAKE_PROFIT
            or multiple <= HARD_STOP
            or (meta["peak"] >= TRAIL_ARM * meta["entry_price"]
                and now <= TRAIL_DROP * meta["peak"])
            or slot - meta["since"] >= MAX_HOLD_SLOTS
            or slot - meta["last_trade"] >= STALE_SLOTS
        )
        if reason and len(orders) < budget:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": 2000})
            del held[mint]
    return orders


def entry_orders(state, batch, budget):
    slot = batch["slot"]
    caps = state.hello["caps"]
    slots_free = caps["max_open_positions"] - state.committed_position_count()
    if slots_free <= 0 or budget <= 0:
        return []
    elapsed = slot - start_slot if start_slot is not None else 0
    # Pace against a 6h window (~54k slots): loosen when the distinct-coin
    # count falls behind the line to 20, and loosen hard late in the window
    # so the guardrail is met with small tickets instead of missed.
    loose = elapsed >= PACE_SLOT and len(traded) < min(20, 20 * elapsed / 54000)
    late = elapsed >= 36000 and len(traded) < 20
    bar = LOOSE if (loose or late) else STRICT
    loose = loose or late
    if marked_equity(state) < EQUITY_FLOOR and not loose:
        return []
    free = state.free_cash_lamports()
    tx = state.tx_fee_lamports()
    # Rank this batch's touched mints by net inflow so the best flow wins a slot.
    touched = []
    seen_now = set()
    for e in batch["events"]:
        if e["mint"] not in seen_now:
            seen_now.add(e["mint"])
            touched.append(e["mint"])
    touched.sort(key=lambda m: -(stats[m]["buy"] - stats[m]["sell"])
                 if m in stats else 0)
    orders = []
    for mint in touched:
        if len(orders) >= min(budget, slots_free):
            break
        if mint in traded or mint in held or mint in state.positions:
            continue
        rec = stats.get(mint)
        curve = state.curves.get(mint)
        if rec is None or curve is None or curve.complete or rec["born"] is None:
            continue
        age = slot - rec["born"]
        flow = rec["buy"] + rec["sell"]
        share = rec["buy"] / flow if flow else 0.0
        net_sol = (rec["buy"] - rec["sell"]) / SOL
        now = price(curve)
        if not (age <= bar["age"] and rec["buys"] + rec["sells"] >= bar["trades"]
                and len(rec["buyers"]) >= bar["buyers"]
                and share >= bar["share"] and net_sol >= bar["net"]
                and now <= bar["chase"] * BIRTH_PRICE
                and slot - rec["last"] <= 90):
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(STAKE, cap)
        if amount < (MIN_TICKET if not loose else int(0.015 * SOL)):
            continue
        if free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": 900})
        held[mint] = dict(entry_price=now, peak=now, since=slot, last_trade=slot)
        traded.add(mint)
        free -= amount + tx
    return orders


def on_batch(state, batch):
    global start_slot
    if start_slot is None:
        start_slot = batch["slot"]
    note_events(batch)
    # A rejected buy leaves a stale held record; drop records we do not own
    # and have nothing pending for.
    pending_buys = {p.order["mint"] for p in state.pending.values()
                    if p.order["side"] == "buy"}
    for mint in list(held):
        if mint not in state.positions and mint not in pending_buys \
                and batch["slot"] - held[mint]["since"] > 30:
            del held[mint]
            traded.discard(mint)
    budget = state.hello["caps"]["max_orders_per_batch"]
    orders = exit_orders(state, batch, budget)
    orders += entry_orders(state, batch, budget - len(orders))
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
