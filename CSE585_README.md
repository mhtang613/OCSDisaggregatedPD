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

Nothing below needs a rebuild; the fabric models, port policy and routing are Python under `serving/`.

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

The hand-run config ships with a 16 GiB/s packet link against a 50 GiB/s
circuit. The sweeps below do not use it: `experiments/gen_cluster.py` writes
its own configs with both fabrics at 50 GiB/s, so bandwidth is never the
difference between OCS and EPS there.

`policy` (not shown above, default `greedy`) selects the port rule:
`greedy` lets a reservation tear down a circuit other requests are waiting
on; `wait` is non-preemptive.
[configs/cluster/single_node_multi_pd_ocs_wait_instance.json](configs/cluster/single_node_multi_pd_ocs_wait_instance.json)
is the same cluster with `"policy": "wait"`.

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

### OCS with the non-preemptive port policy and circuit-aware routing

```bash
python -m serving \
    --cluster-config configs/cluster/single_node_multi_pd_ocs_wait_instance.json \
    --block-size 16 --pd-transfer-model ocs --request-routing-policy CIRCUIT \
    --dataset workloads/example_trace.jsonl --num-reqs 10 \
    --output outputs/pd_ocs_circuit.csv
```

`policy: wait` in that config stops a reservation from tearing down a circuit
other requests are waiting on; `CIRCUIT` routing picks the decode instance
the fabric can reach cheapest within a load tolerance. Together they are the
scheduler/switch co-design.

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
  (about 11 to 31 ms here). TTFT should be the same across the three fabrics.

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

## Sweeps

The parameter sweeps are driven from [experiments/](experiments/README.md).
`sweep.py` expands a phase into sessions under `results/`, generating the
cluster configs and Poisson workloads it needs under `experiments/generated/`;
`aggregate.py` turns a phase's sessions into a table and plots under
`experiments/out/`. Both run from the host (`sweep.py` execs into the
container) or inside it. A session whose `meta.json` records exit code 0 is
skipped, so a sweep resumes where it stopped; `--force` reruns.

```bash
python experiments/sweep.py --list              # phases and run counts
python experiments/sweep.py p1 --dry-run        # list sessions without running
python experiments/sweep.py p1 --only 8p8d      # substring filter on session names
```

### Reproducing the phase 0 and phase 1 results

Phase 0 is a 14-session sanity set (2+2 and 1+1, medium requests, mid load).
Phase 1 is reconfiguration latency 10 to 100 ms in 10 ms steps, times load
5 / 15 / 40 requests/s per prefill instance, at 2+2 and 8+8, with EPS and
shadow references. Each phase was run three times, once per OCS variant;
EPS and shadow are shared across the three and only run once.

```bash
# original controller: greedy ports, LOAD routing (sessions with no suffix)
python experiments/sweep.py p0 --policy greedy --jobs 2
python experiments/sweep.py p1 --policy greedy --jobs 2

# non-preemptive ports, LOAD routing (sessions *_wait)
python experiments/sweep.py p0 --jobs 2
python experiments/sweep.py p1 --jobs 2

# non-preemptive ports plus circuit-aware routing (sessions *_wait_circuit)
python experiments/sweep.py p0 --routing CIRCUIT --jobs 2
python experiments/sweep.py p1 --routing CIRCUIT --jobs 2
```

Phase 1 is 192 sessions in total; the 8+8 high-load runs take minutes each.
Two parallel jobs was reliable on a Docker VM with 7.7 GB of RAM; four
produced sporadic kills.

Then aggregate and plot, inside the container (matplotlib lives there):

```bash
docker exec servingsim_docker bash -c "cd /app/LLMServingSim && \
    python experiments/aggregate.py p0 && python experiments/aggregate.py p1"
docker exec servingsim_docker bash -c "cd /app/LLMServingSim/experiments && \
    python plot_high_load.py"
```

`aggregate.py` writes `experiments/out/p1.csv`, `p1.md` and the four
`p1_reconfig_*.png` plots (greedy circles, wait triangles, wait + circuit
squares; EPS dashed, shadow dotted). `plot_high_load.py` draws the two
high-load comparisons, `p1_high_circuit_vs_eps.png` and
`p1_high_circuit_vs_greedy.png`, from `p1.csv`.

Finally, write the dated summary. The numbers section is drafted by a
script; the narrative follows the `pd-sweep-summary` skill in
`.claude/skills/pd-sweep-summary/SKILL.md`:

```bash
python .claude/skills/pd-sweep-summary/scripts/summary_tables.py p0 p1 \
    --x-values 10,20,50,100 --out experiments/<MM_DD_YY>_summary.md
```

Spot-check a sweep before trusting it: each session's `summary.md` ends with
a first-ITL-minus-handoff-delay table that should sit in the 11 to 31 ms
band on this model, and `n_requests` in `p1.csv` should equal the workload
size (rate x prefill instances x 2 s).

### Where the results are

- [experiments/10_28_26_summary.md](experiments/10_28_26_summary.md): the
  imbalanced-ratio findings (2:1, 3:1, 1:2, 1:3) as of 2026-10-28, phase 5.
- [experiments/10_27_26_summary.md](experiments/10_27_26_summary.md): the
  symmetric-topology findings as of 2026-10-27, with the headline table and plots.
- [experiments/out/p1_REPORT.md](experiments/out/p1_REPORT.md) (greedy) and
  [experiments/out/p1_REPORT_optimized.md](experiments/out/p1_REPORT_optimized.md)
  (wait, wait + circuit): per-phase reports.
- [experiments/out/p1.md](experiments/out/p1.md): one row per session.
- [experiments/out/p5.md](experiments/out/p5.md): one row per phase 5 session.
- `results/p0_*`, `results/p1_*`, `results/p5_*`: the session archives themselves.

Phase `p5` (imbalanced prefill:decode ratios) was run on 2026-10-28 the same
way as phase 1, three sweeps per variant: `sweep.py p5 --policy greedy`,
`sweep.py p5`, `sweep.py p5 --routing CIRCUIT`, then
`aggregate.py p5` and `plot_high_load.py p5`. Keep `--jobs` at 4 or below
on the 7.7 GB Docker VM; six jobs OOM-killed three sessions.

Phases `p2` (topology), `p3` (request size) and `p4` (ports) are defined in
`sweep.py` but have not been run.

## Regression check after code changes

If you touch anything under `serving/`, run the recorded-clock suite inside
the container before trusting new results:

```bash
./serving/validate.sh --clocks-only
```

Every pre-existing scenario must report PASS. Five scenarios cover this
work: `pd_multi_shadow`, `pd_multi_ocs`, `pd_multi_shared`,
`pd_multi_ocs_wait` and `pd_multi_ocs_circuit`.
