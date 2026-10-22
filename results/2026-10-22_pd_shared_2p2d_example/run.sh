#!/bin/bash
# Exact command for this session. Run from the repo root inside the
# simulator container, or on the host via:
#   docker exec servingsim_docker bash -c "cd /app/LLMServingSim && ./results/2026-10-22_pd_shared_2p2d_example/run.sh"
set -euo pipefail
cd "$(dirname "$0")/../.."
python -m serving \
    --cluster-config \
    configs/cluster/single_node_multi_pd_ocs_instance.json \
    --block-size \
    16 \
    --pd-transfer-model \
    shared \
    --dataset \
    workloads/example_trace.jsonl \
    --num-reqs \
    10 \
    --output \
    outputs/2026-10-22_pd_shared_2p2d_example.csv
