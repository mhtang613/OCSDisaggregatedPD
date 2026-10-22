# Session: original shadow-rank transfer, 2 prefill + 2 decode, base workload

Date: 2026-10-22. Repository commit `d4e0aeb`, `serving/` and `configs/` clean.
Container `servingsim_docker`; no rebuild needed.
Purpose: the simulator's original P/D implementation on the base workload, so the shadow baseline exists at both request sizes.

## Folder contents

`run.sh` (exact command), `cluster_config.json`, `logs/terminal_output.log`,
`outputs/` (per-request CSV), `summary.md`
(generated tables), `meta.json`, `figures/` (topology only, since the shadow model records no transfers),
`make_figures.sh`.

## Setup

Same cluster as `2026-10-21_pd_ocs_2p2d_example`: instances 0 and 1 prefill,
2 and 3 decode, Llama-3.1-8B on RTXPRO6000 profiles, TP=1, `LOAD` routing,
block size 16, `pd_transfer` block unchanged (OCS: 20 ms reconfiguration,
50 GiB/s circuits, 1 port per instance, proactive; shared: 1 FIFO link at
16 GiB/s + 20 us).

Workload: `workloads/example_trace.jsonl`, 10 requests (prompts 2 to 22 tokens, outputs 9 to 104).

## What this models

See `../2026-10-22_pd_shadow_2p2d_10x/SETUP.md`: per-layer KV sends to a
shadow rank inside ASTRA-Sim, overlapped with the prefill, immediate handoff,
no per-transfer record.

## Figures

![Topology](figures/topology.png)

## Observations

Mean latency 661.6 ms, mean first ITL 16.9 ms, TTFT 11.3 ms. The OCS run on
the same workload (`../2026-10-21_pd_ocs_2p2d_example`) reads 670.7 ms and
26.7 ms; the shared-link run reads 660.3 ms and 16.4 ms.
