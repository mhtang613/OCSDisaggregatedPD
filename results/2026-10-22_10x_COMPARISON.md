# Comparison: fabric model x request size, 2 prefill + 2 decode

Same cluster (`configs/cluster/single_node_multi_pd_ocs_instance.json`), same
arrival times, 10 requests. Base workload is `workloads/example_trace.jsonl`;
10x multiplies every prompt and output length by 10. All figures from each
session's `summary.md`; TTFT, TPOT, latency and first ITL are means over the
10 requests, in milliseconds.

| Session | Fabric | Size | KV shipped | Handoff delay mean / max | Reconfigs | TTFT | First ITL mean / max | TPOT | Latency mean / max |
|---|---|---|---|---|---|---|---|---|---|
| `2026-10-22_pd_shadow_2p2d_example` | shadow (original) | 1x | n/a | 0 / 0 | n/a | 11.28 | 16.94 / 22.24 | 11.31 | 661.6 / 1156.3 |
| `2026-10-22_pd_shared_2p2d_example` | EPS (1 x 16 GiB/s FIFO) | 1x | 15.0 MiB | 0.11 / 0.19 | n/a | 11.26 | 16.35 / 22.21 | 11.28 | 660.3 / 1152.1 |
| `2026-10-21_pd_ocs_2p2d_example` | OCS (20 ms, 50 GiB/s, 1 port) | 1x | 15.0 MiB | 10.99 / 48.88 | 6 | 11.26 | 26.68 / 68.18 | 11.48 | 670.7 / 1160.6 |
| `2026-10-22_pd_shadow_2p2d_10x` | shadow (original) | 10x | n/a | 0 / 0 | n/a | 13.39 | 14.71 / 21.09 | 11.34 | 6712.8 / 11766.8 |
| `2026-10-22_pd_eps_2p2d_10x` | EPS (1 x 16 GiB/s FIFO) | 10x | 150.0 MiB | 0.94 / 1.70 | n/a | 13.41 | 17.15 / 23.63 | 11.29 | 6679.6 / 11790.6 |
| `2026-10-22_pd_ocs_2p2d_10x` | OCS (20 ms, 50 GiB/s, 1 port) | 10x | 150.0 MiB | 10.12 / 46.51 | 6 | 13.42 | 27.04 / 58.50 | 11.32 | 6689.6 / 11794.5 |

What the table says:

- **Request size moved the transfer cost by 10x and the OCS cost by nothing.**
  OCS handoff delay is 10 to 11 ms mean at both sizes because it is set by the
  20 ms reconfiguration and the single-port collision, not by bytes. The EPS
  delay did scale (0.11 to 0.94 ms mean) and is still an order of magnitude
  below the OCS at 3x lower bandwidth.
- **TTFT is identical across fabrics at each size**, as designed: the prefill
  instance produces the first token. The fabric lands in the first ITL, which
  the OCS inflates by about 10 ms on average and up to 47 to 68 ms.
- **End-to-end latency barely sees it.** On 1x the OCS adds about 1.4% to mean
  latency; on 10x, where decode runs for seconds, about 0.2%. Latency
  differences between shadow and EPS are batching noise from the changed
  handoff timing, not transfer cost.
- **The EPS never queued at this load.** Its advantage is therefore the
  absence of setup, and nothing in these runs exercises its weakness. To find
  the regime your proposal targets, raise the arrival rate until shared-link
  queueing delay exceeds the reconfiguration time, or lower `pd_transfer.link_bw`,
  and sweep `reconfig_latency_ns` and `ports` on the OCS side.

Reproduce any row with its session's `run.sh`; regenerate figures with its
`make_figures.sh`.
