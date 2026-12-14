#!/usr/bin/env python3
"""Two focused comparisons from a phase table, high load only:

    python plot_high_load.py [p1]          # phase name, default p1

    out/<phase>_high_circuit_vs_eps.png     OCS wait+circuit against EPS
    out/<phase>_high_circuit_vs_greedy.png  OCS wait+circuit against the original greedy controller

One panel per metric, one colour per topology, x = reconfiguration latency.
"""
import csv
import os
import statistics as st
import sys

from aggregate import GRID, INK, INK2, OUT, PALETTE, SURFACE, _plt, _style

METRICS = [("handoff_mean", "mean handoff delay (ms)"), ("tpot_p99", "p99 TPOT (ms)"),
           ("latency_p99", "p99 latency (ms)"), ("reconfigs", "reconfigurations per run")]


def load(phase="p1", load_level="high"):
    with open(os.path.join(OUT, f"{phase}.csv")) as f:
        rows = [r for r in csv.DictReader(f) if r["load"] == load_level]
    for r in rows:
        for k in ("reconfig_ms", "handoff_mean", "tpot_p99", "latency_p99", "reconfigs"):
            r[k] = float(r[k]) if r[k] else None
    return rows


def series(rows, fabric, policy=None, routing=None):
    return [r for r in rows if r["fabric"] == fabric
            and (policy is None or r["policy"] == policy)
            and (routing is None or r["routing"] == routing)]


def figure(rows, a, b, a_label, b_label, title, fname, logy=False):
    plt = _plt()
    topos = sorted({r["topology"] for r in rows})
    fig, axes = plt.subplots(1, len(METRICS), figsize=(4.4 * len(METRICS), 3.6), facecolor=SURFACE)
    for ax, (metric, ylabel) in zip(axes, METRICS):
        for ci, topo in enumerate(topos):
            col = PALETTE[ci % len(PALETTE)]
            pts = sorted((r["reconfig_ms"], r[metric]) for r in a if r["topology"] == topo)
            ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="s", ms=4, lw=1.8, color=col,
                    label=f"{a_label}, {topo}", zorder=3)
            bt = [r for r in b if r["topology"] == topo]
            if bt and bt[0]["reconfig_ms"] is not None:
                pts = sorted((r["reconfig_ms"], r[metric]) for r in bt)
                ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="o", ms=4, lw=1.4, ls="--", color=col,
                        label=f"{b_label}, {topo}", zorder=3)
            elif bt:
                ax.axhline(st.mean(r[metric] for r in bt), ls="--", lw=1.5, color=col, zorder=2,
                           label=f"{b_label}, {topo}")
        _style(ax, "reconfiguration latency (ms)", ylabel, ylabel)
        if logy and metric != "reconfigs":
            ax.set_yscale("log")
        else:
            ax.set_ylim(bottom=0)
    axes[-1].legend(fontsize=7, frameon=False, loc="upper left", bbox_to_anchor=(1.02, 1))
    fig.suptitle(title, fontsize=10, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    path = os.path.join(OUT, fname)
    fig.savefig(path, dpi=160, facecolor=SURFACE, bbox_inches="tight")
    plt.close(fig)
    print(path)


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "p1"
    rows = load(phase)
    circuit = series(rows, "ocs", "wait", "CIRCUIT")
    eps = series(rows, "eps")
    greedy = series(rows, "ocs", "greedy", "LOAD")
    figure(rows, circuit, eps, "OCS wait+circuit", "EPS",
           f"{phase}, high load (40 req/s per prefill instance): OCS wait+circuit (solid) vs EPS (dashed)",
           f"{phase}_high_circuit_vs_eps.png")
    figure(rows, circuit, greedy, "OCS wait+circuit", "OCS greedy",
           f"{phase}, high load: OCS wait+circuit (solid) vs OCS greedy (dashed), log y",
           f"{phase}_high_circuit_vs_greedy.png", logy=True)


if __name__ == "__main__":
    main()
