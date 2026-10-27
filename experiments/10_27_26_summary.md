# OCS-connected prefill/decode disaggregation: summary as of 2026-10-27

## Data sources and how to reproduce them

Every number, table and plot in this file comes from the session archives
listed below, through one intermediate step: `experiments/aggregate.py`
reads each session's archived CSVs and writes one row per session to
`experiments/out/<phase>.csv`, and the tables and plots are read from that
file. Nothing is taken from a terminal log or typed by hand. All runs are
at git commit `5e6e59b` with the uncommitted `serving/` changes described
under "What was built"; `meta.json` in each session records the commit and
dirty flag.

| Data | Sessions | Used for |
|---|---|---|
| Phase 0 | `results/p0_*` (14) | sanity only; not cited in the findings |
| Phase 1 | `results/p1_*` (192) | every table and plot below |
| Hand runs | `results/2026-10-21_pd_ocs_2p2d_example`, `results/2026-10-22_pd_{shared,shadow}_2p2d_example`, `results/2026-10-22_pd_{ocs,eps,shadow}_2p2d_10x` (6) | finding 1 only (request size) |

Phase 1 sessions are named
`p1_<fabric>_<P>p<D>d_medium_<load>[_r<ms>][_wait][_circuit]`: fabric
`ocs` / `eps` / `shadow`; topology 2p2d or 8p8d; load low / mid / high
(5 / 15 / 40 requests/s per prefill instance, 2 s of Poisson arrivals, so
20 / 60 / 160 requests at 2+2 and 80 / 240 / 640 at 8+8); reconfiguration
10 to 100 ms in 10 ms steps for OCS. No suffix is the greedy port policy
with LOAD routing, `_wait` the non-preemptive policy with LOAD routing,
`_wait_circuit` adds circuit-aware routing. Each folder holds `run.sh` (the
exact command), the cluster config, the terminal log, the per-request and
per-transfer CSVs, a generated `summary.md` and `meta.json`.

To regenerate all of it, from the repo root on the host with
`servingsim_docker` running (each sweep execs into the container; completed
sessions are skipped, `--force` reruns them):

```bash
# phase 0 and phase 1, three OCS variants; EPS and shadow run once each
python experiments/sweep.py p0 --policy greedy --jobs 2
python experiments/sweep.py p1 --policy greedy --jobs 2
python experiments/sweep.py p0 --jobs 2                       # wait
python experiments/sweep.py p1 --jobs 2
python experiments/sweep.py p0 --routing CIRCUIT --jobs 2     # wait + circuit
python experiments/sweep.py p1 --routing CIRCUIT --jobs 2

# the six hand runs (base trace and 10x trace; ocs / shared / shadow)
for model in ocs shared shadow; do
  for trace in example_trace example_trace_10x; do
    python .claude/skills/pd-ocs-experiment/scripts/run_experiment.py \
        --session hand_${model}_${trace} \
        -- --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
           --block-size 16 --pd-transfer-model $model \
           --dataset workloads/$trace.jsonl --num-reqs 10
  done
done

# tables and plots (matplotlib lives in the container)
docker exec servingsim_docker bash -c "cd /app/LLMServingSim && \
    python experiments/aggregate.py p0 && python experiments/aggregate.py p1 && \
    cd experiments && python plot_high_load.py"
```

The sweep writes its cluster configs to `experiments/generated/configs/`
(for example `8p8d_r100_ports1_wait.json`) and its workloads to
`experiments/generated/workloads/` (`medium_high_8p.jsonl`); both are
deterministic and regenerated if deleted. The simulator is deterministic,
so a rerun reproduces every clock exactly; a changed clock means the code
changed, and `./serving/validate.sh --clocks-only` says where.

## The question

Can a MEMS optical circuit switch (OCS) connect prefill and decode clusters
for disaggregated LLM serving without its reconfiguration latency hurting
end-to-end latency, if the inference scheduler sets circuits up proactively
and routes requests with the switch in mind? The comparison is against an
electrical packet switch (EPS) at the same bandwidth.

## What was built

All of it in the LLMServingSim repo, Python only, no changes to the ASTRA-Sim
or Chakra submodules. Every default code path is byte-identical to before
(75 recorded regression clocks pass).

| Piece | Where | What it does |
|---|---|---|
| KV transfer models | `serving/core/ocs_model.py`, `--pd-transfer-model` | `shadow` (original: per-layer sends inside ASTRA-Sim, instant handoff), `shared` (EPS: FIFO packet links, queueing), `ocs` (ports, circuits, reconfiguration latency, dedicated bandwidth). The two new models delay the decode start until the KV has arrived; TTFT is unchanged by construction |
| Port policy | `pd_transfer.policy` | `greedy` (original: a reservation may tear down a circuit others are waiting on) or `wait` (non-preemptive) |
| Circuit-aware routing | `--request-routing-policy CIRCUIT` | decode instance chosen as the cheapest fabric path among those within a load tolerance of the least-loaded; the scheduler/switch co-design |
| Experiment skill | `.claude/skills/pd-ocs-experiment/` | runs one session and archives command, config, log, CSVs, generated summary, topology and timeline figures under `results/<session>/` |
| Sweep infrastructure | `experiments/` | `gen_cluster.py`, `gen_workload.py` (requests/s per prefill instance), `sweep.py` (phases, parallel, resumable), `aggregate.py` (tables + plots) |

## What was run

| Phase | Sessions | Content |
|---|---|---|
| Hand runs | 6 | 2+2 example under shadow / EPS / OCS at 1x and 10x request sizes |
| p0 | 14 | sanity at 2+2 and 1+1, three OCS variants |
| p1 | 192 | reconfiguration 10 to 100 ms x load (5 / 15 / 40 req/s per prefill instance) at 2+2 and 8+8, medium requests, 50 GiB/s both fabrics; OCS as greedy, wait, and wait + circuit; EPS and shadow references |

## Findings

**1. Request size does not move the OCS cost.** Going from 15 MiB to
150 MiB of KV shipped changed the EPS handoff from 0.1 to 0.9 ms and the OCS
not at all (about 10 ms mean), because the OCS cost is reconfiguration and
port contention, not bytes. Transfer time at 50 GiB/s is tens to hundreds of
microseconds against a 20 ms switch.

**2. With the original controller the OCS loses everywhere, and badly.**
Greedy policy, one port per instance, load-based routing: nearly every
transfer re-points a port (638 of 640 at 8+8 high), displaced circuits
cascade, and mean handoff delay reaches seconds at mid load and tens of
seconds at high load. The EPS sits at 0.3 ms in every cell because it never
queues at these loads.

**3. Non-preemptive ports fix the cascade but not the scatter.** `wait`
is a 3x to 15x improvement at low and mid load, but at high load
reconfigurations still track the transfer count because load-based routing
sends each prefill instance's requests to every decode instance.

**4. Circuit-aware routing makes the OCS match the EPS at every point in
the grid, and reconfiguration latency stops mattering.** Reconfigurations
collapse to one per prefill instance (2 at 2+2, 8 at 8+8): the router settles
on a perfect prefill-to-decode matching after the first request and holds it.
p99 TPOT equals the EPS value to a tenth of a millisecond from 10 to 100 ms;
decode load stays balanced within 3 requests, the same as EPS.

Mean handoff delay in ms at 10 / 20 / 50 / 100 ms reconfiguration; EPS is
0.3 to 0.4 in every cell:

| Cell | greedy | wait | wait + circuit |
|---|---|---|---|
| 2+2 high | 85 / 1,071 / 3,828 / 8,461 | 8.5 / 364 / 2,110 / 3,025 | 0.3 / 0.4 / 1.0 / 2.6 |
| 8+8 mid | 254 / 1,305 / 6,457 / 10,043 | 3.3 / 82 / 1,838 / 7,036 | 0.3 / 0.5 / 1.5 / 3.2 |
| 8+8 high | 2,997 / 8,739 / 9,948 / 22,667 | 2,133 / 3,704 / 11,007 / 21,327 | 0.3 / 0.4 / 0.8 / 2.0 |

![handoff delay vs reconfiguration latency](out/p1_reconfig_handoff_mean.png)

![p99 TPOT vs reconfiguration latency](out/p1_reconfig_tpot_p99.png)

Circles are greedy, triangles wait, squares wait + circuit; dashed is EPS,
dotted is shadow.

## Caveats

- **The EPS never queued.** These results show the OCS matching a
  congestion-free packet fabric, not beating one. The regime where
  congestion-freedom pays has not been reached; it needs the packet link
  loaded (large requests, or lower EPS bandwidth).
- **The load score ignores queued handoffs.** A request whose KV is in the
  transfer queue counts toward no instance, so under greedy and wait the
  LOAD router over-fills decode instances with big backlogs (281 vs 10
  requests at 8+8 high, 100 ms). One-line fix in `Router._load_score`;
  would improve those rows without changing the ordering. CIRCUIT and EPS
  are unaffected.
- **Scope of the model.** The transfer is charged outside ASTRA-Sim, so it
  does not contend with the instances' own collectives; control-plane
  signalling is folded into the reconfiguration latency; the circuit-aware
  router sees fabric state instantly. Medium requests only so far; symmetric
  topologies only.

## Next steps

1. Fix the load score and re-run the `wait` rows at 8+8 high to confirm.
2. Phase 3 (request size, 4+4) under wait + circuit against a loaded EPS;
   the first place a difference in the OCS's favour can appear.
3. Phase 2 (topology, including 2+4, 4+2, 4+8, 8+4 and 16+16) under
   wait + circuit; asymmetric ratios are where a one-port matching cannot
   cover every pair and the load tolerance will be exercised.
4. Phase 4 (ports) only for the asymmetric cases.

## Where things are

- Session archives: `results/<session>/` (index in `results/README.md`)
- Phase tables and plots: `experiments/out/p1.md`, `experiments/out/p1_*.png`
- Reports: `experiments/out/p1_REPORT.md` (original controller),
  `experiments/out/p1_REPORT_optimized.md` (both optimizations)
- Reproduction: `CSE585_README.md` (commands per fabric),
  `experiments/README.md` (sweeps)
- Code state: uncommitted on top of commit `d4e0aeb`; `git status` lists it

## High-load comparisons

Both figures are phase 1 at high load (40 requests/s per prefill instance,
160 requests at 2+2 and 640 at 8+8), x = reconfiguration latency, one colour
per topology. Drawn by `experiments/plot_high_load.py` from `out/p1.csv`.

### OCS wait + circuit against EPS

![OCS wait+circuit vs EPS, high load](out/p1_high_circuit_vs_eps.png)

The OCS is within 2.3 ms of the EPS on mean handoff delay at 100 ms, and
indistinguishable from it on p99 TPOT and p99 latency across the whole axis.
The residual grows with reconfiguration latency because it is the one warm-up
reconfiguration per pair, amortized over the run; 8+8 sits below 2+2 for the
same reason (four times as many requests share each pair's single switch).
Reconfiguration count is constant at the number of prefill instances; the EPS
has none.

### OCS wait + circuit against the original greedy controller

![OCS wait+circuit vs OCS greedy, high load, log y](out/p1_high_circuit_vs_greedy.png)

Three metrics are on a log axis because the gap is three to four orders of
magnitude: greedy mean handoff delay runs from 85 ms to 8.5 s at 2+2 and from
3 s to 23 s at 8+8, against 0.3 to 2.6 ms for wait + circuit. Greedy p99
TPOT rises from 15 ms to 190 ms (2+2) and from 105 ms to 590 ms (8+8), while
wait + circuit stays at the EPS value of 15 ms. The reconfiguration panel is
the mechanism: greedy reconfigures on nearly every transfer (147 to 152 of
160, 626 to 640 of 640), wait + circuit on 2 and 8. The non-monotone
greedy curves are a signature of the displacement cascade, whose depth
depends on the exact arrival order rather than only on the switching time.
