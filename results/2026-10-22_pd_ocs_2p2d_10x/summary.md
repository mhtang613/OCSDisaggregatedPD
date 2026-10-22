# Run summary: 2026-10-22_pd_ocs_2p2d_10x

## Command

```bash
python -m serving --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json --block-size 16 --pd-transfer-model ocs --dataset workloads/example_trace_10x.jsonl --num-reqs 10 --output outputs/2026-10-22_pd_ocs_2p2d_10x.csv
```

Exit code: 0

## Terminal summary

| Metric | Value |
|---|---|
| Total requests | 10 |
| Total clocks (ns) | 12142466148 |
| Total input tokens | 1200 |
| Total generated tokens | 5900 |
| Request throughput (req/s) | 0.82 |
| Average generation throughput (tok/s) | 485.90 |

### P/D KV transfer block

```text
P/D transfer model: ocs
Transfers: 10, total KV shipped: 150.0 MiB
Fabric wait (ns)   mean 9828233  max 46142936
Transfer time (ns) mean 294969  max 539109
Handoff delay (ns) mean 10123202  max 46511147
Circuit reconfigurations: 6, reused circuits: 6
Reconfiguration latency 20000000 ns, circuit 50 GiB/s + 2000 ns, 1 port(s) per instance, proactive setup
```

## Per-request results

Source: `2026-10-22_pd_ocs_2p2d_10x.csv`

| Req | Instance | In | Out | TTFT | TPOT | Latency | First ITL |
|---|---|---|---|---|---|---|---|
| 0 | 2 | 100 | 700 | 12.47 ms | 11.26 ms | 7881.54 ms | 19.14 ms |
| 1 | 3 | 220 | 1040 | 15.51 ms | 11.34 ms | 11794.53 ms | 16.54 ms |
| 2 | 2 | 160 | 690 | 14.35 ms | 11.27 ms | 7780.23 ms | 19.38 ms |
| 3 | 3 | 40 | 120 | 12.01 ms | 11.34 ms | 1361.81 ms | 21.98 ms |
| 4 | 2 | 130 | 960 | 13.42 ms | 11.28 ms | 10826.88 ms | 13.44 ms |
| 5 | 3 | 150 | 630 | 14.28 ms | 11.36 ms | 7160.99 ms | 53.29 ms |
| 6 | 3 | 150 | 840 | 14.23 ms | 11.39 ms | 9570.94 ms | 58.50 ms |
| 7 | 2 | 20 | 90 | 11.73 ms | 11.37 ms | 1023.44 ms | 24.97 ms |
| 8 | 3 | 180 | 580 | 14.19 ms | 11.32 ms | 6567.08 ms | 21.99 ms |
| 9 | 2 | 50 | 260 | 11.97 ms | 11.26 ms | 2928.61 ms | 21.14 ms |

## KV transfers

Source: `2026-10-22_pd_ocs_2p2d_10x_pd_transfer.csv`

| Req | Pair (P to D) | KV bytes | Prefill done | Circuit ready | Fabric wait | Transfer | Handoff delay | Reconfigured |
|---|---|---|---|---|---|---|---|---|
| 0 | 0 to 2 | 13107200 | 59.39 ms | 66.93 ms | 7.53 ms | 246.1 us | 7.78 ms | 1 |
| 1 | 1 to 3 | 28835840 | 363.45 ms | 368.08 ms | 4.63 ms | 539.1 us | 5.17 ms | 1 |
| 2 | 0 to 2 | 20971520 | 493.96 ms | 479.70 ms | 0.00 ms | 392.6 us | 0.39 ms | 0 |
| 3 | 1 to 3 | 5242880 | 582.92 ms | 570.98 ms | 0.00 ms | 99.7 us | 0.10 ms | 0 |
| 4 | 0 to 2 | 17039360 | 601.29 ms | 587.88 ms | 0.00 ms | 319.4 us | 0.32 ms | 0 |
| 5 | 1 to 3 | 19660800 | 619.11 ms | 650.81 ms | 31.70 ms | 368.2 us | 32.07 ms | 1 |
| 6 | 0 to 3 | 19660800 | 625.04 ms | 671.18 ms | 46.14 ms | 368.2 us | 46.51 ms | 1 |
| 7 | 1 to 2 | 2621440 | 823.67 ms | 831.95 ms | 8.28 ms | 50.8 us | 8.33 ms | 1 |
| 8 | 0 to 3 | 23592960 | 918.04 ms | 903.85 ms | 0.00 ms | 441.5 us | 0.44 ms | 0 |
| 9 | 1 to 2 | 6553600 | 1038.94 ms | 1026.99 ms | 0.00 ms | 124.1 us | 0.12 ms | 0 |

### Consistency check: handoff delay vs first inter-token interval

The handoff delay should appear exactly once, as an inflated first ITL on the decode side. 
The difference column should be a normal first decode step (roughly constant across requests).

| Req | Handoff delay | First ITL | Difference |
|---|---|---|---|
| 0 | 7.78 ms | 19.14 ms | 11.36 ms |
| 1 | 5.17 ms | 16.54 ms | 11.37 ms |
| 2 | 0.39 ms | 19.38 ms | 18.99 ms |
| 3 | 0.10 ms | 21.98 ms | 21.88 ms |
| 4 | 0.32 ms | 13.44 ms | 13.12 ms |
| 5 | 32.07 ms | 53.29 ms | 21.22 ms |
| 6 | 46.51 ms | 58.50 ms | 11.99 ms |
| 7 | 8.33 ms | 24.97 ms | 16.65 ms |
| 8 | 0.44 ms | 21.99 ms | 21.55 ms |
| 9 | 0.12 ms | 21.14 ms | 21.02 ms |

Difference range: 11.36 ms to 21.88 ms. A difference that is negative, or far outside the other rows, means the delay was not charged where expected.
