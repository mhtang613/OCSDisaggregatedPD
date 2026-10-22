# Session: 2 prefill + 2 decode instances over an optical circuit switch

Date: 2026-10-21
Repository commit: `d4e0aeb` ("proof of concept test"), which contains the
`--pd-transfer-model` implementation and this example config.
Container: `servingsim_docker` (image `astrasim/tutorial-micro2024`), repo
mounted at `/app/LLMServingSim`. No rebuild of ASTRA-Sim or Chakra was needed;
every change is Python under `serving/` and `configs/`.

## Folder contents

| Path | What it is |
|---|---|
| `run.sh` | The exact command that produced the outputs below |
| `cluster_config.json` | Copy of `configs/cluster/single_node_multi_pd_ocs_instance.json` as run |
| `logs/terminal_output.log` | Full terminal output of `run.sh` |
| `logs/validate_clocks_only.log` | `./serving/validate.sh --clocks-only` run against this code before the baselines for the three new scenarios were recorded |
| `outputs/example_pd_ocs_run.csv` | Per-request results (one row per request, written by the decode instance that finished it) |
| `outputs/example_pd_ocs_run_pd_transfer.csv` | One row per prefill-to-decode KV transfer |
| `summary.md` | Machine-generated tables (terminal metrics, per-request, transfers, consistency check) |
| `figures/topology.{png,svg}` | How the four instances attach to the OCS and which circuits it held |
| `figures/timeline.{png,svg}` | Per-instance and per-port timeline: arrivals, prefill, circuit waits, reconfigurations, transfers, decode |
| `figures/timeline_zoom.{png,svg}` | The window around the longest fabric wait, where requests 5 and 6 collide on port 3 |
| `make_figures.sh` | Regenerates the figures with the `pd-ocs-experiment` skill script, which replays `serving/core/ocs_model.py` on the recorded events (run inside the container) |

## Setup

Cluster: one node, four Llama-3.1-8B instances on RTXPRO6000 profiles, each
TP=1. Instances 0 and 1 are `pd_type: prefill`, instances 2 and 3 are
`pd_type: decode`. Request routing policy is the default `LOAD`.

Transfer model: `--pd-transfer-model ocs` with the config's `pd_transfer` block:

| Parameter | Value | Meaning |
|---|---|---|
| `reconfig_latency_ns` | 20,000,000 (20 ms) | MEMS switching time to re-point a port |
| `circuit_bw` | 50 GiB/s | Bandwidth of one circuit |
| `circuit_latency_ns` | 2,000 | Propagation latency per transfer |
| `ports` | 1 | Fabric ports per instance |
| `setup` | `proactive` | Circuit requested when prefill is admitted |

Workload: `workloads/example_trace.jsonl`, first 10 requests. Block size 16.

## What the model does

1. When a request is routed to a prefill instance, the router also picks its
   decode instance (same `LOAD` policy) and asks the OCS model to reserve a
   circuit between the pair. If a circuit already connects them it is reused;
   otherwise a port on each side is reconfigured, which takes 20 ms and can
   only begin once both ports are idle.
2. The shadow-rank KV sends that the default model emits inside ASTRA-Sim are
   disabled, so the transfer is charged once, by the OCS model.
3. When prefill finishes, the model computes when the request's full K+V
   context lands on the decode instance: start at
   `max(prefill_done, circuit_ready)`, then `bytes / circuit_bw + latency`.
   The request is queued until that time and only then admitted to the decode
   scheduler.
4. TTFT is unchanged (the prefill instance produces the first token). The
   transfer delay appears in the first inter-token interval on the decode side,
   and therefore in TPOT and end-to-end latency.

## Figures

![Topology](figures/topology.png)

Each instance has one port on the switch. The lines are every circuit the
switch held during the run, labelled with the number of transfers it carried.

![Timeline](figures/timeline.png)

One lane per prefill instance, per switch port and per decode instance.
Triangles are arrivals; blue is a request's time on the prefill instance from
arrival to prefill end; yellow is finished KV waiting for its circuit; the red
tick is the transfer itself (tens of microseconds, so it is drawn as a marker);
orange is a port reconfiguring for 20 ms and light blue is the port holding a
circuit to the peer named on it; green sub-rows are each request's decode on
the receiving instance.

![Port collision zoom](figures/timeline_zoom.png)

## Sequence of events in this run

All times are simulated nanoseconds from the transfer CSV.

| Req | Pair | Prefill done | Circuit ready | Wait | What happened |
|---|---|---|---|---|---|
| 0 | 0 to 2 | 58.1 ms | 66.9 ms | 8.8 ms | First circuit; reserved at arrival (46.9 ms), 20 ms reconfiguration only partly overlapped the short prefill |
| 1 | 1 to 3 | 359.7 ms | 368.0 ms | 8.3 ms | Same pattern on the other pair |
| 2 | 0 to 2 | 490.8 ms | 479.6 ms | 0 | Circuit 0 to 2 reused; ready before prefill ended |
| 3 | 1 to 3 | 581.9 ms | 570.9 ms | 0 | Circuit 1 to 3 reused |
| 4 | 0 to 2 | 599.1 ms | 587.9 ms | 0 | Circuit 0 to 2 reused |
| 5 | 1 to 3 | 616.0 ms | 650.8 ms | 34.8 ms | Collision: request 6 (0 to 3) reserved instance 3's only port at 610.8 ms and displaced the 1 to 3 circuit, so this transfer had to re-establish it behind that reconfiguration |
| 6 | 0 to 3 | 622.0 ms | 670.9 ms | 48.8 ms | Its reservation was in turn displaced by request 5's re-establishment, so it waited for 5's transfer and then a fresh reconfiguration |
| 7 | 1 to 2 | 823.1 ms | 831.9 ms | 8.9 ms | New pair, one reconfiguration |
| 8 | 0 to 3 | 915.6 ms | 903.9 ms | 0 | Circuit 0 to 3 reused |
| 9 | 1 to 2 | 1038.0 ms | 1027.0 ms | 0 | Circuit 1 to 2 reused |

Totals: 10 transfers, 15.0 MiB shipped, 6 reconfigurations, 6 reuses, mean
handoff delay 11.0 ms, max 48.9 ms, mean transfer time 31 us. Total simulated
clock 1,655,233,792 ns.

## Consistency check

The handoff delay should show up once, as an inflated first inter-token
interval on the decode side. From the two CSVs:

| Req | Handoff delay | First ITL | Difference (normal first decode step) |
|---|---|---|---|
| 4 | 0.03 ms | 12.55 ms | 12.5 ms |
| 0 | 8.84 ms | 20.09 ms | 11.3 ms |
| 5 | 34.85 ms | 52.11 ms | 17.3 ms |
| 6 | 48.88 ms | 68.18 ms | 19.3 ms |

TTFT is about 11 ms for every request, unaffected by the fabric.

## Observations

- With one port per instance the controller is greedy: a later reservation can
  tear down a circuit that still has a pending transfer (requests 5 and 6
  above), and both then pay a reconfiguration. A control plane that refuses to
  displace a circuit with pending work, or `"ports": 2`, removes that
  collision.
- Transfer time (tens of microseconds at 50 GiB/s) is negligible against the
  20 ms reconfiguration; on this workload the OCS cost is entirely setup and
  port contention.
- The transfer is charged outside ASTRA-Sim, so it does not contend with the
  instances' own TP collectives, and control-plane signalling is not modelled
  separately (fold it into `reconfig_latency_ns` if needed).

## Regression check

`./serving/validate.sh --clocks-only` passed all 70 pre-existing scenarios
with unchanged clocks; the three new scenarios (`pd_multi_shadow`,
`pd_multi_ocs`, `pd_multi_shared`) reported NEW and their clocks were then
recorded in `serving/validate-baselines.txt`. See
`logs/validate_clocks_only.log`.

## Comparing against a packet fabric

Re-run `run.sh` with `--pd-transfer-model shared` (FIFO shared links from the
same `pd_transfer` block) or without the flag (`shadow`, the historical
in-ASTRA-Sim transfer) and compare the per-request `latency` and `ITL`
columns and the transfer CSV.
