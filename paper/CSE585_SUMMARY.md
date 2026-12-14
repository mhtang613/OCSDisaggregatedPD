# CSE 585 project summary: an optical circuit switch for prefill/decode disaggregation

Everything below was done in this fork of LLMServingSim between 2026-10-21 and
2026-10-28. It covers three things: what was added to the simulator, how the
experiments were set up, and what they showed. Numbers come from the session
archives under `results/`, aggregated by `experiments/aggregate.py` into
`experiments/out/p0.csv`, `p1.csv` and `p5.csv`; the two dated write-ups,
`experiments/10_27_26_summary.md` and `experiments/10_28_26_summary.md`, hold
the full tables and the reproduction commands.

## 1. The question

Prefill and decode run on separate GPU instances, and the only traffic
between them is each request's KV cache. Can a MEMS optical circuit switch
(OCS), whose circuits are contention-free but take tens of milliseconds to
re-point, carry that traffic without hurting latency, if the serving
scheduler knows about the switch? The baseline is an electrical packet switch
(EPS) at the same bandwidth.

## 2. What was added to LLMServingSim

All changes are Python in `serving/`; the ASTRA-Sim and Chakra submodules are
untouched. Two commits hold the implementation: `d4e0aeb` (transfer models,
router, config, docs) and `304175d` (port policy, circuit-aware routing,
sweeps). The upstream default path is byte-identical, which the 85 recorded
regression clocks in `serving/validate-baselines.txt` confirm.

### 2.1 Transfer models (`serving/core/ocs_model.py`)

Upstream hands a request from prefill to decode the instant prefill ends and
charges the KV bytes as per-layer SENDs to a shadow rank inside ASTRA-Sim.
That path models a fabric with unlimited capacity and no setup cost, and it
cannot say which decode instance received the bytes. It is kept as the
`shadow` reference. Two analytical models were added, selected by the new
`--pd-transfer-model shadow|ocs|shared` flag; each answers one question,
"request *r* finished prefill on instance *p* at time *t* and is bound for
decode instance *d*: when is its KV resident on *d*?", and the decode
admission is delayed to that time.

| Model | What it is | Parameters (cluster config `pd_transfer` block) |
|---|---|---|
| `shadow` | upstream behaviour, instant handoff | none |
| `ocs` | every instance owns `ports` ports on an any-to-any circuit switch; a transfer needs a circuit between a port of *p* and a port of *d*; an existing circuit is reused, otherwise a port on each side is re-pointed, which costs `reconfig_latency_ns` and starts only when both ports are idle; a circuit carries one transfer at a time at `circuit_bw` plus `circuit_latency_ns` | `reconfig_latency_ns` (required), `circuit_bw`, `circuit_latency_ns`, `ports`, `setup` (`proactive`/`reactive`), `policy` (`greedy`/`wait`) |
| `shared` | the EPS: `links` FIFO links; a transfer takes the earliest-free link and queues behind whatever is on it | `link_bw`, `link_latency_ns`, `links` |

The controller exposes three calls:

- `routing_cost(p, d, now)`: what a reservation between the pair would wait
  for. The remaining busy time of a circuit that is up or coming up (zero once
  idle); otherwise the time until the ports the policy would take are free,
  plus one reconfiguration latency times one plus the number of reservations
  outstanding on the circuit that would be displaced.
- `reserve(p, d, now)`: called at prefill admission under proactive setup.
  Counts one more outstanding reservation on the pair and tries to put the
  circuit up now so the reconfiguration overlaps the prefill.
- `transfer(id, p, d, bytes, now)`: called at prefill end. Re-establishes the
  circuit if the reservation was deferred or torn down, then returns the
  arrival time. Each transfer is recorded with prefill-done, circuit-ready,
  start and end times and whether it reconfigured.

Two **port policies** decide what a reservation may do to a circuit other
requests still need:

- `greedy` (the original controller): take an unconnected port if one exists,
  otherwise the port whose circuit frees soonest, even if reservations are
  waiting on that circuit. The displaced requests rebuild it at transfer time
  and may displace the newcomer in turn.
- `wait` (non-preemptive): take an unconnected port, or one whose circuit has
  no outstanding reservation; if neither exists, defer the reservation to
  transfer time. Only a transfer may displace a circuit, and it displaces the
  one with the fewest reservations waiting on it.

### 2.2 Router (`serving/core/router.py`)

- The decode instance is chosen **at prefill admission**, not at prefill end,
  stored as `Request.decode_instance_id`, and the model's `reserve` is told
  the pair immediately.
- `transfer_prefill_request` asks the model for the arrival time and pushes
  the request onto a heap keyed by it; `release_handoffs(current)` admits
  requests whose KV has arrived. The heap participates in the idle-clock
  advance and in the termination condition (`has_pending_handoffs`), so a run
  neither spins nor exits with KV in flight.
- `--request-routing-policy CIRCUIT` (new): the prefill pick is still by load;
  the decode pick considers every decode instance whose load score is within
  `--circuit-load-tolerance` (default 0.1, a fraction of `max_num_seqs`) of
  the least-loaded one and takes the one with the lowest `routing_cost`,
  breaking ties by load and then by the round-robin cursor. The load score is
  the simulator's existing rule, `4 x waiting + running` over
  `max_num_seqs`. Without a model that has per-pair state, CIRCUIT is LOAD.
- The run summary reports how many decode picks CIRCUIT made and how many
  differed from LOAD's choice.

### 2.3 Scheduler, main loop, config (`scheduler.py`, `request.py`, `__main__.py`, `config_builder.py`)

- `Scheduler.emit_pd_kv_send` is cleared when a transfer model is active, so
  the converter drops the shadow-rank sends and the bytes are charged once,
  as the whole-instance K+V context (`pd_kv_bytes x tp_size`, prompt tokens
  only).
- `Request.kv_transfer_delay` carries the handoff delay; TTFT is untouched by
  construction, since the prefill instance emits the first token as vLLM's
  disaggregated connectors do. The delay lands in the first inter-token
  interval, hence in TPOT and latency.
- The `pd_transfer` block is validated at config load (unknown keys fail
  before ASTRA-Sim boots). The main loop prints a **P/D KV Transfer** summary
  block and, with `--output`, writes `<output>_pd_transfer.csv` with one row
  per transfer; the per-request CSV columns are unchanged.
- Five regression scenarios pin the feature: `pd_multi_shadow`,
  `pd_multi_ocs`, `pd_multi_shared`, `pd_multi_ocs_wait`,
  `pd_multi_ocs_circuit`. Two example configs:
  `configs/cluster/single_node_multi_pd_ocs_instance.json` (greedy) and
  `single_node_multi_pd_ocs_wait_instance.json`.
- Docs: `docs/docs/simulator/specialized/pd-disaggregation.md`, the
  cluster-config and CLI references, CHANGELOG, AGENTS.md.

### 2.4 Experiment tooling (outside the simulator)

| Piece | Where | Does |
|---|---|---|
| Experiment runner | `.claude/skills/pd-ocs-experiment/scripts/run_experiment.py` | runs one session and archives `run.sh`, config, log, CSVs, generated `summary.md` (with the consistency check), `meta.json` (commit, dirty flag), topology/timeline figures under `results/<session>/` |
| Sweep infrastructure | `experiments/gen_cluster.py`, `gen_workload.py`, `sweep.py` | generate P+D configs and Poisson workloads; expand a phase into sessions; parallel, resumable |
| Aggregation and plots | `experiments/aggregate.py`, `plot_high_load.py`, `plot_circuit_timeline.py` | one row per session to `out/<phase>.csv`; reconfiguration-axis plots; high-load comparison plots; per-session decode-load-versus-circuit timeline |
| Summary skill | `.claude/skills/pd-sweep-summary/` | drafts the dated summary tables from the phase CSV |

## 3. Experimental setup

**Simulator.** LLMServingSim: a vLLM-style continuous-batching scheduler per
instance replayed against per-kernel latency tables profiled on real
hardware, with ASTRA-Sim as the network backend. Defaults used throughout:
2048 batched tokens and 128 sequences per step, chunked prefill, 16-token KV
blocks, 90% of device memory for weights plus KV. The simulator is
deterministic: a rerun reproduces every clock exactly.

**Model and hardware.** Llama-3.1-8B in bf16 on one RTX PRO 6000 (96 GB) at
TP=1 per instance, using the bundled profile (vLLM 0.28). At TP=1 no instance
runs a collective, so the KV transfer is the only inter-instance traffic. The
KV cache is 128 KiB per token (32 layers x 8 KV heads x 128 dims x 2 bytes x
K and V), so a transfer is 2.5 to 27.5 MiB for the prompts used. The
single-instance latency of this model/hardware pair is validated against vLLM
upstream; the P/D transfer path has no ground-truth comparison.

**Cluster.** *P* prefill and *D* decode instances, written P+D, roles fixed.
One fabric port per instance in every run.

**Fabric parameters (identical in every sweep run).**

| Parameter | OCS | EPS |
|---|---|---|
| Bandwidth | 50 GiB/s per circuit | 50 GiB/s per link |
| Per-transfer latency | 2 us | 20 us |
| Ports / links | 1 per instance | 1 link |
| Reconfiguration latency | 10 to 100 ms (swept) | none |
| Circuit setup | proactive | n/a |

At 50 GiB/s the largest transfer serializes in 0.55 ms and the mean in about
0.3 ms, two orders of magnitude under the reconfiguration latencies, so the
sweep is designed to expose reconfiguration and port contention, not bytes.
(The six hand runs used the shipped example config, whose EPS link is
16 GiB/s.)

**Controller variants.** Three OCS variants, each run over the whole grid,
plus EPS and shadow references once per (cluster, load):

| Variant | Port policy | Decode routing | Session suffix |
|---|---|---|---|
| greedy | greedy | LOAD | none |
| wait | wait | LOAD | `_wait` |
| wait + circuit | wait | CIRCUIT, tolerance 0.1 | `_wait_circuit` |

**Workloads.** (prompt, output) pairs drawn with replacement from the
simulator's example trace with both lengths x10 ("medium": prompts 20 to
220 tokens, outputs 90 to 1040), unique token ids per request so prefix
caching cannot hit. Offered load is in requests per second **per prefill
instance** (low 5, mid 15, high 40); each workload holds rate x P x 2 s
requests (floor 10) with exponential inter-arrivals, so the same seed gives
every variant on a cluster the identical request sequence. Because load is
per prefill instance, a prefill-heavy cluster offers each decode instance
P/D times that rate.

**Metrics.** Per request: TTFT, first inter-token interval, TPOT (mean
interval after the first token), end-to-end latency; mean and p99 over the
run. Per transfer: fabric wait, transfer time, handoff delay (prefill end to
decode admission). Per run: reconfigurations, circuit reuses, deferred
reservations.

**Consistency checks, applied to every run.** (1) completed requests equal
the workload size; (2) first ITL minus handoff delay is a normal first decode
step, 11 to 31 ms on symmetric clusters and up to 40 ms at 12+4; anything
else means the delay was charged in the wrong place or twice. (3) TTFT is
identical across all variants of a cell (it is: 13.3 to 15.4 ms, same to a
tenth in every column).

## 4. Experiments run

| Set | Sessions | Grid | Archive |
|---|---|---|---|
| Hand runs (2026-10-21/22) | 6 | 2+2, 10 requests, base trace and x10 trace; shadow, EPS (16 GiB/s), OCS greedy at 20 ms | `results/2026-10-2*_pd_*` |
| Phase 0, sanity | 14 | 2+2 and 1+1 at mid load, 10 and 100 ms, three OCS variants, EPS and shadow at 2+2 | `results/p0_*` |
| Phase 1, symmetric | 192 | 2+2 and 8+8 x {low, mid, high} x 10..100 ms in 10 ms steps x three variants, plus EPS and shadow | `results/p1_*` |
| Phase 6, symmetric scale | 20 | 4+4 and 16+16 x {mid, high} x {10, 20, 50, 100} ms, wait + circuit only, plus EPS | `results/p6_*` |
| Phase 5, imbalanced ratios | 336 | 2+1, 3+1, 1+2, 1+3, 8+4, 12+4, 4+8, 4+12 x {low, mid, high} x {10, 20, 50, 100} ms x three variants, plus EPS and shadow | `results/p5_*` |

Request counts: 20 / 60 / 160 at P=2, 120 / 320 at P=4 (mid / high),
80 / 240 / 640 at P=8, 480 / 1,280 at P=16 (mid / high), 240 at 3+1 high,
960 at 12+4 high. Phases 2 (topology scale), 3 (request size) and 4
(ports per instance) are defined in `experiments/sweep.py` but have not been
run. Reproduction commands are at the top of each dated summary; a sweep is
`python experiments/sweep.py <phase> [--policy greedy] [--routing CIRCUIT] --jobs 2`.

## 5. Results

### 5.1 Hand runs: bytes do not set the OCS cost

Scaling the KV shipped tenfold (15 MiB to 150 MiB over 10 requests) moved
the EPS handoff from 0.11 to 0.94 ms and the OCS's not at all (11.0 to
10.1 ms mean, 6 reconfigurations and 6 reuses both times). The OCS cost is
reconfiguration and port contention, so request size was fixed at medium for
the sweeps.

### 5.2 Phase 0: the three variants in miniature

2+2 at mid load (60 requests), mean handoff delay in ms:

| Variant | 10 ms | 100 ms | Reconfigurations |
|---|---|---|---|
| greedy | 8.7 | 1,969 | 33 / 38 |
| wait | 2.8 | 132 | 26 / 24 |
| wait + circuit | 0.3 | 4.9 | 2 / 2 |
| EPS | 0.3 | | 0 |

1+1 reconfigures exactly once at either latency, under every variant, and
its handoff is 0.3 ms (10 ms) and 3.2 ms (100 ms): the single warm-up
reconfiguration overlapping the first prefill, amortized over 30 requests.

### 5.3 Phase 1: symmetric clusters

Mean handoff delay in ms at 10 / 20 / 50 / 100 ms reconfiguration. EPS is
0.3 to 0.4 in every cell, shadow 0.

| Cell | greedy | wait | wait + circuit |
|---|---|---|---|
| 2+2 low | 3.8 / 10.7 / 45 / 148 | 1.3 / 3.6 / 14 / 99 | 0.3 / 0.9 / 3.9 / 9.7 |
| 2+2 mid | 8.7 / 27 / 473 / 1,969 | 2.8 / 8.7 / 151 / 132 | 0.3 / 0.5 / 1.7 / 4.9 |
| 2+2 high | 85 / 1,071 / 3,828 / 8,461 | 8.5 / 364 / 2,110 / 3,025 | 0.3 / 0.4 / 1.0 / 2.6 |
| 8+8 low | 4.0 / 26 / 431 / 842 | 1.2 / 7.7 / 66 / 237 | 0.3 / 0.9 / 3.9 / 8.9 |
| 8+8 mid | 254 / 1,305 / 6,457 / 10,043 | 3.3 / 82 / 1,838 / 7,036 | 0.3 / 0.5 / 1.5 / 3.2 |
| 8+8 high | 2,997 / 8,739 / 9,948 / 22,667 | 2,133 / 3,704 / 11,007 / 21,327 | 0.3 / 0.4 / 0.8 / 2.0 |

p99 TPOT in ms at 10 / 20 / 50 / 100 ms reconfiguration (EPS and shadow
11.7 to 15.1):

| Cell | greedy | wait | wait + circuit | EPS |
|---|---|---|---|---|
| 2+2 mid | 12.9 / 13.0 / 22.3 / 46.1 | 12.8 / 12.9 / 16.6 / 17.9 | 12.8 / 12.8 / 12.8 / 12.8 | 12.8 |
| 2+2 high | 15.3 / 34 / 91 / 183 | 15.0 / 21 / 58 / 88 | 14.9 / 14.9 / 14.9 / 14.9 | 15.1 |
| 4+4 mid | not run | not run | 12.8 / 12.8 / 12.8 / 12.8 | 13.0 |
| 4+4 high | not run | not run | 14.9 / 14.9 / 14.9 / 14.9 | 14.9 |
| 8+8 mid | 22 / 57 / 161 / 230 | 12.9 / 17.5 / 55 / 169 | 12.9 / 12.9 / 12.9 / 12.9 | 13.0 |
| 8+8 high | 105 / 190 / 228 / 586 | 70 / 118 / 280 / 526 | 15.1 / 15.0 / 15.1 / 15.1 | 15.1 |
| 16+16 mid | not run | not run | 13.0 / 13.0 / 13.0 / 13.0 | 13.0 |
| 16+16 high | not run | not run | 15.1 / 15.1 / 15.1 / 15.1 | 15.0 |

Mean handoff delay in ms at 10 / 20 / 50 / 100 ms reconfiguration, same
cells:

| Cell | greedy | wait | wait + circuit | EPS |
|---|---|---|---|---|
| 2+2 mid | 8.7 / 27 / 473 / 1,969 | 2.8 / 8.7 / 151 / 132 | 0.3 / 0.5 / 1.7 / 4.9 | 0.3 |
| 2+2 high | 85 / 1,071 / 3,828 / 8,461 | 8.5 / 364 / 2,110 / 3,025 | 0.3 / 0.4 / 1.0 / 2.6 | 0.3 |
| 4+4 mid | not run | not run | 0.3 / 0.5 / 1.5 / 3.2 | 0.3 |
| 4+4 high | not run | not run | 0.3 / 0.4 / 0.8 / 2.2 | 0.3 |
| 8+8 mid | 254 / 1,305 / 6,457 / 10,043 | 3.3 / 82 / 1,838 / 7,036 | 0.3 / 0.5 / 1.5 / 3.2 | 0.3 |
| 8+8 high | 2,997 / 8,739 / 9,948 / 22,667 | 2,133 / 3,704 / 11,007 / 21,327 | 0.3 / 0.4 / 0.8 / 2.0 | 0.3 |
| 16+16 mid | not run | not run | 0.3 / 0.5 / 1.5 / 3.4 | 0.3 |
| 16+16 high | not run | not run | 0.3 / 0.4 / 0.8 / 2.6 | 0.4 |

The 4+4 and 16+16 rows come from phase 6 (`results/p6_*`), which ran only
wait + circuit and EPS. Reconfigurations under wait + circuit are one per
prefill instance (4 and 16) at every latency and load in phase 6 as well.

Time to last token (TTLT) is the simulator's per-request `latency`: last
token minus arrival, so it includes the KV transfer. Most of it is decode
time (90 to 1,040 output tokens at 13 to 15 ms each), so fabric delay shows
up in TTLT only once the handoff reaches seconds.

p99 TTLT in ms at 10 / 20 / 50 / 100 ms reconfiguration:

| Cell | greedy | wait | wait + circuit | EPS |
|---|---|---|---|---|
| 2+2 mid | 12,955 / 13,131 / 13,521 / 15,525 | 13,014 / 13,117 / 13,111 / 13,093 | 13,019 / 13,017 / 13,014 / 13,018 | 13,009 |
| 2+2 high | 14,866 / 16,492 / 21,716 / 29,320 | 14,842 / 15,410 / 18,847 / 20,412 | 14,958 / 14,963 / 14,960 / 14,957 | 15,067 |
| 4+4 mid | not run | not run | 13,138 / 13,133 / 13,132 / 13,135 | 13,104 |
| 4+4 high | not run | not run | 14,844 / 14,838 / 14,846 / 14,840 | 14,849 |
| 8+8 mid | 14,369 / 17,907 / 26,633 / 31,352 | 13,080 / 13,388 / 16,687 / 27,022 | 13,013 / 13,011 / 13,011 / 13,017 | 13,080 |
| 8+8 high | 33,563 / 36,339 / 34,176 / 66,324 | 24,442 / 28,603 / 41,134 / 62,381 | 14,937 / 14,776 / 14,929 / 14,936 | 14,998 |
| 16+16 mid | not run | not run | 13,086 / 13,086 / 13,087 / 13,091 | 13,172 |
| 16+16 high | not run | not run | 15,133 / 15,126 / 15,142 / 15,113 | 15,072 |

Mean TTLT in ms at 10 / 20 / 50 / 100 ms reconfiguration:

| Cell | greedy | wait | wait + circuit | EPS |
|---|---|---|---|---|
| 2+2 mid | 7,659 / 7,680 / 8,104 / 9,560 | 7,660 / 7,683 / 7,798 / 7,783 | 7,654 / 7,654 / 7,656 / 7,658 | 7,657 |
| 2+2 high | 8,764 / 9,758 / 12,721 / 17,000 | 8,709 / 9,042 / 10,921 / 11,540 | 8,696 / 8,697 / 8,697 / 8,699 | 8,715 |
| 4+4 mid | not run | not run | 7,713 / 7,713 / 7,714 / 7,715 | 7,717 |
| 4+4 high | not run | not run | 8,469 / 8,470 / 8,470 / 8,472 | 8,464 |
| 8+8 mid | 7,703 / 9,174 / 14,460 / 17,390 | 7,358 / 7,448 / 9,345 / 14,720 | 7,355 / 7,355 / 7,356 / 7,358 | 7,355 |
| 8+8 high | 16,205 / 20,604 / 18,743 / 30,572 | 12,451 / 13,789 / 19,770 / 29,498 | 8,491 / 8,488 / 8,492 / 8,492 | 8,499 |
| 16+16 mid | not run | not run | 7,364 / 7,365 / 7,366 / 7,368 | 7,364 |
| 16+16 high | not run | not run | 8,453 / 8,452 / 8,453 / 8,450 | 8,441 |

Wait + circuit is within 1% of EPS at p99 and 0.2% at the mean in every
cell, independent of reconfiguration latency. Greedy and wait reach 4.4x
and 4.2x EPS at p99 at 8+8 high, 100 ms.

Reconfigurations per run (transfers in parentheses):

| Cell | greedy | wait | wait + circuit |
|---|---|---|---|
| 2+2 high (160) | 147 to 152 | 112 to 143 | **2** |
| 8+8 mid (240) | 232 to 240 | 198 to 240 | **8** |
| 8+8 high (640) | 626 to 640 | 598 to 640 | **8** |

What it shows:

1. **The EPS never queues** at these loads: 0.3 to 0.4 ms handoff everywhere,
   within 1 ms of the shadow floor. The OCS can only match it here, not beat
   it.
2. **The original controller loses everywhere, badly.** With load routing
   each prefill instance's requests scatter over every decode instance, so
   nearly every transfer re-points a port (638 of 640 at 8+8 high); greedy
   displacement cascades; handoff reaches seconds at mid load and tens of
   seconds at high, and p99 TPOT rises up to 40x. The fraction of transfers
   that waited zero is 0.00 to 0.02 in every mid and high cell.
3. **Non-preemptive ports remove the cascade, not the scatter.** `wait` is a
   3x to 15x improvement at low and mid load (8+8 mid at 20 ms: 1,305 to
   82 ms) but reconfigurations still track the transfer count, and at high
   load it is still seconds.
4. **Circuit-aware routing makes the OCS match the EPS at every point in
   the grid, and reconfiguration latency stops mattering.** Reconfigurations
   collapse to one per prefill instance (2 at 2+2, 8 at 8+8, at every load
   and latency): the router settles on a perfect prefill-to-decode matching
   after the first request and holds it. p99 TPOT equals the EPS value to a
   tenth of a millisecond from 10 to 100 ms; the residual handoff (up to
   2.6 ms at 100 ms) is the one warm-up reconfiguration per pair amortized
   over the run. Decode load stays balanced within 3 requests, as under EPS.

### 5.4 Phase 5: imbalanced prefill-to-decode ratios

Mean handoff delay in ms at 10 / 100 ms, high load; EPS 0.3 to 0.4:

| Cell | greedy | wait | wait + circuit |
|---|---|---|---|
| 1+3 high (80 req) | 12.6 / 2,660 | 5.3 / 1,250 | 0.5 / 17.5 |
| 4+12 high (320) | 292 / 2,450 | 24 / 2,709 | 0.5 / 19.4 |
| 3+1 high (240) | 932 / 18,309 | 376 / 12,220 | 376 / 12,220 |
| 12+4 high (960) | 4,879 / 36,946 | 4,725 / 38,953 | 815 / 16,589 |

Reconfigurations at the same cells, 10 / 100 ms:

| Cell | greedy | wait | wait + circuit |
|---|---|---|---|
| 1+3 high | 71 / 35 | 64 / 29 | 5 / 5 |
| 4+12 high | 314 / 128 | 309 / 199 | 21 / 21 |
| 3+1 high | 240 / 240 | 240 / 240 | 240 / 240 |
| 12+4 high | 960 / 960 | 959 / 959 | 887 / 870 |

p99 TPOT at 100 ms, wait + circuit against EPS: 13.0 vs 12.8 (1+3 high),
13.3 vs 12.8 (4+12 high), 282.7 vs 22.4 (3+1 high), 365.5 vs 22.8 (12+4
high).

What it shows:

1. **Decode-heavy is fine, prefill-heavy fails.** With more decode than
   prefill instances (1+2, 1+3, 4+8, 4+12) wait + circuit matches the EPS at
   every load and latency (p99 TPOT within 0.5 ms on all twelve cells). It
   does reconfigure, 1 to 22 times per run, whenever the connected decode
   fills past the load tolerance, but those switches are rare and overlap
   prefill. With more prefill than decode (2+1, 3+1, 8+4, 12+4) the OCS loses
   at every point and handoff grows linearly with reconfiguration latency.
2. **On the prefill-heavy side every transfer reconfigures under every
   policy.** At 2+1 and 3+1 the count equals the transfer count for all
   three variants, and the wait and wait + circuit rows are identical: a
   single decode port can hold a circuit to one prefill instance at a time,
   consecutive transfers come from different ones, and with one decode
   instance routing has nothing to choose.
3. **The decode port is a serial resource, oversubscribed once arrival rate
   times reconfiguration latency exceeds one.** 2+1 low (10 req/s per decode)
   is 1.3 ms at 10 ms (occupancy 0.1) and 137 ms at 100 ms (occupancy 1.0);
   3+1 high (120 req/s) is 376 ms and 12.2 s (occupancy 1.2 and 12).
4. **At 8+4 and 12+4 circuit-aware routing still helps by 5x to 20x at
   10 ms** (8+4 high: 2,892 to 153 ms; 12+4 high: 4,725 to 815 ms) by
   keeping a prefill on its current decode while that decode stays within
   tolerance, but eight prefill instances still share four decode ports.
5. **On the decode-heavy side circuit-aware routing concentrates load, at a
   small cost at low load.** At 1+2 low all 10 requests land on one decode
   instance (5 / 5 under EPS) and p99 latency is 2.6% above EPS; at high load
   the tolerance binds and balance is within 6 requests of EPS. The
   per-session circuit timelines show each reconfiguration firing exactly
   when the connected decode's load crosses the cutoff.
6. **Port rule, confirmed both ways.** A standing matching needs each decode
   instance to hold ceil(P/D) circuits and each prefill ceil(D/P). The
   decode-heavy side never needs the extra prefill ports (one prefill sends
   to one decode at a time); the prefill-heavy side needs 2 (2+1, 8+4) or 3
   (3+1, 12+4) decode ports and has one.

### 5.5 Caveats

- The EPS never queued in any run, so every result shows the OCS matching a
  congestion-free packet fabric, not beating one. A regime where the OCS can
  win needs the packet link loaded (larger requests or a lower EPS
  bandwidth), which has not been run.
- One port per instance everywhere; the load tolerance was left at 0.1.
- The transfer is charged outside ASTRA-Sim: no contention with instance
  traffic (none exists at TP=1), control-plane signalling folded into the
  reconfiguration latency, the router sees switch state instantly.
- The LOAD score ignores requests queued in the handoff heap, so under
  greedy and wait the router over-fills decode instances with big transfer
  backlogs (281 vs 10 requests at 8+8 high, 100 ms). A one-line fix in
  `Router._load_score`; it would improve those rows without changing the
  ordering. CIRCUIT and EPS are unaffected.
- Medium requests only; one model and hardware; the P/D path is unvalidated
  against a real deployment.

### 5.6 Next steps identified

1. Re-run the prefill-heavy half of phase 5 with ceil(P/D) ports on the
   decode side (phase 4's `far` setting) to test finding 6 directly.
2. Sweep `--circuit-load-tolerance` on 1+3 and 4+12.
3. Fix the load score and re-run the `wait` rows at 8+8 high.
4. Raise EPS load (phase 3 request sizes, or lower `link_bw`) until the
   packet fabric queues.
5. Phase 2 (scale: 1+1 and the asymmetric 2+4, 4+2, 4+8, 8+4 shapes) under
   wait + circuit. Phase 6 already covers 4+4 and 16+16 at mid and high.

## 6. Where things are

- Session archives: `results/<session>/` (`run.sh`, config, log, CSVs,
  `summary.md`, `meta.json`); index in `results/README.md`.
- Phase tables and plots: `experiments/out/{p0,p1,p5}.{csv,md}`,
  `experiments/out/p{1,5}_reconfig_*.png`, `p{1,5}_high_circuit_vs_{eps,greedy}.png`,
  `circuit_timeline_p5_*.png`.
- Write-ups: `experiments/10_27_26_summary.md` (phases 0 and 1),
  `experiments/10_28_26_summary.md` (phase 5), `experiments/out/p1_REPORT.md`
  and `p1_REPORT_optimized.md` (earlier phase 1 notes).
- Paper draft: `paper/draft.md`. Reproduction commands: `CSE585_README.md`
  and the top of each dated summary.
