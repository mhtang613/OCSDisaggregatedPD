#!/usr/bin/env python3
"""Expand a phase into runs, generate what each needs, and run them through
the pd-ocs-experiment runner.

    python experiments/sweep.py --list                 # every phase, run counts
    python experiments/sweep.py p0                     # run phase 0
    python experiments/sweep.py p1 --jobs 4            # 4 simulations in parallel
    python experiments/sweep.py p1 --dry-run           # print the sessions, run nothing
    python experiments/sweep.py p2 --only '8p8d'       # substring filter on session names

Sessions are results/<phase>_<fabric>_<P>p<D>d_<size>_<load>[_r<ms>][_ports<n>][_<policy>][_circuit]; a
session whose meta.json records exit code 0 is skipped, so a sweep can be
resumed. Configs and workloads go under experiments/generated/ and are reused
across runs that share them. Figures are off by default (--figures turns them
on); experiments/aggregate.py draws the cross-run plots instead.

Phase definitions are in PHASES below. Load levels are requests/s per prefill
instance and differ by size: a large prompt takes ~10x the prefill time of a
medium one, so the same rate would saturate prefill rather than the fabric.

OCS runs carry a port policy. ``--policy wait`` (the default for new runs) is
the non-preemptive controller; ``--policy greedy`` is the original one, which
phase 1 was run with. Sessions with no policy suffix in their name are greedy.

``--routing CIRCUIT`` (default LOAD) makes the OCS runs choose the decode
instance by fabric cost within a load tolerance (the scheduler/switch
co-design); it adds a ``_circuit`` suffix. EPS and shadow runs always use LOAD,
since CIRCUIT degenerates to it without per-pair fabric state.
"""
import argparse
import itertools
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
GEN = os.path.join(HERE, "generated")
RUNNER = os.path.join(ROOT, ".claude", "skills", "pd-ocs-experiment", "scripts", "run_experiment.py")

FABRIC_BW = 50.0          # GiB/s, OCS circuit and EPS link alike
DURATION = 2.0            # seconds of arrivals per workload
LOADS = {                 # req/s per prefill instance, by size tier
    "small": {"low": 5, "mid": 15, "high": 40},
    "medium": {"low": 5, "mid": 15, "high": 40},
    "large": {"low": 2, "mid": 5, "high": 10},
}
RECONFIG_MS = list(range(10, 101, 10))
TOPOLOGIES = [(1, 1), (2, 2), (4, 4), (8, 8), (16, 16), (2, 4), (4, 2), (4, 8), (8, 4)]
# Imbalanced prefill:decode ratios 2:1, 3:1, 1:2, 1:3 at the base scale and 4x.
RATIO_TOPOLOGIES = [(2, 1), (3, 1), (1, 2), (1, 3), (8, 4), (12, 4), (4, 8), (4, 12)]
RATIO_RECONFIG_MS = [10, 20, 50, 100]
MODEL_FLAG = {"ocs": "ocs", "eps": "shared", "shadow": "shadow"}


def runs(fabrics, topos, sizes, loads, reconfigs):
    out = []
    for fab, (p, d), size, load in itertools.product(fabrics, topos, sizes, loads):
        for r in (reconfigs if fab == "ocs" else [None]):
            out.append(dict(fabric=fab, prefill=p, decode=d, size=size, load=load, reconfig=r))
    return out


def with_policy(rs, policy, routing="LOAD"):
    """Stamp the OCS port policy and routing on every OCS run; non-OCS runs have none."""
    return [dict(r, policy=(policy if r["fabric"] == "ocs" else None),
                 routing=(routing if r["fabric"] == "ocs" else "LOAD")) for r in rs]


PHASES = {
    "p0": ("sanity: 2+2 medium mid, OCS 10/100 ms, EPS, shadow, and 1+1 OCS extremes",
           runs(["ocs"], [(2, 2), (1, 1)], ["medium"], ["mid"], [10, 100])
           + runs(["eps", "shadow"], [(2, 2)], ["medium"], ["mid"], [])),
    "p1": ("reconfiguration x load at 2+2 and 8+8, medium size",
           runs(["ocs", "eps", "shadow"], [(2, 2), (8, 8)], ["medium"], ["low", "mid", "high"], RECONFIG_MS)),
    "p2": ("scale: every topology x load, medium size, OCS at 20/50 ms",
           runs(["ocs", "eps", "shadow"], TOPOLOGIES, ["medium"], ["low", "mid", "high"], [20, 50])),
    "p3": ("request size x load at 4+4, OCS at 20/50 ms",
           runs(["ocs", "eps", "shadow"], [(4, 4)], ["small", "medium", "large"], ["low", "mid", "high"], [20, 50])),
    "p4": ("ports: 4+4 and 8+8 at 20 ms with 1, 2 and far-side ports",
           [dict(r, ports=ports) for r in runs(["ocs"], [(4, 4), (8, 8)], ["medium"], ["mid", "high"], [20])
            for ports in (1, 2, "far")]),
    "p5": ("imbalanced ratios 2:1, 3:1, 1:2, 1:3 at base and 4x scale x load, medium, OCS at 10/20/50/100 ms",
           runs(["ocs", "eps", "shadow"], RATIO_TOPOLOGIES, ["medium"], ["low", "mid", "high"], RATIO_RECONFIG_MS)),
    "p6": ("phase 1 at the other symmetric scales: 4+4 and 16+16 x mid/high, medium, OCS at 10/20/50/100 ms, EPS",
           runs(["ocs", "eps"], [(4, 4), (16, 16)], ["medium"], ["mid", "high"], RATIO_RECONFIG_MS)),
    "full": ("the whole grid (972 runs)",
             runs(["ocs", "eps", "shadow"], TOPOLOGIES, ["small", "medium", "large"],
                  ["low", "mid", "high"], RECONFIG_MS)),
}


def session_name(phase, r):
    name = f"{phase}_{r['fabric']}_{r['prefill']}p{r['decode']}d_{r['size']}_{r['load']}"
    if r["fabric"] == "ocs":
        name += f"_r{int(r['reconfig']):03d}"
    ports = resolve_ports(r)
    if ports != 1:
        name += f"_ports{ports}"
    if r.get("policy") not in (None, "greedy"):
        name += f"_{r['policy']}"
    if r.get("routing") == "CIRCUIT":
        name += "_circuit"
    return name


def resolve_ports(r):
    ports = r.get("ports", 1)
    if ports == "far":
        # Enough ports on every instance for a standing circuit to each
        # instance on the other side, so reconfiguration happens only once.
        ports = max(r["prefill"], r["decode"])
    return int(ports)


def ensure_config(r):
    ports = resolve_ports(r)
    reconfig = r["reconfig"] if r["fabric"] == "ocs" else 20
    policy = r.get("policy") or "greedy"
    suffix = "" if policy == "greedy" else f"_{policy}"
    path = os.path.join(GEN, "configs", f"{r['prefill']}p{r['decode']}d_r{int(reconfig):03d}_ports{ports}{suffix}.json")
    if not os.path.exists(path):
        subprocess.check_call([sys.executable, os.path.join(HERE, "gen_cluster.py"),
                               "--prefill", str(r["prefill"]), "--decode", str(r["decode"]),
                               "--reconfig-ms", str(reconfig), "--fabric-bw", str(FABRIC_BW),
                               "--ports", str(ports), "--policy", policy, "--out", path],
                              stdout=subprocess.DEVNULL)
    return path


def ensure_workload(r):
    rate = LOADS[r["size"]][r["load"]]
    path = os.path.join(GEN, "workloads", f"{r['size']}_{r['load']}_{r['prefill']}p.jsonl")
    if not os.path.exists(path):
        subprocess.check_call([sys.executable, os.path.join(HERE, "gen_workload.py"),
                               "--size", r["size"], "--rate", str(rate), "--prefill", str(r["prefill"]),
                               "--duration", str(DURATION), "--out", path], stdout=subprocess.DEVNULL)
    with open(path) as f:
        n = sum(1 for _ in f)
    return path, n


def done(session):
    meta = os.path.join(ROOT, "results", session, "meta.json")
    if not os.path.exists(meta):
        return False
    return json.load(open(meta)).get("exit_code") == 0


def launch(phase, r, figures, container, force=False):
    session = session_name(phase, r)
    cfg = os.path.relpath(ensure_config(r), ROOT)
    wl, n = ensure_workload(r)
    wl = os.path.relpath(wl, ROOT)
    cmd = [sys.executable, RUNNER, "--session", session, "--container", container,
           "--label", f"{phase}: {PHASES[phase][0]}"]
    if not figures:
        cmd.append("--no-figures")
    # A folder left by a failed or killed run is overwritten; only a completed
    # session (exit code 0 in meta.json) is protected, and done() already
    # filtered those out unless --force was given.
    if force or os.path.exists(os.path.join(ROOT, "results", session)):
        cmd.append("--force")
    cmd += ["--", "--cluster-config", cfg, "--block-size", "16",
            "--pd-transfer-model", MODEL_FLAG[r["fabric"]], "--dataset", wl, "--num-reqs", str(n),
            "--request-routing-policy", r.get("routing") or "LOAD"]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
    return session, proc.returncode, tail


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phase", nargs="?", choices=sorted(PHASES))
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="", help="substring a session name must contain")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--figures", action="store_true", help="also draw per-session figures")
    ap.add_argument("--container", default="servingsim_docker")
    ap.add_argument("--force", action="store_true", help="re-run sessions that already completed")
    ap.add_argument("--policy", choices=["greedy", "wait"], default="wait",
                    help="OCS port policy for this sweep (default wait; phase 1 was greedy)")
    ap.add_argument("--routing", choices=["LOAD", "CIRCUIT"], default="LOAD",
                    help="decode routing for OCS runs: LOAD or the circuit-aware CIRCUIT (adds _circuit)")
    a = ap.parse_args()

    if a.list or not a.phase:
        for k, (desc, rs) in PHASES.items():
            print(f"{k:5s} {len(rs):4d} runs  {desc}")
        return

    desc, rs = PHASES[a.phase]
    rs = with_policy(rs, a.policy, a.routing)
    todo = []
    for r in rs:
        s = session_name(a.phase, r)
        if a.only and a.only not in s:
            continue
        if done(s) and not a.force:
            continue
        todo.append(r)
    print(f"{a.phase}: {desc}\n{len(rs)} runs in phase, {len(todo)} to run")
    if a.dry_run:
        for r in todo:
            print("  " + session_name(a.phase, r))
        return

    # Generate every config and workload before the pool starts. Workers share
    # these files, and a worker that counted the lines of a workload another
    # worker was still writing launched its run with a truncated --num-reqs.
    for r in todo:
        ensure_config(r)
        ensure_workload(r)

    failed = []
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        futs = {ex.submit(launch, a.phase, r, a.figures, a.container, a.force): r for r in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            session, rc, tail = fut.result()
            status = "ok" if rc == 0 else f"FAILED ({rc})"
            print(f"[{i}/{len(todo)}] {session}: {status}")
            if rc != 0:
                failed.append(session)
                for line in tail:
                    print("      " + line)
    print(f"done: {len(todo) - len(failed)} ok, {len(failed)} failed")
    if failed:
        print("failed sessions:\n  " + "\n  ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
