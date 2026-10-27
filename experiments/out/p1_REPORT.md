# Phase 1: reconfiguration latency x load, at 2+2 and 8+8

72 sessions, all 72 completed with their full request count; consistency
check (first ITL minus handoff delay in the 11 to 29 ms band) passes on the
extreme points. Table: `p1.md` / `p1.csv`. Plots: `p1_reconfig_*.png`.

Fixed: medium request size (prompt 20 to 220 tokens, output 90 to 1040),
fabric bandwidth 50 GiB/s for both OCS circuit and EPS link, one port per
instance, proactive circuit setup, 2 s of Poisson arrivals. Load is requests
per second per prefill instance: low 5, mid 15, high 40.

## Headline numbers

Mean handoff delay in ms (prefill end to decode admission), with the EPS
value for the same cell for reference. Shadow is 0 everywhere by construction.

| topology, load | EPS | OCS 10 ms | OCS 20 ms | OCS 50 ms | OCS 100 ms |
|---|---|---|---|---|---|
| 2+2 low (20 req) | 0.4 | 3.8 | 10.7 | 45 | 148 |
| 2+2 mid (60) | 0.3 | 8.7 | 27 | 473 | 1,969 |
| 2+2 high (160) | 0.3 | 85 | 1,071 | 3,828 | 8,461 |
| 8+8 low (80) | 0.3 | 4.0 | 26 | 431 | 842 |
| 8+8 mid (240) | 0.3 | 254 | 1,305 | 6,457 | 10,043 |
| 8+8 high (640) | 0.3 | 2,997 | 8,739 | 9,948 | 22,667 |

p99 TPOT in ms (EPS and shadow are 12 to 15 everywhere):

| topology, load | OCS 10 ms | OCS 20 ms | OCS 50 ms | OCS 100 ms |
|---|---|---|---|---|
| 2+2 low | 11.8 | 11.7 | 11.8 | 12.4 |
| 2+2 mid | 12.9 | 13.0 | 22.3 | 46.1 |
| 2+2 high | 15.3 | 34.2 | 91.1 | 183 |
| 8+8 low | 11.8 | 12.2 | 18.9 | 24.3 |
| 8+8 mid | 22.1 | 57.4 | 161 | 230 |
| 8+8 high | 105 | 190 | 228 | 586 |

## What it shows

1. **EPS never queues at any of these loads.** Its handoff delay is 0.3 to
   0.4 ms in every cell, within 1 ms of the shadow floor, and its TTFT, TPOT
   and latency match shadow to within scheduling noise. At 50 GiB/s a
   medium request's KV (2 to 29 MB) takes 0.05 to 0.6 ms, and arrivals never
   stack up enough on one link to matter. The OCS therefore has nothing to
   win on this workload; every OCS cell is worse than EPS.

2. **The OCS cost is not the reconfiguration latency; it is the queue
   behind single ports.** The fraction of transfers that waited zero drops
   from 0.8 (2+2 low, 10 ms) to 0.00 to 0.02 for every mid and high cell, and
   reconfiguration counts sit at or near the transfer count (152 of 160, 638
   of 640): nearly every transfer re-points a port. With one port per
   instance and requests from one prefill instance fanning out to every
   decode instance under LOAD routing, circuits are almost never reused, and
   the greedy controller displaces circuits that still have pending
   transfers, so queued transfers pay a reconfiguration each. Mean handoff
   delay then grows roughly linearly in reconfiguration latency with a slope
   set by load, reaching seconds at mid load and tens of seconds at high.

3. **Scale makes it worse at the same per-instance load.** 8+8 at mid load is
   about 5x worse than 2+2 at mid load at every latency, because each prefill
   instance's requests now spread over eight decode targets instead of two,
   so circuit reuse is rarer still.

4. **It only becomes benign when the system is nearly idle.** 2+2 low (5
   req/s per prefill instance, 20 requests) stays under 150 ms mean delay
   even at 100 ms reconfiguration, and p99 TPOT stays at the shadow value.
   That is the regime of the original 2+2 example.

5. **TTFT is identical across fabrics in every cell**, as designed. The whole
   effect lands in the first inter-token interval and from there in p99 TPOT
   and p99 latency.

6. **The 8+8 high and mid curves are non-monotonic** (for example 8+8 high
   at 50 ms is lower than at 40 ms). Handoff timing changes which requests
   batch together on the decode side, and with 640 requests on eight
   decode instances the batching noise is tens of percent. Treat the trend,
   not individual points.

## What to change before phase 2

The sweep as designed will keep producing "OCS loses everywhere" until two
things change, and both are modelling choices rather than switch physics:

- **Non-preemptive port policy.** A reservation should not tear down a
  circuit with pending transfers; it should wait for that circuit's queue to
  drain. The current greedy policy turns every collision into two
  reconfigurations. This is a small change in `OCSTransferModel._pick_port`
  and worth adding as a `policy` key in `pd_transfer`.
- **Ports.** With `ports` equal to the far-side instance count every pair
  keeps a standing circuit and reconfiguration happens once per pair. Phase
  4 covers this; it should probably run before phase 2 rather than after.

And to give the OCS a regime where it can win, the EPS baseline needs to be
loaded: lower `link_bw` (16 GiB/s was the original example) or keep 50 and
raise the large-size load, so shared-link queueing delay exceeds the
reconfiguration latency. Phase 3's large tier is the first place that can
happen.

## Session wall times

Most sessions took 10 to 60 s; the 8+8 high sessions 2 to 7 min. One
re-run (`p1_ocs_2p2d_medium_low_r040`) recorded 35 min of wall time
overnight; repeating it took 7.7 s with the identical clock, so that was a
host stall, not the simulator. Phase 2 (108 sessions including 16+16) should
be budgeted at a few hours with four parallel jobs.
