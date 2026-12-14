# experiments/

Sweep infrastructure for the OCS versus electrical-packet-switch (EPS)
prefill/decode study. Four scripts, each usable alone:

| Script | Does |
|---|---|
| `gen_cluster.py` | writes a cluster config with P prefill + D decode instances and a `pd_transfer` block in which the OCS circuit and the EPS link have the **same** bandwidth |
| `gen_workload.py` | writes a JSONL workload from a size tier (small / medium / large), an offered load in **requests/s per prefill instance**, and a duration; Poisson arrivals, unique token ids |
| `sweep.py` | expands a phase into sessions, generates what each needs, runs them through the `pd-ocs-experiment` runner (parallel with `--jobs`), skips completed sessions |
| `aggregate.py` | walks `results/`, writes one table per phase to `out/<phase>.csv` and `.md`, draws the cross-run plots to `out/<phase>_*.png` |

## Layout

```text
experiments/
├── gen_cluster.py
├── gen_workload.py
├── sweep.py            phase definitions live here (PHASES, LOADS, TOPOLOGIES, RECONFIG_MS)
├── aggregate.py
├── generated/          configs/ and workloads/ the sweep created; reproducible, safe to delete
└── out/                tables and plots per phase
```

Sessions themselves go to
`results/<phase>_<fabric>_<P>p<D>d_<size>_<load>[_r<ms>][_ports<n>][_wait]/`
in the usual archive layout (`run.sh`, config, log, CSVs, `summary.md`, `meta.json`).
The trailing `_wait` marks the OCS port policy; a session without it ran the
original `greedy` policy.

## Phases

```bash
python experiments/sweep.py --list
```

| Phase | Runs | What it varies |
|---|---|---|
| `p0` | 6 | sanity: 2+2 medium mid at 10 and 100 ms, EPS, shadow, plus 1+1 OCS at both |
| `p1` | 72 | reconfiguration latency 10 to 100 ms x load, at 2+2 and 8+8, medium size |
| `p2` | 108 | topology (1+1 to 16+16 and four asymmetric ratios) x load, OCS at 20 / 50 ms |
| `p3` | 36 | request size x load at 4+4, OCS at 20 / 50 ms |
| `p4` | 12 | ports per instance (1, 2, far-side count) at 4+4 and 8+8 |
| `p5` | 144 | imbalanced prefill:decode ratios 2:1, 3:1, 1:2, 1:3 at base scale (2+1, 3+1, 1+2, 1+3) and 4x (8+4, 12+4, 4+8, 4+12) x load, OCS at 10 / 20 / 50 / 100 ms |
| `p6` | 20 | phase 1 at the other symmetric scales: 4+4 and 16+16 x mid / high, OCS at 10 / 20 / 50 / 100 ms and EPS (run with `--policy wait --routing CIRCUIT`) |
| `full` | 972 | the whole grid |

Every phase includes EPS and shadow at the same (topology, size, load) as
references. EPS has no reconfiguration axis, so it costs one run per
workload rather than ten.

OCS runs also carry a **port policy** (`--policy`, default `wait`):

- `greedy`: the original controller. A reservation takes the port whose
  circuit frees up soonest even if other reservations are waiting on it; the
  displaced requests rebuild the circuit at transfer time, which can displace
  the newcomer in turn. Phase 1 was run with this.
- `wait`: non-preemptive. A reservation may only take an unconnected port or
  one whose circuit has no outstanding reservation; otherwise it is deferred
  to transfer time, and only a transfer that must run displaces a circuit,
  the one with the fewest requests waiting on it.

Measured on three of phase 1's worst cells (mean handoff delay):

| cell | greedy | wait |
|---|---|---|
| 2+2 mid, 100 ms | 1,969 ms | 132 ms |
| 2+2 high, 20 ms | 1,071 ms | 364 ms |
| 8+8 mid, 20 ms | 1,305 ms | 82 ms |

OCS runs can also use **circuit-aware routing** (`--routing CIRCUIT`,
default `LOAD`, adds a `_circuit` suffix): the decode instance is the one
the fabric can reach cheapest among those within the load tolerance of the
least-loaded. On 8+8 mid at 20 ms with `wait`, LOAD gives 251
reconfigurations and 82 ms mean handoff; CIRCUIT gives 8 and 0.5 ms with
load still exactly balanced.

Fixed choices, all in `sweep.py`:

- fabric bandwidth 50 GiB/s for both OCS circuit and EPS link
- 2 s of Poisson arrivals per workload; request count = rate x P x 2
- load levels (req/s per prefill instance): small and medium 5 / 15 / 40,
  large 2 / 5 / 10, because a large prompt takes about 10x the prefill time
- sizes: small = base trace, medium = prompt and output x10, large = prompt
  x100 and output x10

## Running

```bash
python experiments/sweep.py p1 --jobs 4          # from the host; execs into servingsim_docker
python experiments/sweep.py p1 --dry-run         # list the sessions that would run
python experiments/sweep.py p2 --only 16p16d     # substring filter
docker exec servingsim_docker bash -c "cd /app/LLMServingSim && python experiments/aggregate.py p1"
```

Load is per prefill instance, so an imbalanced phase 5 cell offers its
decode side P/D times the per-instance rate of the balanced cells: 3+1 at
high load puts 120 req/s on one decode instance, 1+3 puts 13 on each of
three. Compare ratios against the EPS and shadow rows of the same cell,
which carry the same imbalance, rather than against phase 1.

A session is skipped when its `meta.json` says exit code 0, so an
interrupted sweep resumes where it stopped; `--force` re-runs. Runs are
independent (each gets its own ASTRA-Sim input directory), so `--jobs` up to
the core count is safe. Phase 0 runs took 7 to 16 s each at 30 to 60
requests; expect minutes per run at 16+16 and high load.

Aggregation needs matplotlib for the plots, which only the container has;
the tables need nothing beyond the standard library.

## After a sweep

Aggregate, then write the dated summary. The `pd-sweep-summary` Claude skill
(`.claude/skills/pd-sweep-summary/`) drafts the numbers section from the
phase table and describes the narrative around it:

```bash
docker exec servingsim_docker bash -c "cd /app/LLMServingSim && python experiments/aggregate.py p1"
python .claude/skills/pd-sweep-summary/scripts/summary_tables.py p0 p1 \
    --x-values 10,20,50,100 --out experiments/<MM_DD_YY>_summary.md
```

The draft holds what ran, the per-cell headline tables (mean handoff delay,
p99 TPOT, p99 latency, reconfigurations) per OCS variant with EPS and shadow
references, the phase's plots and sanity flags, with a `<!-- TODO -->` marker
wherever prose belongs. `10_27_26_summary.md` is the finished form. One
summary per sweep, named by date; earlier ones are kept.

## Reading the output

`out/<phase>.md` has one row per session: TTFT, first inter-token interval,
TPOT and latency (mean and p99 over requests), handoff delay (mean, p99, max
over transfers), fraction of transfers that waited zero, reconfiguration
count. The plots put OCS on its x axis as solid lines, with EPS dashed and
shadow dotted at the same (topology, size, load).

The consistency check still applies per session: `results/<session>/summary.md`
ends with the first-ITL-minus-handoff-delay table, which should sit in the
11 to 25 ms band on this model. A sweep is not finished until that has been
spot-checked on its extreme points.

## Phase 1 result

See `out/p1_REPORT.md`. In short: with the greedy policy and one port per
instance, nearly every transfer re-points a port and the displacement
cascade makes handoff delay grow to seconds at mid load and tens of seconds
at high load, while the EPS baseline never queues. The `wait` policy was
added in response; re-run phase 1 with it (`sweep.py p1`, the default) to
get the comparable curves.

## Phase 0 result

At 2+2, medium size, 15 req/s per prefill instance: a 10 ms reconfiguration
costs 8.7 ms mean handoff delay; 100 ms costs 1.97 s, because with one port
per instance the greedy controller displaces circuits that still have
pending transfers and the two prefill instances thrash. 1+1 reconfigures
exactly once at either latency. EPS and shadow are within 0.3 ms of each
other. That thrash is a property of the current control-plane policy
(displace on demand), not of the switch; a non-preemptive policy or a second
port is the obvious experiment, and `p4` covers the port half.
