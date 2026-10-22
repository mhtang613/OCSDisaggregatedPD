# Run summary: 2026-10-22_pd_shadow_2p2d_example

## Command

```bash
python -m serving --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json --block-size 16 --pd-transfer-model shadow --dataset workloads/example_trace.jsonl --num-reqs 10 --output outputs/2026-10-22_pd_shadow_2p2d_example.csv
```

Exit code: 0

## Terminal summary

| Metric | Value |
|---|---|
| Total requests | 10 |
| Total clocks (ns) | 1656765198 |
| Total input tokens | 120 |
| Total generated tokens | 581 |
| Request throughput (req/s) | 6.04 |
| Average generation throughput (tok/s) | 350.68 |

## Per-request results

Source: `2026-10-22_pd_shadow_2p2d_example.csv`

| Req | Instance | In | Out | TTFT | TPOT | Latency | First ITL |
|---|---|---|---|---|---|---|---|
| 0 | 2 | 10 | 70 | 11.18 ms | 11.09 ms | 776.59 ms | 11.09 ms |
| 1 | 3 | 22 | 104 | 11.73 ms | 11.11 ms | 1156.29 ms | 11.09 ms |
| 2 | 2 | 16 | 69 | 11.27 ms | 11.23 ms | 774.64 ms | 22.24 ms |
| 3 | 3 | 4 | 12 | 11.03 ms | 12.06 ms | 143.66 ms | 21.93 ms |
| 4 | 2 | 13 | 96 | 11.20 ms | 11.13 ms | 1068.89 ms | 14.66 ms |
| 5 | 3 | 15 | 63 | 11.22 ms | 11.24 ms | 708.30 ms | 21.25 ms |
| 6 | 2 | 15 | 84 | 11.22 ms | 11.12 ms | 934.56 ms | 13.78 ms |
| 7 | 3 | 2 | 9 | 11.19 ms | 11.47 ms | 102.94 ms | 14.45 ms |
| 8 | 3 | 18 | 58 | 11.76 ms | 11.30 ms | 656.01 ms | 21.52 ms |
| 9 | 2 | 5 | 26 | 11.06 ms | 11.30 ms | 293.59 ms | 17.36 ms |

## KV transfers

No transfer CSV: the run used the default `shadow` model, whose transfer is charged inside ASTRA-Sim and leaves no per-transfer record.
