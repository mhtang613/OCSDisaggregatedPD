#!/bin/bash
# Reproduces the 2-prefill + 2-decode OCS example. Run from the repo root
# inside the simulator container (docker exec -it servingsim_docker bash),
# or from the host via the docker exec line below.
#
# Host:
#   docker exec servingsim_docker bash -c "cd /app/LLMServingSim && ./results/2026-10-21_pd_ocs_2p2d_example/run.sh"
set -euo pipefail
cd "$(dirname "$0")/../.."
python -m serving \
    --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
    --block-size 16 --pd-transfer-model ocs \
    --dataset workloads/example_trace.jsonl --num-reqs 10 \
    --output outputs/example_pd_ocs_run.csv
