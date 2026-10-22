# CSE 585: prefill/decode disaggregation over an optical circuit switch

How to run the three KV-transfer fabrics on the same 2-prefill + 2-decode
cluster and compare them. The simulator and the OCS model are described in
[docs/docs/simulator/specialized/pd-disaggregation.md](docs/docs/simulator/specialized/pd-disaggregation.md);
archived runs with full logs and figures live under [results/](results/).

## Setup (once)

The simulator runs inside a Docker container that mounts this repo.

```bash
# First time: build the container (installs Python deps, then drops you into a shell)
./scripts/docker-sim.sh

# Inside the container, build ASTRA-Sim and install Chakra (first time only)
./scripts/compile.sh
```

If the container already exists, attach to it instead:

```bash
docker start servingsim_docker          # if it is stopped
docker exec -it servingsim_docker bash  # cwd is /app/LLMServingSim
```

Nothing below needs a rebuild; the fabric models are Python under `serving/`.

## The three fabrics

All three use the same cluster config,
[configs/cluster/single_node_multi_pd_ocs_instance.json](configs/cluster/single_node_multi_pd_ocs_instance.json):
instances 0 and 1 are prefill, 2 and 3 are decode, Llama-3.1-8B on RTXPRO6000
profiles at TP=1. The only difference between runs is `--pd-transfer-model`.

| Flag value | What it models | Setup cost | Contention | Transfer record |
|---|---|---|---|---|
| `shadow` | The simulator's original path: per-layer KV sends to a shadow rank inside ASTRA-Sim, overlapped with the prefill, immediate handoff. The ideal fabric. | none | none | no |
| `shared` | Electrical packet switch (EPS): the whole KV sent after prefill over FIFO shared links; overlapping transfers queue. | none | queueing on the links | yes |
| `ocs` | Optical circuit switch: one circuit per transfer between a port of the prefill and a port of the decode instance; re-pointing a port costs the reconfiguration latency; circuits are dedicated. | reconfiguration | port collisions | yes |

Under `shared` and `ocs` the decode instance is chosen when prefill is
admitted and the decode start is delayed until the KV has arrived. TTFT is
unchanged (the prefill instance produces the first token); the fabric shows up
in the first inter-token interval, TPOT and end-to-end latency.

Fabric parameters come from the config's `pd_transfer` block:

```json
"pd_transfer": {
  "reconfig_latency_ns": 20000000,   // ocs: MEMS switching time (20 ms)
  "circuit_bw": 50,                  // ocs: GiB/s per circuit
  "circuit_latency_ns": 2000,        // ocs: propagation per transfer
  "ports": 1,                        // ocs: fabric ports per instance
  "setup": "proactive",              // ocs: reserve at prefill start ("reactive": at prefill end)
  "link_bw": 16,                     // shared: GiB/s per link
  "link_latency_ns": 20000,          // shared: latency per transfer
  "links": 1                         // shared: number of FIFO links
}
```

Note the asymmetry as shipped: the packet link is 16 GiB/s, the circuit 50.
Set `link_bw` to 50 to isolate contention from bandwidth.

## Running (inside the container, from the repo root)

### Shadow (original implementation)

```bash
python -m serving \
    --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
    --block-size 16 --pd-transfer-model shadow \
    --dataset workloads/example_trace.jsonl --num-reqs 10 \
    --output outputs/pd_shadow.csv
```

### EPS (electrical packet switch)

```bash
python -m serving \
    --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
    --block-size 16 --pd-transfer-model shared \
    --dataset workloads/example_trace.jsonl --num-reqs 10 \
    --output outputs/pd_eps.csv
```

### OCS (optical circuit switch)

```bash
python -m serving \
    --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
    --block-size 16 --pd-transfer-model ocs \
    --dataset workloads/example_trace.jsonl --num-reqs 10 \
    --output outputs/pd_ocs.csv
```

Swap `workloads/example_trace.jsonl` for `workloads/example_trace_10x.jsonl`
for requests 10x longer. From the host, prefix any command with
`docker exec servingsim_docker bash -c "cd /app/LLMServingSim && ..."`.

## Reading the output

- The terminal summary ends with per-instance TTFT/TPOT/ITL and, for `shared`
  and `ocs`, a **P/D KV Transfer** block: transfers, bytes, mean/max fabric
  wait, transfer time and handoff delay, and for `ocs` the reconfiguration and
  circuit-reuse counts.
- `--output <file>.csv` holds one row per request (TTFT, TPOT, latency, ITL
  list). For `shared` and `ocs`, `<file>_pd_transfer.csv` holds one row per
  transfer: pair, bytes, prefill end, circuit ready, transfer start/end, wait.
- Sanity check: for each transfer, the first ITL in the request CSV minus the
  handoff delay in the transfer CSV should be a normal first decode step
  (about 11 to 22 ms here). TTFT should be the same across the three fabrics.

## Archived runs and figures

Each experiment is archived as `results/<date>_<slug>/` with the exact
command (`run.sh`), terminal log, output CSVs, config, a generated
`summary.md`, a narrative `SETUP.md`, and `figures/` (topology, per-instance
timeline, zoom on the longest wait). The runner that produces one of these is:

```bash
python .claude/skills/pd-ocs-experiment/scripts/run_experiment.py \
    --session <date>_<slug> --label "purpose" \
    -- --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
       --block-size 16 --pd-transfer-model ocs \
       --dataset workloads/example_trace.jsonl --num-reqs 10
```

It works from the host (it execs into the container) or inside it. Existing
sessions are indexed in [results/README.md](results/README.md); the
shadow / EPS / OCS comparison at both request sizes is in
[results/2026-10-22_10x_COMPARISON.md](results/2026-10-22_10x_COMPARISON.md).
Figures need matplotlib, which is only in the container; regenerate a
session's with its `make_figures.sh`.

## Regression check after code changes

If you touch anything under `serving/`, run the recorded-clock suite inside
the container before trusting new results:

```bash
./serving/validate.sh --clocks-only
```

Every pre-existing scenario must report PASS; `pd_multi_shadow`,
`pd_multi_ocs` and `pd_multi_shared` cover the fabric models.
