# Run summary: 2026-10-22_pd_shadow_2p2d_10x

## Command

```bash
python -m serving --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json --block-size 16 --pd-transfer-model shadow --dataset workloads/example_trace_10x.jsonl --num-reqs 10 --output outputs/2026-10-22_pd_shadow_2p2d_10x.csv
```

Exit code: 0

## Terminal summary

| Metric | Value |
|---|---|
| Total requests | 10 |
| Total clocks (ns) | 12114694148 |
| Total input tokens | 1200 |
| Total generated tokens | 5900 |
| Request throughput (req/s) | 0.83 |
| Average generation throughput (tok/s) | 487.01 |

## Per-request results

Source: `2026-10-22_pd_shadow_2p2d_10x.csv`

| Req | Instance | In | Out | TTFT | TPOT | Latency | First ITL |
|---|---|---|---|---|---|---|---|
| 0 | 2 | 100 | 700 | 12.47 ms | 11.37 ms | 7959.30 ms | 11.14 ms |
| 1 | 3 | 220 | 1040 | 15.40 ms | 11.31 ms | 11766.76 ms | 11.24 ms |
| 2 | 2 | 160 | 690 | 14.27 ms | 11.38 ms | 7855.63 ms | 11.45 ms |
| 3 | 3 | 40 | 120 | 11.94 ms | 11.24 ms | 1349.74 ms | 16.65 ms |
| 4 | 2 | 130 | 960 | 13.48 ms | 11.39 ms | 10936.45 ms | 16.66 ms |
| 5 | 3 | 150 | 630 | 14.23 ms | 11.31 ms | 7128.61 ms | 14.12 ms |
| 6 | 2 | 150 | 840 | 14.23 ms | 11.40 ms | 9578.12 ms | 15.24 ms |
| 7 | 3 | 20 | 90 | 11.74 ms | 11.32 ms | 1019.21 ms | 21.09 ms |
| 8 | 2 | 180 | 580 | 14.19 ms | 11.40 ms | 6611.95 ms | 12.29 ms |
| 9 | 3 | 50 | 260 | 11.97 ms | 11.24 ms | 2922.13 ms | 17.18 ms |

## KV transfers

No transfer CSV: the run used the default `shadow` model, whose transfer is charged inside ASTRA-Sim and leaves no per-transfer record.
