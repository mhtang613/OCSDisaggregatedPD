# Phase 0 and 1 under the two optimizations

Same grid as `p1_REPORT.md` (2+2 and 8+8, medium size, loads 5 / 15 / 40
req/s per prefill instance, reconfiguration 10 to 100 ms, 50 GiB/s for both
fabrics), re-run with:

- `wait`: the non-preemptive port policy (`pd_transfer.policy: wait`), LOAD
  routing. Sessions `*_wait`.
- `wait+circuit`: `wait` plus circuit-aware decode routing
  (`--request-routing-policy CIRCUIT`, load tolerance 0.1). Sessions
  `*_wait_circuit`.

192 sessions in the phase 1 table (`p1.md`), all with full request counts;
consistency check passes on the extremes (first ITL minus handoff delay in
the 11 to 31 ms band). Plots: `p1_reconfig_*.png`, with greedy as circles,
`wait` as triangles, `wait+circuit` as squares.

## Mean handoff delay, ms (EPS is 0.3 to 0.4 everywhere)

Columns within each variant: reconfiguration 10, 20, 50, 100 ms.

| topology, load | greedy | wait | wait + circuit |
|---|---|---|---|
| 2+2 low | 3.8 / 10.7 / 45 / 148 | 1.3 / 3.6 / 14 / 99 | 0.3 / 0.9 / 3.9 / 9.7 |
| 2+2 mid | 8.7 / 27 / 473 / 1,969 | 2.8 / 8.7 / 151 / 132 | 0.3 / 0.5 / 1.7 / 4.9 |
| 2+2 high | 85 / 1,071 / 3,828 / 8,461 | 8.5 / 364 / 2,110 / 3,025 | 0.3 / 0.4 / 1.0 / 2.6 |
| 8+8 low | 4.0 / 26 / 431 / 842 | 1.2 / 7.7 / 66 / 237 | 0.3 / 0.9 / 3.9 / 8.9 |
| 8+8 mid | 254 / 1,305 / 6,457 / 10,043 | 3.3 / 82 / 1,838 / 7,036 | 0.3 / 0.5 / 1.5 / 3.2 |
| 8+8 high | 2,997 / 8,739 / 9,948 / 22,667 | 2,133 / 3,704 / 11,007 / 21,327 | 0.3 / 0.4 / 0.8 / 2.0 |

## p99 TPOT, ms (EPS and shadow: 11.7 to 15.1)

| topology, load | greedy | wait | wait + circuit |
|---|---|---|---|
| 2+2 high | 15.3 / 34 / 91 / 183 | 15.0 / 21 / 58 / 88 | 14.9 / 14.9 / 14.9 / 14.9 |
| 8+8 mid | 22 / 57 / 161 / 230 | 12.9 / 17.5 / 55 / 169 | 12.9 / 12.9 / 12.9 / 12.9 |
| 8+8 high | 105 / 190 / 228 / 586 | 70 / 118 / 280 / 526 | 15.1 / 15.0 / 15.1 / 15.1 |

## Reconfigurations per run

| topology, load | transfers | greedy | wait | wait + circuit |
|---|---|---|---|---|
| 2+2 high | 160 | 147 to 152 | 112 to 143 | **2** |
| 8+8 mid | 240 | 232 to 240 | 198 to 240 | **8** |
| 8+8 high | 640 | 626 to 640 | 598 to 640 | **8** |

## What it shows

1. **`wait` alone removes the cascade but not the problem.** At the low end
   it is a 3x to 5x improvement (2+2 mid at 20 ms: 27 to 8.7 ms; 8+8 mid at
   20 ms: 1,305 to 82 ms), and p99 TPOT returns to the EPS level for low and
   most mid cells. At high load it is still seconds: reconfigurations stay
   near the transfer count because LOAD routing scatters every prefill
   instance's requests over every decode instance, and with one port there
   is simply no circuit to reuse.

2. **`wait + circuit` makes the OCS match EPS at every point in the grid.**
   Mean handoff delay is 0.3 to 10 ms against EPS's 0.3 to 0.4, p99 TPOT is
   identical to EPS to the tenth of a millisecond, and the reconfiguration
   count collapses to the number of prefill instances: the router settles
   on one circuit per prefill instance (a perfect matching, 0 to 9, 1 to 10,
   ..., 7 to 8 at 8+8) after the first request and never moves it. The
   residual delay at 100 ms is the one warm-up reconfiguration per pair
   averaged over the run, which is why it shrinks as the request count
   grows (10 ms at 20 requests, 2 ms at 640).

3. **Decode load stays balanced under CIRCUIT.** At 8+8 high, 100 ms, the
   per-decode request counts are 78 to 81, the same spread as EPS (77 to
   83). The tolerance of 0.1 never had to be exercised at these loads: with
   Poisson arrivals spread across eight prefill instances, one circuit per
   prefill instance already balances the decode side.

4. **Reconfiguration latency stops mattering.** Under `wait + circuit` every
   metric is flat from 10 to 100 ms. The MEMS switching time is paid once
   per pair and then amortized; the circuits are effectively static. That is
   the proposal's claim, and on this workload it holds completely.

## Two caveats before this is used as a result

- **The LOAD baseline for `greedy` and `wait` is unfair to itself.** The
  router's load score counts a decode instance's waiting and running
  requests, but a request whose KV is still in the handoff queue belongs to
  neither, so a decode instance with a large transfer backlog looks empty
  and LOAD keeps sending to it. At 8+8 high, 100 ms, `wait` put 281
  requests on one decode instance and 10 on another. Counting queued
  handoffs in the load score is a one-line fix in `Router._load_score`; it
  would make the `greedy` and `wait` rows better (less pile-up) but not
  change the ordering, since their reconfiguration counts are set by pair
  scatter, not by load imbalance. `CIRCUIT` and EPS are unaffected
  (balanced to within 3 requests).

- **EPS never queued.** Its handoff delay is 0.3 ms in every cell, so this
  grid shows the OCS *matching* a congestion-free packet fabric, not beating
  one. A regime where the OCS wins needs the EPS link loaded: the large
  request tier (phase 3) or a lower EPS `link_bw`.

## Next

- Fix the load score (count queued handoffs), re-run only the `wait` rows
  at 8+8 high to confirm it does not change the conclusion.
- Phase 3 (request size) under `wait + circuit` against a loaded EPS; this
  is where a difference, if any, will appear.
- Phase 4 (ports) is now less urgent: CIRCUIT routing achieved standing
  circuits with one port. It remains the right experiment for asymmetric
  topologies (2+4, 4+2) where a one-port matching cannot cover every pair.
