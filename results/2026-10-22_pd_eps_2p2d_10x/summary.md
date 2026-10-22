# Run summary: 2026-10-22_pd_eps_2p2d_10x

## Command

```bash
python -m serving --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json --block-size 16 --pd-transfer-model shared --dataset workloads/example_trace_10x.jsonl --num-reqs 10 --output outputs/2026-10-22_pd_eps_2p2d_10x.csv
```

Exit code: 0

## Terminal summary

| Metric | Value |
|---|---|
| Total requests | 10 |
| Total clocks (ns) | 12138582990 |
| Total input tokens | 1200 |
| Total generated tokens | 5900 |
| Request throughput (req/s) | 0.82 |
| Average generation throughput (tok/s) | 486.05 |

### P/D KV transfer block

```text
P/D transfer model: shared
Transfers: 10, total KV shipped: 150.0 MiB
Fabric wait (ns)   mean 0  max 0
Transfer time (ns) mean 935527  max 1698467
Handoff delay (ns) mean 935527  max 1698467
Shared links: 1 x 16 GiB/s + 20000 ns
```

## Per-request results

Source: `2026-10-22_pd_eps_2p2d_10x.csv`

| Req | Instance | In | Out | TTFT | TPOT | Latency | First ITL |
|---|---|---|---|---|---|---|---|
| 0 | 2 | 100 | 700 | 12.47 ms | 11.25 ms | 7874.31 ms | 12.14 ms |
| 1 | 3 | 220 | 1040 | 15.42 ms | 11.33 ms | 11790.64 ms | 12.96 ms |
| 2 | 2 | 160 | 690 | 14.26 ms | 11.28 ms | 7784.43 ms | 23.63 ms |
| 3 | 3 | 40 | 120 | 11.97 ms | 11.31 ms | 1357.83 ms | 18.37 ms |
| 4 | 2 | 130 | 960 | 13.42 ms | 11.28 ms | 10831.08 ms | 17.61 ms |
| 5 | 3 | 150 | 630 | 14.24 ms | 11.30 ms | 7123.19 ms | 15.85 ms |
| 6 | 3 | 150 | 840 | 14.23 ms | 11.35 ms | 9533.09 ms | 21.00 ms |
| 7 | 2 | 20 | 90 | 11.84 ms | 11.29 ms | 1016.38 ms | 17.89 ms |
| 8 | 3 | 180 | 580 | 14.19 ms | 11.31 ms | 6563.30 ms | 17.96 ms |
| 9 | 2 | 50 | 260 | 12.01 ms | 11.23 ms | 2921.49 ms | 14.13 ms |

## KV transfers

Source: `2026-10-22_pd_eps_2p2d_10x_pd_transfer.csv`

| Req | Pair (P to D) | KV bytes | Prefill done | Circuit ready | Fabric wait | Transfer | Handoff delay | Reconfigured |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 to 2 | 13107200 | 59.39 ms | 59.39 ms | 0.00 ms | 782.9 us | 0.78 ms | 0 |
| 1 | 1 to 3 | 28835840 | 363.36 ms | 363.36 ms | 0.00 ms | 1698.5 us | 1.70 ms | 0 |
| 2 | 0 to 2 | 20971520 | 493.88 ms | 493.88 ms | 0.00 ms | 1240.7 us | 1.24 ms | 0 |
| 3 | 1 to 3 | 5242880 | 582.88 ms | 582.88 ms | 0.00 ms | 325.2 us | 0.33 ms | 0 |
| 4 | 0 to 2 | 17039360 | 601.29 ms | 601.29 ms | 0.00 ms | 1011.8 us | 1.01 ms | 0 |
| 5 | 1 to 3 | 19660800 | 619.07 ms | 619.07 ms | 0.00 ms | 1164.4 us | 1.16 ms | 0 |
| 6 | 0 to 3 | 19660800 | 625.05 ms | 625.05 ms | 0.00 ms | 1164.4 us | 1.16 ms | 0 |
| 7 | 1 to 2 | 2621440 | 823.78 ms | 823.78 ms | 0.00 ms | 172.6 us | 0.17 ms | 0 |
| 8 | 0 to 3 | 23592960 | 918.04 ms | 918.04 ms | 0.00 ms | 1393.3 us | 1.39 ms | 0 |
| 9 | 1 to 2 | 6553600 | 1038.98 ms | 1038.98 ms | 0.00 ms | 401.5 us | 0.40 ms | 0 |

### Consistency check: handoff delay vs first inter-token interval

The handoff delay should appear exactly once, as an inflated first ITL on the decode side. 
The difference column should be a normal first decode step (roughly constant across requests).

| Req | Handoff delay | First ITL | Difference |
|---|---|---|---|
| 0 | 0.78 ms | 12.14 ms | 11.36 ms |
| 1 | 1.70 ms | 12.96 ms | 11.26 ms |
| 2 | 1.24 ms | 23.63 ms | 22.39 ms |
| 3 | 0.33 ms | 18.37 ms | 18.04 ms |
| 4 | 1.01 ms | 17.61 ms | 16.60 ms |
| 5 | 1.16 ms | 15.85 ms | 14.69 ms |
| 6 | 1.16 ms | 21.00 ms | 19.84 ms |
| 7 | 0.17 ms | 17.89 ms | 17.72 ms |
| 8 | 1.39 ms | 17.96 ms | 16.56 ms |
| 9 | 0.40 ms | 14.13 ms | 13.73 ms |

Difference range: 11.26 ms to 22.39 ms. A difference that is negative, or far outside the other rows, means the delay was not charged where expected.
