# Run summary: 2026-10-21_pd_ocs_2p2d_example

## Command

```bash
python -m serving --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json --block-size 16 --pd-transfer-model ocs --dataset workloads/example_trace.jsonl --num-reqs 10 --output outputs/example_pd_ocs_run.csv
```

Exit code: 0

## Terminal summary

| Metric | Value |
|---|---|
| Total requests | 10 |
| Total clocks (ns) | 1655233792 |
| Total input tokens | 120 |
| Total generated tokens | 581 |
| Request throughput (req/s) | 6.04 |
| Average generation throughput (tok/s) | 351.01 |

### P/D KV transfer block

```text
P/D transfer model: ocs
Transfers: 10, total KV shipped: 15.0 MiB
Fabric wait (ns)   mean 10963582  max 48842628
Transfer time (ns) mean 31297  max 55711
Handoff delay (ns) mean 10994879  max 48881249
Circuit reconfigurations: 6, reused circuits: 6
Reconfiguration latency 20000000 ns, circuit 50 GiB/s + 2000 ns, 1 port(s) per instance, proactive setup
```

## Per-request results

Source: `example_pd_ocs_run.csv`

| Req | Instance | In | Out | TTFT | TPOT | Latency | First ITL |
|---|---|---|---|---|---|---|---|
| 0 | 2 | 10 | 70 | 11.18 ms | 11.22 ms | 785.57 ms | 20.09 ms |
| 1 | 3 | 22 | 104 | 11.74 ms | 11.15 ms | 1160.63 ms | 19.44 ms |
| 2 | 2 | 16 | 69 | 11.20 ms | 11.22 ms | 774.25 ms | 20.21 ms |
| 3 | 3 | 4 | 12 | 10.98 ms | 11.85 ms | 141.38 ms | 19.23 ms |
| 4 | 2 | 13 | 96 | 11.21 ms | 11.12 ms | 1067.36 ms | 12.55 ms |
| 5 | 3 | 15 | 63 | 11.20 ms | 11.71 ms | 737.43 ms | 52.11 ms |
| 6 | 3 | 15 | 84 | 11.22 ms | 11.76 ms | 987.27 ms | 68.18 ms |
| 7 | 2 | 2 | 9 | 11.12 ms | 12.22 ms | 108.87 ms | 20.48 ms |
| 8 | 3 | 18 | 58 | 11.75 ms | 11.19 ms | 649.68 ms | 17.53 ms |
| 9 | 2 | 5 | 26 | 11.04 ms | 11.32 ms | 294.09 ms | 17.03 ms |

## KV transfers

Source: `example_pd_ocs_run_pd_transfer.csv`

| Req | Pair (P to D) | KV bytes | Prefill done | Circuit ready | Fabric wait | Transfer | Handoff delay | Reconfigured |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 to 2 | 1310720 | 58.11 ms | 66.93 ms | 8.82 ms | 26.4 us | 8.84 ms | 1 |
| 1 | 1 to 3 | 2883584 | 359.68 ms | 367.95 ms | 8.28 ms | 55.7 us | 8.33 ms | 1 |
| 2 | 0 to 2 | 2097152 | 490.81 ms | 479.61 ms | 0.00 ms | 41.1 us | 0.04 ms | 0 |
| 3 | 1 to 3 | 524288 | 581.89 ms | 570.94 ms | 0.00 ms | 11.8 us | 0.01 ms | 0 |
| 4 | 0 to 2 | 1703936 | 599.08 ms | 587.89 ms | 0.00 ms | 33.7 us | 0.03 ms | 0 |
| 5 | 1 to 3 | 1966080 | 616.03 ms | 650.84 ms | 34.81 ms | 38.6 us | 34.85 ms | 1 |
| 6 | 0 to 3 | 1966080 | 622.03 ms | 670.88 ms | 48.84 ms | 38.6 us | 48.88 ms | 1 |
| 7 | 1 to 2 | 262144 | 823.05 ms | 831.94 ms | 8.89 ms | 6.9 us | 8.89 ms | 1 |
| 8 | 0 to 3 | 2359296 | 915.59 ms | 903.87 ms | 0.00 ms | 45.9 us | 0.05 ms | 0 |
| 9 | 1 to 2 | 655360 | 1038.01 ms | 1027.00 ms | 0.00 ms | 14.2 us | 0.01 ms | 0 |

### Consistency check: handoff delay vs first inter-token interval

The handoff delay should appear exactly once, as an inflated first ITL on the decode side. 
The difference column should be a normal first decode step (roughly constant across requests).

| Req | Handoff delay | First ITL | Difference |
|---|---|---|---|
| 0 | 8.84 ms | 20.09 ms | 11.25 ms |
| 1 | 8.33 ms | 19.44 ms | 11.10 ms |
| 2 | 0.04 ms | 20.21 ms | 20.17 ms |
| 3 | 0.01 ms | 19.23 ms | 19.22 ms |
| 4 | 0.03 ms | 12.55 ms | 12.52 ms |
| 5 | 34.85 ms | 52.11 ms | 17.26 ms |
| 6 | 48.88 ms | 68.18 ms | 19.30 ms |
| 7 | 8.89 ms | 20.48 ms | 11.59 ms |
| 8 | 0.05 ms | 17.53 ms | 17.48 ms |
| 9 | 0.01 ms | 17.03 ms | 17.01 ms |

Difference range: 11.10 ms to 20.17 ms. A difference that is negative, or far outside the other rows, means the delay was not charged where expected.
