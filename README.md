# Pump Paper 6h Sprint

![make.fun](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe.svg)
![rank](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/rayarvan77/pump-paper-6h-sprint/rank.svg)
![reward](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/rayarvan77/pump-paper-6h-sprint/reward.svg)

Entry for the [make.fun bounty](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe):
a deterministic Python bot for the pumpfun-replay/v2 harness, starting from
10 SOL of paper money over a 6-hour forward window.

## Strategy

- **Entry:** only young coins (minutes old) where a crowd of distinct
  buyers has pushed serious net SOL in with a clear buy-side tilt, and the
  price has not already run too far from birth. Small tickets (~0.05 SOL,
  shrunk by the 1%-of-reserves cap), at most five open positions, one entry
  per coin. Dev-window grading punished churn hard, so selectivity and
  small size won over ticket size.
- **Exit:** take profit at 2.5x, hard stop at 0.75x, a trailing stop once a
  position is up 1.5x, plus time and staleness stops so capital keeps
  turning over inside the short window.
- **Guardrails:** new risk stops if marked equity falls under 9 SOL; the
  distinct-coin pace is tracked against the 20-coin minimum over the 6h
  window and the entry bar drops when pace lags, so the round-trip
  minimum is met rather than missed.
- **Determinism:** no clock, network, environment or random reads; the same
  replay always produces the same orders.

`main.py` is the entrypoint; `vendor/makefun_bot.py` is the house Python
shim from the competition kit, unmodified.
