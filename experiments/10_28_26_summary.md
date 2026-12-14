# OCS-connected prefill/decode disaggregation with imbalanced ratios: summary as of 2026-10-28

## Data sources and how to reproduce them

Every number, table and plot in this file comes from the phase 5 session
archives, through one intermediate step: `experiments/aggregate.py` reads
each session's archived CSVs and writes one row per session to
`experiments/out/p5.csv`, and the tables and plots are read from that file.
The decode-balance counts in finding 5 are read from the per-request CSV of
the named sessions. Nothing is taken from a terminal log or typed by hand.
All runs are at git commit `304175d` with `serving/` and `configs/` clean;
`meta.json` in each session records the commit and dirty flag. The sweep
driver, aggregation and plot scripts gained a `p5` phase after that commit
(see "What was built"); the simulator itself did not change since the
2026-10-27 summary.

| Data | Sessions | Used for |
|---|---|---|
| Phase 5 | `results/p5_*` (336) | every table and plot below |
| Phase 1 | `results/p1_*` (192) | the balanced reference points quoted from the 2026-10-27 summary; not re-run |

Phase 5 sessions are named
`p5_<fabric>_<P>p<D>d_medium_<load>[_r<ms>][_wait][_circuit]`: fabric
`ocs` / `eps` / `shadow`; topology 2p1d, 3p1d, 1p2d, 1p3d at base scale and
8p4d, 12p4d, 4p8d, 4p12d at four times that; load low / mid / high (5 / 15 /
40 requests/s **per prefill instance**, 2 s of Poisson arrivals, so the
request count is 10 / 30 / 80 times P); reconfiguration 10, 20, 50 and
100 ms for OCS. No suffix is the greedy port policy with LOAD routing,
`_wait` the non-preemptive policy with LOAD routing, `_wait_circuit` adds
circuit-aware routing. Each folder holds `run.sh` (the exact command), the
cluster config, the terminal log, the per-request and per-transfer CSVs, a
generated `summary.md` and `meta.json`.

To regenerate all of it, from the repo root on the host with
`servingsim_docker` running (each sweep execs into the container; completed
sessions are skipped, `--force` reruns them):

```bash
python experiments/sweep.py p5 --policy greedy --jobs 4
python experiments/sweep.py p5 --jobs 4                       # wait
python experiments/sweep.py p5 --routing CIRCUIT --jobs 4     # wait + circuit

docker exec servingsim_docker bash -c "cd /app/LLMServingSim && \
    python experiments/aggregate.py p5 && cd experiments && python plot_high_load.py p5 && \
    python plot_circuit_timeline.py ../results/p5_ocs_1p3d_medium_mid_r100_wait_circuit --xmax 3000 && \
    python plot_circuit_timeline.py ../results/p5_ocs_4p12d_medium_mid_r100_wait_circuit --xmax 3000"
python .claude/skills/pd-sweep-summary/scripts/summary_tables.py p5 \
    --x-values 10,20,50,100 --out experiments/<MM_DD_YY>_summary.md
```

Generated configs and workloads land under `experiments/generated/`. The
simulator is deterministic, so a rerun reproduces every clock exactly. Six
parallel jobs on the 7.7 GB Docker VM OOM-killed three sessions (exit 137)
while the 12+4 high-load runs were in flight; each was re-run alone and
completed in seconds, so the failures were memory pressure rather than a
property of the cell. Four jobs is the safe setting.

## The question

Can a MEMS optical circuit switch (OCS) connect prefill and decode clusters
for disaggregated LLM serving without its reconfiguration latency hurting
end-to-end latency, if the inference scheduler sets circuits up proactively
and routes with the fabric in mind? The 2026-10-27 summary answered yes for
symmetric clusters, where circuit-aware routing finds a one-to-one
prefill-to-decode matching and never reconfigures again. This sweep asks
what happens when no such matching exists: more prefill instances than
decode instances (2:1, 3:1) and the reverse (1:2, 1:3), each with one
fabric port per instance.

## What was built

| Piece | Where | What it does |
|---|---|---|
| Phase `p5` | `experiments/sweep.py` | the eight imbalanced topologies x load x 10 / 20 / 50 / 100 ms, with the same three OCS variants and EPS / shadow references as phase 1 |
| `p5` plots | `experiments/aggregate.py`, `experiments/plot_high_load.py` | the reconfiguration-axis plots now accept `p5`; the high-load comparison script takes the phase as an argument |
| Circuit timeline | `experiments/plot_circuit_timeline.py` | for an OCS session: decode load per instance against the decode each prefill port is wired to, one lane per prefill, with each reconfiguration and transfer marked; `--xmax` zooms |
| Figure replay fix | `.claude/skills/pd-ocs-experiment/scripts/make_figures.py` | the per-session timeline's OCS replay predated the `wait` policy and aborted on every `_wait` session; it now passes the policy's `displace` argument through |

No simulator or model code changed.

## What was run

| Variant | Sessions | Topologies | Loads | reconfig_ms |
|---|---|---|---|---|
| greedy | 96 | 1p2d, 1p3d, 2p1d, 3p1d, 4p8d, 4p12d, 8p4d, 12p4d | low, mid, high | 10, 20, 50, 100 |
| wait | 96 | 1p2d, 1p3d, 2p1d, 3p1d, 4p8d, 4p12d, 8p4d, 12p4d | low, mid, high | 10, 20, 50, 100 |
| wait + circuit | 96 | 1p2d, 1p3d, 2p1d, 3p1d, 4p8d, 4p12d, 8p4d, 12p4d | low, mid, high | 10, 20, 50, 100 |
| eps | 24 | 1p2d, 1p3d, 2p1d, 3p1d, 4p8d, 4p12d, 8p4d, 12p4d | low, mid, high | - |
| shadow | 24 | 1p2d, 1p3d, 2p1d, 3p1d, 4p8d, 4p12d, 8p4d, 12p4d | low, mid, high | - |

- **greedy**: the original controller. A reservation re-points the port whose circuit frees soonest, displacing circuits that still have reservations.
- **wait**: non-preemptive. A reservation takes only an unconnected port or one nobody is waiting on; otherwise it is deferred to transfer time.
- **wait + circuit**: `wait` plus `--request-routing-policy CIRCUIT`, which picks the decode instance with the cheapest fabric path among those within 10% of `max_num_seqs` of the least-loaded one.
- **EPS**: FIFO packet links at the same 50 GiB/s. **shadow**: the original per-layer in-simulator transfer with an instant handoff.

Fixed choices: 50 GiB/s for both fabrics, Poisson arrivals for 2 s, request
count = rate x P x 2, medium requests (prompt and output 10x the base
trace), Llama-3.1-8B on RTXPRO6000 profiles, one port per instance.

## Findings

**1. More prefill than decode instances is where the OCS fails; more
decode than prefill is fine.** With more decode than prefill instances
(1+2, 1+3, 4+8, 4+12) the OCS with wait + circuit matches the EPS at every
load and every reconfiguration latency, as in the symmetric case: p99 TPOT
is within 0.5 ms of EPS on all twelve cells. It is not because the switch
never moves: these runs do reconfigure, 1 to 22 times per run, whenever
the connected decode instance fills past the load tolerance (finding 5).
Those switches are rare and overlap the prefill, so they cost nothing
visible. With more prefill than decode instances (2+1, 3+1, 8+4, 12+4)
the OCS loses at every point, and mean handoff delay grows linearly with
reconfiguration latency, reaching seconds at mid load and over ten seconds
at high load.

**2. On the prefill-heavy side every transfer reconfigures, under every
policy.** The reconfiguration table is the mechanism: at 2+1 and 3+1 the
count equals the transfer count (20 / 60 / 160 and 30 / 90 / 240) for
greedy, wait and wait + circuit alike, and the three variants' rows at 2+1
and 3+1 are identical for wait and wait + circuit. A decode instance with
one port can hold a circuit to one prefill instance at a time, and
consecutive transfers arrive from different prefill instances, so the port
must re-point for nearly every one. Routing has nothing to choose with a
single decode instance, which is why circuit-aware routing adds exactly
nothing there.

**3. The decode port is a serial resource, and it is oversubscribed as
soon as arrival rate times reconfiguration latency exceeds one.** Each
transfer occupies the decode port for one reconfiguration, so the offered
switch occupancy is the request rate reaching that decode instance times
the reconfiguration latency. Where it is below one, handoff delay stays at
tens of milliseconds; above one, the queue grows for the whole run.

| Cell | Requests/s per decode instance | Occupancy at 10 / 100 ms | Mean handoff at 10 / 100 ms, wait + circuit (ms) |
|---|---|---|---|
| 2+1 low | 10 | 0.1 / 1.0 | 1.3 / 137 |
| 2+1 high | 80 | 0.8 / 8.0 | 16 / 6,694 |
| 3+1 mid | 45 | 0.45 / 4.5 | 9.2 / 3,707 |
| 3+1 high | 120 | 1.2 / 12 | 376 / 12,220 |
| 12+4 high | 120 | 1.2 / 12 | 815 / 16,589 |

The EPS at the same cells never queues (0.3 to 0.4 ms), because one
request's KV at 50 GiB/s takes about 0.3 ms of link time (the
`transfer_ms_mean` column of `out/p5.csv`) where the OCS adds a 10 to
100 ms reconfiguration per transfer.

**4. At 8+4 and 12+4 circuit-aware routing still helps, by a factor of 5 to
20 at 10 ms, but cannot close the gap.** With four decode instances the
router can keep a prefill instance on the decode it is already connected
to while that decode stays within the load tolerance. That cuts
reconfigurations from 640 to 555 at 8+4 high and from 960 to 887 at 12+4
high, and mean handoff at 10 ms from 2,892 to 153 ms and from 4,725 to
815 ms. It is not enough: eight prefill instances still share four decode
ports, so each port alternates between at least two sources.

**5. On the decode-heavy side circuit-aware routing concentrates load, and
at low load that costs a little latency.** With one prefill instance the
router holds its circuit to one decode instance until the load tolerance
(10% of `max_num_seqs`, about 13 requests) is exceeded. At 1+2 low all 10
requests go to one decode instance against 5 / 5 under EPS, and p99 latency
is 2.6% above EPS (12,109 against 11,802 ms) because the decode batches are
larger. At high load the tolerance binds and balance is within 6 requests
of EPS (1+3 high: 29 / 28 / 23 against 26 / 27 / 27; 4+12 high: 25 to 29
per instance against 25 to 30), and p99 latency matches EPS to within
0.5%. The tolerance is a knob between reconfiguration count and balance;
this sweep ran only its default.

The figure below shows the mechanism on one session, 1+3 mid at 100 ms
(30 requests, 3 reconfigurations). The first reconfiguration is unavoidable:
the port starts unconnected. The next two fire exactly when the connected
decode instance's load crosses the dashed cutoff (least-loaded instance
plus the tolerance) while another instance sits empty; the router then
moves the prefill's port to the emptier instance and holds it. After
arrivals end at 2 s the last circuit is never touched again.

![decode load against the prefill port's circuit, 1+3 mid, 100 ms](out/circuit_timeline_p5_ocs_1p3d_medium_mid_r100_wait_circuit_zoom.png)

Top: requests resident on each decode instance; dashed, the router's
cutoff. Bottom: the decode the prefill port is wired to, one hatched block
per 100 ms reconfiguration, one tick per KV transfer. The full-run version
is `out/circuit_timeline_p5_ocs_1p3d_medium_mid_r100_wait_circuit.png`.
The router scores load as waiting x 4 plus running over `max_num_seqs`,
while the panel plots resident requests, which is why the second switch
lands at 14 rather than on the line.

The same picture at 4+12 mid, 100 ms (120 requests, 12 reconfigurations):

![decode load against the prefill ports' circuits, 4+12 mid, 100 ms](out/circuit_timeline_p5_ocs_4p12d_medium_mid_r100_wait_circuit_zoom.png)

One lane per prefill port. Each port's first reconfiguration connects it to
its own decode instance (5, 6, 7, 8), and the four ports then move in
lockstep: the four connected decodes fill to the cutoff together near 1 s,
all four ports switch to empty instances 9 to 12, those fill by 1.8 s, and
the ports switch once more to 13, 14, 15 and 4. Arrivals end at 2 s and
the last circuits are held for the rest of the run, so the count is three
waves of four. Twelve decode instances are reached through twelve
reconfigurations, one per instance, and no decode ever receives KV over a
port it was not already wired to.

**6. The port rule from the 2026-10-27 summary is confirmed in both
directions.** A static full matching needs each decode instance to hold
ceil(P/D) circuits and each prefill instance ceil(D/P). On the decode-heavy
side ceil(D/P) is 2 or 3 for the prefill side but the router never needs
them: one prefill instance sends to one decode at a time and only switches
when balance forces it, so one port suffices. On the prefill-heavy side
the decode instance needs 2 (2+1, 8+4) or 3 (3+1, 12+4) ports and has one.
Phase 4's `far` port setting gives exactly that count and is the next
experiment.

## Headline table

Mean handoff delay in ms at 10 / 100 ms reconfiguration, high load; EPS
is a single value per cell. Full tables for every cell, load and metric
are under "Full tables".

| Cell | greedy | wait | wait + circuit | EPS |
|---|---|---|---|---|
| 1+3 high | 12.6 / 2,660 | 5.3 / 1,250 | 0.5 / 17.5 | 0.4 |
| 4+12 high | 292 / 2,450 | 24.0 / 2,709 | 0.5 / 19.4 | 0.3 |
| 3+1 high | 932 / 18,309 | 376 / 12,220 | 376 / 12,220 | 0.3 |
| 12+4 high | 4,879 / 36,946 | 4,725 / 38,953 | 815 / 16,589 | 0.3 |

Reconfigurations per run at the same cells (transfers in parentheses):

| Cell | greedy | wait | wait + circuit |
|---|---|---|---|
| 1+3 high (80) | 71 / 35 | 64 / 29 | 5 / 5 |
| 4+12 high (320) | 314 / 128 | 309 / 199 | 21 / 21 |
| 3+1 high (240) | 240 / 240 | 240 / 240 | 240 / 240 |
| 12+4 high (960) | 960 / 960 | 959 / 959 | 887 / 870 |

## Plots

### OCS wait + circuit against EPS, high load

![OCS wait+circuit vs EPS, high load](out/p5_high_circuit_vs_eps.png)

Solid squares are OCS wait + circuit, dashed lines EPS, one colour per
topology, x = reconfiguration latency. The four decode-heavy topologies lie
on their EPS lines in every panel; the four prefill-heavy ones rise
linearly, and their reconfiguration counts sit at the transfer count.

### OCS wait + circuit against the original greedy controller, high load

![OCS wait+circuit vs OCS greedy, high load, log y](out/p5_high_circuit_vs_greedy.png)

Same markers, greedy dashed with circles, three panels on a log axis. On
the decode-heavy side the gap is two to three orders of magnitude; on the
prefill-heavy side it is a factor of 2 to 6 and both controllers reconfigure
on nearly every transfer.

## Full tables

#### Mean handoff delay (ms)

Columns within each OCS variant: reconfig_ms = 10 / 20 / 50 / 100. EPS and shadow are single runs per cell.

| Cell | greedy | wait | wait + circuit | EPS | shadow |
|---|---|---|---|---|---|
| 1+2 low | 0.4 / 5.9 / 37.1 / 92.1 | 0.4 / 5.9 / 37.1 / 92.1 | 0.4 / 0.9 / 3.9 / 8.9 | 0.4 | 0.0 |
| 1+2 mid | 3.0 / 13.1 / 58.8 / 178.2 | 1.0 / 6.7 / 32.4 / 73.4 | 0.3 / 0.7 / 2.7 / 8.0 | 0.4 | 0.0 |
| 1+2 high | 9.3 / 25.1 / 292.3 / 236.2 | 4.4 / 10.5 / 48.2 / 71.2 | 0.5 / 0.9 / 3.0 / 12.6 | 0.4 | 0.0 |
| 1+3 low | 3.1 / 15.1 / 68.1 / 168.1 | 1.4 / 7.9 / 42.1 / 98.1 | 0.4 / 0.9 / 3.9 / 8.9 | 0.4 | 0.0 |
| 1+3 mid | 5.1 / 20.8 / 79.9 / 234.8 | 1.8 / 8.5 / 40.1 / 152.6 | 0.3 / 0.9 / 3.9 / 10.8 | 0.4 | 0.0 |
| 1+3 high | 12.6 / 45.9 / 662.5 / 2,660.0 | 5.3 / 25.1 / 269.0 / 1,250.0 | 0.5 / 1.1 / 4.5 / 17.5 | 0.4 | 0.0 |
| 2+1 low | 3.8 / 16.7 / 70.5 / 244.4 | 1.3 / 8.4 / 45.5 / 137.3 | 1.3 / 8.4 / 45.5 / 137.3 | 0.4 | 0.0 |
| 2+1 mid | 14.9 / 100.3 / 1,116.8 / 3,423.5 | 4.4 / 19.9 / 401.1 / 1,860.1 | 4.4 / 19.9 / 401.1 / 1,860.1 | 0.3 | 0.0 |
| 2+1 high | 169.5 / 1,202.1 / 4,549.1 / 10,122.5 | 16.4 / 532.2 / 2,834.7 / 6,693.8 | 16.4 / 532.2 / 2,834.7 / 6,693.8 | 0.3 | 0.0 |
| 3+1 low | 6.7 / 25.0 / 110.0 / 688.6 | 2.0 / 9.6 / 54.5 / 268.9 | 2.0 / 9.6 / 54.5 / 268.9 | 0.4 | 0.0 |
| 3+1 mid | 57.5 / 534.5 / 2,673.2 / 6,414.9 | 9.2 / 115.5 / 1,319.3 / 3,707.1 | 9.2 / 115.5 / 1,319.3 / 3,707.1 | 0.3 | 0.0 |
| 3+1 high | 932.1 / 2,861.2 / 8,654.0 / 18,308.5 | 376.0 / 1,649.1 / 5,609.6 / 12,219.8 | 376.0 / 1,649.1 / 5,609.6 / 12,219.8 | 0.3 | 0.0 |
| 4+8 low | 0.3 / 6.6 / 126.2 / 127.4 | 0.3 / 6.6 / 42.8 / 95.5 | 0.3 / 0.9 / 3.9 / 8.9 | 0.4 | 0.0 |
| 4+8 mid | 7.0 / 157.2 / 483.4 / 2,771.1 | 1.2 / 11.5 / 646.2 / 2,325.7 | 0.3 / 0.8 / 3.1 / 8.4 | 0.3 | 0.0 |
| 4+8 high | 832.6 / 958.6 / 4,861.9 / 16,939.5 | 12.0 / 722.1 / 2,767.8 / 8,996.6 | 0.9 / 3.2 / 3.4 / 12.5 | 0.3 | 0.0 |
| 4+12 low | 1.2 / 9.0 / 82.0 / 299.0 | 0.6 / 7.0 / 41.8 / 98.8 | 0.3 / 0.9 / 3.9 / 8.9 | 0.4 | 0.0 |
| 4+12 mid | 5.7 / 99.9 / 305.8 / 1,034.5 | 1.0 / 8.5 / 134.4 / 906.9 | 0.3 / 1.0 / 4.3 / 12.2 | 0.3 | 0.0 |
| 4+12 high | 291.7 / 1,363.7 / 3,515.4 / 2,450.1 | 24.0 / 361.2 / 2,454.8 / 2,708.9 | 0.5 / 1.2 / 5.5 / 19.4 | 0.3 | 0.0 |
| 8+4 low | 5.5 / 46.9 / 967.4 / 1,221.7 | 1.3 / 9.8 / 55.1 / 1,225.8 | 0.3 / 6.8 / 39.4 / 208.3 | 0.3 | 0.0 |
| 8+4 mid | 683.4 / 2,302.0 / 7,817.2 / 6,116.8 | 6.8 / 1,423.5 / 3,632.4 / 2,861.9 | 1.9 / 11.7 / 534.4 / 2,060.5 | 0.3 | 0.0 |
| 8+4 high | 4,267.9 / 8,667.1 / 18,558.1 / 42,148.2 | 2,891.9 / 7,057.7 / 13,159.9 / 22,877.0 | 153.4 / 1,036.0 / 3,810.8 / 8,841.6 | 0.3 | 0.0 |
| 12+4 low | 12.5 / 58.8 / 1,650.6 / 3,555.0 | 1.5 / 12.8 / 174.1 / 1,747.3 | 0.3 / 7.0 / 54.5 / 570.2 | 0.3 | 0.0 |
| 12+4 mid | 1,451.2 / 3,530.9 / 6,929.9 / 14,237.8 | 621.5 / 2,897.0 / 4,911.8 / 4,333.1 | 5.3 / 72.5 / 1,504.4 / 4,023.1 | 0.3 | 0.0 |
| 12+4 high | 4,879.1 / 13,143.2 / 23,934.0 / 36,946.4 | 4,725.2 / 7,545.6 / 19,783.3 / 38,952.9 | 815.3 / 2,609.0 / 7,409.0 / 16,589.0 | 0.3 | 0.0 |


#### p99 TPOT (ms)

Columns within each OCS variant: reconfig_ms = 10 / 20 / 50 / 100. EPS and shadow are single runs per cell.

| Cell | greedy | wait | wait + circuit | EPS | shadow |
|---|---|---|---|---|---|
| 1+2 low | 11.4 / 11.4 / 11.6 / 12.0 | 11.4 / 11.4 / 11.6 / 12.0 | 11.8 / 11.7 / 11.8 / 11.8 | 11.4 | 11.4 |
| 1+2 mid | 12.0 / 12.0 / 13.1 / 13.6 | 12.0 / 12.0 / 12.3 / 12.7 | 12.0 / 11.9 / 11.9 / 12.0 | 12.0 | 12.0 |
| 1+2 high | 13.3 / 13.4 / 17.9 / 17.6 | 13.3 / 13.4 / 13.6 / 13.7 | 13.3 / 13.3 / 13.3 / 13.4 | 13.4 | 13.3 |
| 1+3 low | 11.3 / 11.4 / 11.6 / 12.0 | 11.3 / 11.4 / 11.6 / 12.0 | 11.8 / 11.7 / 11.8 / 11.8 | 11.3 | 11.3 |
| 1+3 mid | 11.9 / 12.2 / 14.2 / 15.8 | 11.7 / 11.9 / 12.1 / 13.7 | 11.8 / 11.8 / 11.8 / 11.9 | 11.7 | 11.7 |
| 1+3 high | 12.8 / 13.3 / 24.2 / 56.0 | 12.7 / 13.1 / 16.4 / 28.7 | 12.9 / 12.9 / 12.9 / 13.0 | 12.8 | 12.8 |
| 2+1 low | 12.5 / 12.6 / 12.9 / 15.3 | 12.5 / 12.6 / 12.9 / 13.9 | 12.5 / 12.6 / 12.9 / 13.9 | 12.5 | 12.5 |
| 2+1 mid | 14.1 / 15.0 / 34.0 / 72.7 | 14.0 / 14.1 / 21.3 / 47.3 | 14.0 / 14.1 / 21.3 / 47.3 | 14.0 | 14.0 |
| 2+1 high | 20.4 / 40.1 / 101.9 / 203.8 | 18.4 / 27.8 / 70.4 / 142.0 | 18.4 / 27.8 / 70.4 / 142.0 | 18.4 | 18.4 |
| 3+1 low | 13.0 / 13.2 / 15.6 / 28.8 | 13.0 / 13.0 / 13.2 / 19.3 | 13.0 / 13.0 / 13.2 / 19.3 | 13.0 | 13.0 |
| 3+1 mid | 15.6 / 26.7 / 72.0 / 147.3 | 15.2 / 17.4 / 44.2 / 92.8 | 15.2 / 17.4 / 44.2 / 92.8 | 15.2 | 15.2 |
| 3+1 high | 41.4 / 83.2 / 204.1 / 405.9 | 29.3 / 57.8 / 144.3 / 282.7 | 29.3 / 57.8 / 144.3 / 282.7 | 22.4 | 22.4 |
| 4+8 low | 11.4 / 11.5 / 16.0 / 14.6 | 11.4 / 11.5 / 11.8 / 12.4 | 11.8 / 11.8 / 11.8 / 11.8 | 11.4 | 11.4 |
| 4+8 mid | 12.0 / 15.4 / 24.1 / 91.8 | 11.9 / 12.1 / 29.1 / 77.8 | 12.1 / 12.1 / 12.1 / 12.2 | 11.9 | 11.9 |
| 4+8 high | 35.8 / 36.1 / 112.7 / 385.4 | 13.4 / 28.7 / 67.7 / 193.4 | 13.3 / 13.3 / 13.3 / 13.3 | 13.4 | 13.4 |
| 4+12 low | 11.4 / 11.4 / 14.5 / 16.1 | 11.4 / 11.4 / 11.8 / 12.3 | 11.8 / 11.8 / 11.8 / 11.8 | 11.4 | 11.4 |
| 4+12 mid | 11.7 / 13.7 / 19.1 / 34.1 | 11.7 / 11.8 / 15.7 / 31.3 | 11.9 / 11.9 / 11.9 / 12.1 | 11.7 | 11.7 |
| 4+12 high | 19.9 / 52.5 / 79.7 / 76.6 | 13.2 / 22.9 / 75.5 / 90.9 | 13.0 / 12.8 / 13.0 / 13.3 | 12.8 | 12.8 |
| 8+4 low | 12.4 / 13.3 / 28.9 / 27.5 | 12.3 / 12.6 / 12.9 / 34.4 | 12.4 / 12.4 / 12.7 / 15.1 | 12.3 | 12.4 |
| 8+4 mid | 32.6 / 74.6 / 202.6 / 220.1 | 14.0 / 51.1 / 107.9 / 108.8 | 14.2 / 14.1 / 25.1 / 56.6 | 14.0 | 14.1 |
| 8+4 high | 109.3 / 228.4 / 420.0 / 947.6 | 86.1 / 186.2 / 314.4 / 615.3 | 22.4 / 39.4 / 97.0 / 201.6 | 18.4 | 18.4 |
| 12+4 low | 13.0 / 14.8 / 55.6 / 110.7 | 13.0 / 13.0 / 16.9 / 65.6 | 12.9 / 13.0 / 13.5 / 24.2 | 13.0 | 12.9 |
| 12+4 mid | 51.6 / 101.5 / 196.5 / 360.8 | 35.9 / 84.7 / 142.1 / 109.4 | 15.2 / 15.6 / 45.0 / 96.1 | 15.2 | 15.4 |
| 12+4 high | 127.2 / 343.6 / 602.0 / 909.0 | 111.8 / 210.1 / 471.4 / 863.8 | 37.0 / 75.4 / 173.9 / 365.5 | 22.8 | 23.1 |


#### p99 latency (ms)

Columns within each OCS variant: reconfig_ms = 10 / 20 / 50 / 100. EPS and shadow are single runs per cell.

| Cell | greedy | wait | wait + circuit | EPS | shadow |
|---|---|---|---|---|---|
| 1+2 low | 11,802 / 11,809 / 11,861 / 11,956 | 11,802 / 11,809 / 11,861 / 11,956 | 12,109 / 12,104 / 12,100 / 12,105 | 11,802 | 11,800 |
| 1+2 mid | 12,311 / 12,312 / 12,448 / 12,944 | 12,317 / 12,338 / 12,324 / 12,363 | 12,246 / 12,253 / 12,249 / 12,274 | 12,311 | 12,292 |
| 1+2 high | 13,483 / 13,456 / 14,649 / 14,020 | 13,534 / 13,433 / 13,539 / 13,702 | 13,460 / 13,457 / 13,414 / 13,458 | 13,501 | 13,436 |
| 1+3 low | 11,769 / 11,765 / 11,808 / 11,905 | 11,764 / 11,770 / 11,823 / 11,915 | 12,109 / 12,104 / 12,100 / 12,105 | 11,765 | 11,764 |
| 1+3 mid | 12,072 / 12,163 / 12,127 / 12,386 | 12,071 / 12,132 / 12,091 / 12,269 | 12,246 / 12,253 / 12,249 / 12,254 | 12,072 | 12,121 |
| 1+3 high | 13,003 / 12,961 / 14,287 / 17,180 | 12,854 / 13,020 / 13,124 / 15,298 | 13,060 / 13,054 / 13,056 / 13,056 | 13,021 | 12,947 |
| 2+1 low | 12,510 / 12,550 / 12,671 / 12,866 | 12,510 / 12,516 / 12,578 / 12,718 | 12,510 / 12,516 / 12,578 / 12,718 | 12,508 | 12,507 |
| 2+1 mid | 14,144 / 14,223 / 15,247 / 18,644 | 14,122 / 14,126 / 14,457 / 16,353 | 14,122 / 14,126 / 14,457 / 16,353 | 14,122 | 14,121 |
| 2+1 high | 17,912 / 19,170 / 23,339 / 31,150 | 17,792 / 18,329 / 21,094 / 26,066 | 17,792 / 18,329 / 21,094 / 26,066 | 17,770 | 17,770 |
| 3+1 low | 13,141 / 13,182 / 13,301 / 14,062 | 13,131 / 13,147 / 13,201 / 13,469 | 13,131 / 13,147 / 13,201 / 13,469 | 13,129 | 13,128 |
| 3+1 mid | 15,251 / 16,007 / 19,294 / 24,755 | 15,189 / 15,367 / 17,318 / 20,815 | 15,189 / 15,367 / 17,318 / 20,815 | 15,184 | 15,183 |
| 3+1 high | 21,824 / 24,104 / 31,369 / 47,440 | 21,202 / 22,726 / 27,367 / 37,166 | 21,202 / 22,726 / 27,367 / 37,166 | 20,944 | 20,943 |
| 4+8 low | 11,885 / 11,892 / 12,180 / 12,160 | 11,885 / 11,892 / 11,953 / 11,971 | 12,125 / 12,120 / 12,128 / 12,122 | 11,885 | 11,885 |
| 4+8 mid | 12,342 / 12,963 / 14,261 / 20,676 | 12,348 / 12,286 / 15,128 / 19,479 | 12,500 / 12,498 / 12,501 / 12,499 | 12,348 | 12,289 |
| 4+8 high | 16,613 / 16,918 / 22,316 / 46,604 | 13,573 / 15,127 / 18,931 / 29,379 | 13,367 / 13,372 / 13,438 / 13,452 | 13,507 | 13,418 |
| 4+12 low | 11,861 / 11,902 / 11,974 / 12,329 | 11,855 / 11,862 / 11,866 / 11,975 | 12,125 / 12,120 / 12,128 / 12,122 | 11,844 | 11,789 |
| 4+12 mid | 12,036 / 12,308 / 12,865 / 14,046 | 12,098 / 12,059 / 12,439 / 13,662 | 12,394 / 12,393 / 12,395 / 12,394 | 12,098 | 12,104 |
| 4+12 high | 14,536 / 18,825 / 20,029 / 18,948 | 12,946 / 15,144 / 20,146 / 20,849 | 12,971 / 12,946 / 12,973 / 13,054 | 12,998 | 13,119 |
| 8+4 low | 12,572 / 12,607 / 14,780 / 15,141 | 12,734 / 12,770 / 12,591 / 16,089 | 12,533 / 12,706 / 12,786 / 12,847 | 12,733 | 12,510 |
| 8+4 mid | 15,878 / 19,669 / 29,893 / 29,732 | 14,056 / 18,404 / 21,601 / 21,397 | 14,223 / 14,110 / 14,773 / 17,137 | 14,244 | 14,055 |
| 8+4 high | 31,812 / 42,617 / 54,150 / 101,770 | 27,450 / 40,931 / 45,153 / 71,266 | 18,810 / 19,009 / 23,338 / 31,070 | 17,872 | 17,942 |
| 12+4 low | 13,158 / 13,338 / 17,196 / 22,392 | 13,104 / 13,133 / 13,526 / 19,074 | 13,108 / 13,294 / 13,106 / 13,975 | 13,104 | 13,059 |
| 12+4 mid | 19,562 / 23,922 / 31,869 / 45,897 | 19,421 / 24,324 / 25,913 / 23,664 | 15,181 / 15,230 / 17,263 / 20,925 | 15,196 | 15,446 |
| 12+4 high | 34,698 / 53,858 / 66,209 / 95,023 | 29,443 / 39,613 / 58,132 / 91,865 | 22,287 / 24,430 / 30,156 / 44,459 | 21,348 | 21,616 |


#### Reconfigurations per run

Columns within each OCS variant: reconfig_ms = 10 / 20 / 50 / 100. EPS and shadow are single runs per cell.

| Cell | greedy | wait | wait + circuit | EPS | shadow |
|---|---|---|---|---|---|
| 1+2 low | 9 / 9 / 9 / 9 | 9 / 9 / 9 / 9 | 1 / 1 / 1 / 1 | 0 | 0 |
| 1+2 mid | 27 / 25 / 23 / 16 | 26 / 25 / 20 / 16 | 2 / 2 / 2 / 2 | 0 | 0 |
| 1+2 high | 63 / 45 / 25 / 13 | 54 / 42 / 29 / 16 | 4 / 4 / 4 / 4 | 0 | 0 |
| 1+3 low | 10 / 10 / 10 / 10 | 10 / 10 / 10 / 9 | 1 / 1 / 1 / 1 | 0 | 0 |
| 1+3 mid | 29 / 28 / 27 / 19 | 29 / 27 / 25 / 22 | 3 / 3 / 3 / 3 | 0 | 0 |
| 1+3 high | 71 / 55 / 46 / 35 | 64 / 59 / 36 / 29 | 5 / 5 / 5 / 5 | 0 | 0 |
| 2+1 low | 20 / 20 / 20 / 20 | 20 / 20 / 20 / 20 | 20 / 20 / 20 / 20 | 0 | 0 |
| 2+1 mid | 60 / 60 / 60 / 60 | 60 / 60 / 60 / 60 | 60 / 60 / 60 / 60 | 0 | 0 |
| 2+1 high | 157 / 155 / 157 / 157 | 153 / 153 / 153 / 153 | 153 / 153 / 153 / 153 | 0 | 0 |
| 3+1 low | 30 / 30 / 30 / 30 | 30 / 30 / 30 / 30 | 30 / 30 / 30 / 30 | 0 | 0 |
| 3+1 mid | 90 / 90 / 90 / 90 | 90 / 90 / 90 / 90 | 90 / 90 / 90 / 90 | 0 | 0 |
| 3+1 high | 240 / 240 / 240 / 240 | 240 / 240 / 240 / 240 | 240 / 240 / 240 / 240 | 0 | 0 |
| 4+8 low | 40 / 40 / 40 / 38 | 40 / 40 / 40 / 39 | 4 / 4 / 4 / 4 | 0 | 0 |
| 4+8 mid | 119 / 119 / 103 / 100 | 119 / 118 / 115 / 100 | 8 / 8 / 8 / 8 | 0 | 0 |
| 4+8 high | 314 / 231 / 310 / 288 | 296 / 302 / 306 / 294 | 22 / 22 / 16 / 16 | 0 | 0 |
| 4+12 low | 40 / 40 / 40 / 40 | 40 / 40 / 40 / 40 | 4 / 4 / 4 / 4 | 0 | 0 |
| 4+12 mid | 118 / 119 / 104 / 117 | 120 / 120 / 119 / 117 | 12 / 12 / 12 / 12 | 0 | 0 |
| 4+12 high | 314 / 318 / 281 / 128 | 309 / 307 / 261 / 199 | 21 / 21 / 21 / 21 | 0 | 0 |
| 8+4 low | 79 / 76 / 78 / 78 | 80 / 80 / 78 / 78 | 79 / 80 / 80 / 80 | 0 | 0 |
| 8+4 mid | 238 / 240 / 240 / 240 | 233 / 238 / 240 / 240 | 236 / 235 / 228 / 228 | 0 | 0 |
| 8+4 high | 640 / 640 / 640 / 640 | 640 / 640 / 640 / 638 | 555 / 524 / 534 / 527 | 0 | 0 |
| 12+4 low | 119 / 119 / 120 / 120 | 120 / 120 / 120 / 120 | 120 / 120 / 120 / 120 | 0 | 0 |
| 12+4 mid | 360 / 359 / 360 / 360 | 360 / 360 / 360 / 359 | 359 / 350 / 349 / 349 | 0 | 0 |
| 12+4 high | 960 / 960 / 960 / 960 | 959 / 959 / 960 / 959 | 887 / 876 / 879 / 870 | 0 | 0 |

## Consistency check

The first-ITL-minus-handoff difference was read from `summary.md` on six
extreme sessions: 12+4 high at 100 ms greedy and at 10 ms wait + circuit,
3+1 high at 100 ms wait, 1+3 high at 100 ms greedy, 4+12 high at 100 ms
wait + circuit, and 2+1 low at 10 ms wait + circuit. Every row sat between
11.1 and 40.0 ms; the 40 ms maximum is on 12+4 high, where four decode
instances absorb twelve prefill instances' output and the first decode
step is correspondingly larger. Every session finished its full request
count and every cell is filled.

## Caveats

- One port per instance everywhere. Finding 6 says what port count would
  remove the prefill-heavy penalty; it has not been run at these ratios.
- The load tolerance for circuit-aware routing was left at its default.
  Finding 5 shows it trades balance for reconfigurations; a sweep over it
  would place the trade-off.
- Load is per prefill instance, so prefill-heavy cells offer their decode
  instances P/D times more requests than the balanced cells of phase 1 and
  the decode side runs closer to saturation (EPS p99 TPOT is 22.4 ms at
  3+1 high against 15.1 ms at 2+2 high in `out/p1.csv`). Compare against the EPS and shadow rows
  of the same cell, not against phase 1.
- The EPS never queued at these loads, so it is a lower bound for the
  fabric rather than a contended baseline.
- The transfer is outside ASTRA-Sim and does not contend with the
  instances' TP collectives; control-plane signalling is folded into the
  reconfiguration latency.
- Medium requests only; the 2026-10-27 summary showed request size does
  not move the OCS cost at these bandwidths.

## Next steps

1. Re-run the prefill-heavy half of phase 5 with `ports` on the decode side
   set to ceil(P/D) (phase 4's `far` setting, or a per-side port count),
   to test finding 6 directly.
2. Sweep `--circuit-load-tolerance` on 1+3 and 4+12 to place the
   balance-versus-reconfiguration trade-off of finding 5.
3. Add a port-occupancy column to the aggregate (transfers x reconfiguration
   latency over run span per decode port) so finding 3's threshold can be
   read off the table rather than computed by hand.
4. Raise the EPS load until it queues, so the comparison on the decode-heavy
   side is against a contended packet fabric rather than an idle one.

## Where things are

- Session archives: `results/p5_*` (336 folders).
- Phase table and plots: `experiments/out/p5.csv`, `p5.md`,
  `p5_reconfig_*.png`, `p5_high_circuit_vs_eps.png`,
  `p5_high_circuit_vs_greedy.png`,
  `circuit_timeline_p5_ocs_{1p3d,4p12d}_medium_mid_r100_wait_circuit[_zoom].png`.
- Previous summary: `experiments/10_27_26_summary.md` (symmetric topologies).
- Reproduction commands: this file's first section and `CSE585_README.md`.
- Code state: commit `304175d` for the runs; `experiments/sweep.py`,
  `aggregate.py`, `plot_high_load.py` and `README.md` modified afterwards to
  add the phase, uncommitted at the time of writing.
