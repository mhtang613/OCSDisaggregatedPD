#!/usr/bin/env python3
"""Decode load against the prefill port's circuit for one OCS session.

    python experiments/plot_circuit_timeline.py results/<session> [--out PNG]

Top panel: requests resident on each decode instance over time (per-request
CSV: from KV arrival to completion), with the circuit-aware router's cutoff
(least load + tolerance) as a dashed line. Bottom panel: which decode the
prefill instance's single port is wired to (per-transfer CSV), with each
reconfiguration drawn as a hatched block of its latency and each transfer
as a tick, one lane per prefill instance.
"""
import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from aggregate import GRID, INK, INK2, PALETTE, SURFACE, _plt, _style  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session")
    ap.add_argument("--out")
    ap.add_argument("--tolerance", type=float, default=0.1, help="--circuit-load-tolerance used by the run")
    ap.add_argument("--max-num-seqs", type=int, default=128)
    ap.add_argument("--xmax", type=float, help="clip the time axis at this many ms")
    a = ap.parse_args()
    name = os.path.basename(a.session.rstrip("/"))
    outdir = os.path.join(a.session, "outputs")
    reqs = list(csv.DictReader(open(os.path.join(outdir, name + ".csv"))))
    trs = list(csv.DictReader(open(os.path.join(outdir, name + "_pd_transfer.csv"))))
    cfg = json.load(open(os.path.join(a.session, "cluster_config.json")))
    reconf = cfg["pd_transfer"]["reconfig_latency_ns"] / 1e6
    prefills = sorted({t["prefill instance"] for t in trs}, key=int)
    decodes = sorted({t["decode instance"] for t in trs} | {r["instance id"] for r in reqs
                     if r["instance id"] not in prefills}, key=int)
    arrive = {t["request id"]: float(t["transfer_end"]) / 1e6 for t in trs}
    # resident interval per request on its decode instance
    res = {d: [] for d in decodes}
    for r in reqs:
        rid = r["request id"]
        if rid in arrive and r["instance id"] in res:
            res[r["instance id"]].append((arrive[rid], float(r["end_time"]) / 1e6))
    t_end = max(float(r["end_time"]) for r in reqs) / 1e6
    ts = [i * t_end / 1200 for i in range(1201)]
    load = {d: [sum(1 for s, e in res[d] if s <= t < e) for t in ts] for d in decodes}
    cut = [min(load[d][i] for d in decodes) + a.tolerance * a.max_num_seqs for i in range(len(ts))]

    plt = _plt()
    n_p = len(prefills)
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(11, 4.2 + 0.55 * n_p), sharex=True, facecolor=SURFACE,
                                 gridspec_kw={"height_ratios": [3, 0.55 * n_p + 0.6]})
    col = {d: PALETTE[i % len(PALETTE)] for i, d in enumerate(decodes)}
    for d in decodes:
        ax.step(ts, load[d], where="post", lw=1.6, color=col[d], label=f"decode {d}", zorder=3)
    ax.plot(ts, cut, ls="--", lw=1.2, color=INK2, label=f"least load + tolerance ({a.tolerance * a.max_num_seqs:.1f})", zorder=2)
    _style(ax, "", "requests resident", f"{name}: decode load and the prefill ports' circuits")
    ax.legend(fontsize=7.5, frameon=False, loc="upper left", bbox_to_anchor=(1.01, 1), ncol=1 if len(decodes) <= 8 else 2)

    # bottom: circuit held by each prefill port, from the transfer records
    for li, pf in enumerate(prefills):
        y = n_p - 1 - li
        cur, start, k = None, 0.0, 0
        for t in trs:
            if t["prefill instance"] != pf:
                continue
            d = t["decode instance"]
            ready = float(t["circuit_ready"]) / 1e6
            if t["reconfigured"] == "1":
                if cur is not None:
                    bx.barh(y, ready - reconf - start, left=start, height=0.6, color=col[cur], alpha=0.55, zorder=2)
                bx.barh(y, reconf, left=ready - reconf, height=0.6, color="none", edgecolor=INK, hatch="////",
                        lw=0.8, zorder=3)
                label = f"reconfigure to {d}" if n_p == 1 else f"to {d}"
                bx.annotate(label, (ready - reconf / 2, y + 0.38 + 0.16 * (k % 2)), ha="center",
                            fontsize=7 if n_p == 1 else 6.5, color=INK)
                cur, start, k = d, ready, k + 1
            bx.plot([float(t["transfer_end"]) / 1e6], [y], marker="|", ms=8, color=col[d], zorder=4)
        if cur is not None:
            bx.barh(y, t_end - start, left=start, height=0.6, color=col[cur], alpha=0.55, zorder=2)
    bx.set_yticks([n_p - 1 - i for i in range(n_p)])
    bx.set_yticklabels([f"prefill {pf} port" for pf in prefills])
    bx.set_ylim(-0.6, n_p - 1 + 0.95)
    if a.xmax:
        bx.set_xlim(-0.02 * a.xmax, a.xmax)
    _style(bx, "time (ms)", "", "")
    out = a.out or os.path.join(os.path.dirname(__file__), "out",
                                f"circuit_timeline_{name}{'_zoom' if a.xmax else ''}.png")
    fig.tight_layout()
    fig.savefig(out, dpi=160, facecolor=SURFACE, bbox_inches="tight")
    print(out)


if __name__ == "__main__":
    main()
