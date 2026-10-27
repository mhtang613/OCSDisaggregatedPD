#!/usr/bin/env python3
"""Write a cluster config with P prefill and D decode instances and a
pd_transfer block in which the OCS circuit and the EPS link have the same
bandwidth, so an OCS-vs-EPS comparison isolates reconfiguration and
contention from bandwidth.

    python experiments/gen_cluster.py --prefill 4 --decode 4 --reconfig-ms 20 \
        --out experiments/generated/configs/4p4d_r020.json

Every instance is the same model/hardware/TP (defaults: Llama-3.1-8B on the
RTXPRO6000 profile at TP=1, the only combination with a bundled profile that
also has a recorded P/D baseline). The ASTRA-Sim topology link keeps the
example config's values; it only carries the shadow-model sends and the
intra-instance collectives, neither of which exists at TP=1.
"""
import argparse
import json
import os


def build(prefill, decode, reconfig_ms, fabric_bw, ports=1, setup="proactive", links=1, policy="greedy",
          circuit_latency_ns=2000, link_latency_ns=20000, model="meta-llama/Llama-3.1-8B",
          hardware="RTXPRO6000", tp=1, mem_size=96, mem_bw=1597):
    inst = lambda role: {
        "model_name": model,
        "hardware": hardware,
        "npu_mem": {"mem_size": mem_size, "mem_bw": mem_bw, "mem_latency": 0},
        "pd_type": role,
        "tp_size": tp,
    }
    return {
        "num_nodes": 1,
        "link_bw": 16,
        "link_latency": 20000,
        "pd_transfer": {
            "reconfig_latency_ns": int(round(reconfig_ms * 1e6)),
            "circuit_bw": fabric_bw,
            "circuit_latency_ns": circuit_latency_ns,
            "ports": ports,
            "setup": setup,
            "policy": policy,
            "link_bw": fabric_bw,
            "link_latency_ns": link_latency_ns,
            "links": links,
        },
        "nodes": [{
            "num_instances": prefill + decode,
            "cpu_mem": {"mem_size": 512, "mem_bw": 256, "mem_latency": 0},
            "instances": [inst("prefill") for _ in range(prefill)] + [inst("decode") for _ in range(decode)],
        }],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prefill", type=int, required=True)
    ap.add_argument("--decode", type=int, required=True)
    ap.add_argument("--reconfig-ms", type=float, default=20.0, help="OCS reconfiguration latency")
    ap.add_argument("--fabric-bw", type=float, default=50.0, help="GiB/s for both the OCS circuit and the EPS link")
    ap.add_argument("--ports", type=int, default=1)
    ap.add_argument("--setup", choices=["proactive", "reactive"], default="proactive")
    ap.add_argument("--links", type=int, default=1, help="EPS FIFO links")
    ap.add_argument("--policy", choices=["greedy", "wait"], default="greedy",
                    help="OCS port policy: greedy displaces circuits with pending transfers; wait does not")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = build(a.prefill, a.decode, a.reconfig_ms, a.fabric_bw, a.ports, a.setup, a.links, a.policy)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    print(a.out)


if __name__ == "__main__":
    main()
