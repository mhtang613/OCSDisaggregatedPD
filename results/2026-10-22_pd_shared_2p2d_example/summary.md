# Run summary: 2026-10-22_pd_shared_2p2d_example

## Command

```bash
python -m serving --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json --block-size 16 --pd-transfer-model shared --dataset workloads/example_trace.jsonl --num-reqs 10 --output outputs/2026-10-22_pd_shared_2p2d_example.csv
```

Exit code: 0

## Terminal summary

| Metric | Value |
|---|---|
| Total requests | 10 |
| Total clocks (ns) | 1658735427 |
| Total input tokens | 120 |
| Total generated tokens | 581 |
| Request throughput (req/s) | 6.03 |
| Average generation throughput (tok/s) | 350.27 |

### P/D KV transfer block

```text
P/D transfer model: shared
Transfers: 10, total KV shipped: 15.0 MiB
Fabric wait (ns)   mean 0  max 0
Transfer time (ns) mean 111553  max 187847
Handoff delay (ns) mean 111553  max 187847
Shared links: 1 x 16 GiB/s + 20000 ns
```

## Per-request results

Source: `2026-10-22_pd_shared_2p2d_example.csv`

| Req | Instance | In | Out | TTFT | TPOT | Latency | First ITL |
|---|---|---|---|---|---|---|---|
| 0 | 2 | 10 | 70 | 11.18 ms | 11.11 ms | 777.72 ms | 12.09 ms |
| 1 | 3 | 22 | 104 | 11.72 ms | 11.07 ms | 1152.12 ms | 11.31 ms |
| 2 | 2 | 16 | 69 | 11.20 ms | 11.11 ms | 766.55 ms | 12.20 ms |
| 3 | 3 | 4 | 12 | 10.96 ms | 12.08 ms | 143.87 ms | 22.21 ms |
| 4 | 2 | 13 | 96 | 11.19 ms | 11.15 ms | 1070.87 ms | 15.77 ms |
| 5 | 3 | 15 | 63 | 11.21 ms | 11.22 ms | 706.76 ms | 21.47 ms |
| 6 | 3 | 15 | 84 | 11.26 ms | 11.12 ms | 934.21 ms | 15.43 ms |
| 7 | 2 | 2 | 9 | 11.14 ms | 11.24 ms | 101.03 ms | 12.61 ms |
| 8 | 3 | 18 | 58 | 11.74 ms | 11.24 ms | 652.31 ms | 20.03 ms |
| 9 | 2 | 5 | 26 | 11.03 ms | 11.46 ms | 297.59 ms | 20.39 ms |

## KV transfers

Source: `2026-10-22_pd_shared_2p2d_example_pd_transfer.csv`

| Req | Pair (P to D) | KV bytes | Prefill done | Circuit ready | Fabric wait | Transfer | Handoff delay | Reconfigured |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 to 2 | 1310720 | 58.11 ms | 58.11 ms | 0.00 ms | 96.3 us | 0.10 ms | 0 |
| 1 | 1 to 3 | 2883584 | 359.66 ms | 359.66 ms | 0.00 ms | 187.8 us | 0.19 ms | 0 |
| 2 | 0 to 2 | 2097152 | 490.82 ms | 490.82 ms | 0.00 ms | 142.1 us | 0.14 ms | 0 |
| 3 | 1 to 3 | 524288 | 581.87 ms | 581.87 ms | 0.00 ms | 50.5 us | 0.05 ms | 0 |
| 4 | 0 to 2 | 1703936 | 599.06 ms | 599.06 ms | 0.00 ms | 119.2 us | 0.12 ms | 0 |
| 5 | 1 to 3 | 1966080 | 616.04 ms | 616.04 ms | 0.00 ms | 134.4 us | 0.13 ms | 0 |
| 6 | 0 to 3 | 1966080 | 622.08 ms | 622.08 ms | 0.00 ms | 134.4 us | 0.13 ms | 0 |
| 7 | 1 to 2 | 262144 | 823.08 ms | 823.08 ms | 0.00 ms | 35.3 us | 0.04 ms | 0 |
| 8 | 0 to 3 | 2359296 | 915.58 ms | 915.58 ms | 0.00 ms | 157.3 us | 0.16 ms | 0 |
| 9 | 1 to 2 | 655360 | 1038.00 ms | 1038.00 ms | 0.00 ms | 58.1 us | 0.06 ms | 0 |

### Consistency check: handoff delay vs first inter-token interval

The handoff delay should appear exactly once, as an inflated first ITL on the decode side. 
The difference column should be a normal first decode step (roughly constant across requests).

| Req | Handoff delay | First ITL | Difference |
|---|---|---|---|
| 0 | 0.10 ms | 12.09 ms | 12.00 ms |
| 1 | 0.19 ms | 11.31 ms | 11.13 ms |
| 2 | 0.14 ms | 12.20 ms | 12.06 ms |
| 3 | 0.05 ms | 22.21 ms | 22.16 ms |
| 4 | 0.12 ms | 15.77 ms | 15.65 ms |
| 5 | 0.13 ms | 21.47 ms | 21.34 ms |
| 6 | 0.13 ms | 15.43 ms | 15.30 ms |
| 7 | 0.04 ms | 12.61 ms | 12.58 ms |
| 8 | 0.16 ms | 20.03 ms | 19.88 ms |
| 9 | 0.06 ms | 20.39 ms | 20.33 ms |

Difference range: 11.13 ms to 22.16 ms. A difference that is negative, or far outside the other rows, means the delay was not charged where expected.
