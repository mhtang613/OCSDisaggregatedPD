# results/

One folder per experiment session, named `<YYYY-MM-DD>_<slug>`. Each holds the
exact command (`run.sh`), the config as run, the full terminal log, the output
CSVs, a generated `summary.md`, `meta.json` (commit, timestamps, exit code) and
a narrative `SETUP.md` describing the setup and sequence of events.

Create a new session with the `pd-ocs-experiment` skill
(`.claude/skills/pd-ocs-experiment/`), or directly:

```bash
python .claude/skills/pd-ocs-experiment/scripts/run_experiment.py \
    --session <date>_<slug> --label "purpose" \
    -- --cluster-config <config> --block-size 16 --pd-transfer-model ocs \
       --dataset <dataset> --num-reqs <n>
```

| Session | Model | Purpose |
|---|---|---|
| `2026-10-21_pd_ocs_2p2d_example` | ocs | First 2 prefill + 2 decode run over a circuit switch; reference SETUP.md |
| `2026-10-22_pd_shared_2p2d_example` | shared | Same config over FIFO packet links (electrical packet switch baseline) |
| `2026-10-22_pd_shadow_2p2d_example` | shadow | Same config under the original in-ASTRA-Sim shadow-rank transfer |
| `2026-10-22_pd_ocs_2p2d_10x` | ocs | OCS with every request 10x longer (`workloads/example_trace_10x.jsonl`) |
| `2026-10-22_pd_eps_2p2d_10x` | shared | Electrical packet switch baseline on the 10x workload |
| `2026-10-22_pd_shadow_2p2d_10x` | shadow | Original shadow-rank transfer on the 10x workload |

`2026-10-22_10x_COMPARISON.md` tabulates the six sessions above by fabric and request size.

Sessions named `p<N>_...` or `full_...` belong to the sweeps in
[experiments/](../experiments/README.md); their cross-run tables and plots are
under `experiments/out/`.
