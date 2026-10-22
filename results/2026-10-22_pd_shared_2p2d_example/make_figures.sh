#!/bin/bash
# Regenerate this session's figures/ with the shared skill script. Run from
# the repo root inside the simulator container (matplotlib lives there):
#   python .claude/skills/pd-ocs-experiment/scripts/make_figures.py <this folder>
set -euo pipefail
cd "$(dirname "$0")/../.."
python .claude/skills/pd-ocs-experiment/scripts/make_figures.py "results/$(basename "$(dirname "$0")")" "$@"
