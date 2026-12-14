#!/usr/bin/env python3
"""Collect every sweep session under results/ into one table per phase and
draw the cross-run plots.

    python experiments/aggregate.py p1            # table + plots for phase 1
    python experiments/aggregate.py p1 p2 p3      # several phases
    python experiments/aggregate.py --all

Tables go to experiments/out/<phase>.csv and <phase>.md; plots to
experiments/out/<phase>_*.png. Plotting needs matplotlib, so run this inside
the simulator container (or on a host that has it); the tables need only the
standard library.

Per session the metrics are read from the archived CSVs, not from the
terminal log: TTFT, TPOT, latency and first ITL from the per-request CSV
(mean and p99 over requests), handoff delay / fabric wait / reconfiguration
count / zero-wait fraction from the per-transfer CSV (absent for shadow), and
total clocks from summary.md.
"""
import argparse
import csv
import json
import os
import re
import statistics as st
import sys

HERE = os.path.abspath(os.path.dirname(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
RESULTS = os.path.join(ROOT, "results")
OUT = os.path.join(HERE, "out")
MS = 1e6
NAME = re.compile(r"^(?P<phase>p\d|full)_(?P<fabric>ocs|eps|shadow)_(?P<prefill>\d+)p(?P<decode>\d+)d_"
                  r"(?P<size>small|medium|large)_(?P<load>low|mid|high)(?:_r(?P<reconfig>\d+))?"
                  r"(?:_ports(?P<ports>\d+))?(?:_(?P<policy>greedy|wait))?(?P<circuit>_circuit)?$")

# Validated default palette (dataviz skill); fixed order, never cycled.
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"


def p99(xs):
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = max(0, int(round(0.99 * (len(xs) - 1))))
    return xs[k]


def read_session(session):
    d = os.path.join(RESULTS, session)
    meta = json.load(open(os.path.join(d, "meta.json")))
    if meta.get("exit_code") != 0:
        return None
    req_csv = tr_csv = None
    for p in meta.get("archived_outputs", []):
        q = os.path.join(d, "outputs", os.path.basename(p))
        if q.endswith("_pd_transfer.csv"):
            tr_csv = q
        elif q.endswith(".csv"):
            req_csv = q
    reqs = list(csv.DictReader(open(req_csv, newline="")))
    row = {}
    ttft = [int(r["TTFT"]) / MS for r in reqs]
    tpot = [int(r["TPOT"]) / MS for r in reqs if int(r["TPOT"]) > 0]
    lat = [int(r["latency"]) / MS for r in reqs]
    fitl = []
    for r in reqs:
        m = re.match(r"\[(\d+)", r.get("ITL", ""))
        if m:
            fitl.append(int(m.group(1)) / MS)
    row.update(n_requests=len(reqs), ttft_mean=st.mean(ttft), ttft_p99=p99(ttft),
               tpot_mean=st.mean(tpot) if tpot else float("nan"), tpot_p99=p99(tpot),
               latency_mean=st.mean(lat), latency_p99=p99(lat),
               first_itl_mean=st.mean(fitl) if fitl else float("nan"), first_itl_p99=p99(fitl))
    if tr_csv and os.path.exists(tr_csv):
        trs = list(csv.DictReader(open(tr_csv, newline="")))
        delay = [int(t["handoff_delay"]) / MS for t in trs]
        wait = [int(t["fabric_wait"]) / MS for t in trs]
        row.update(transfers=len(trs), kv_mib=sum(int(t["kv_bytes"]) for t in trs) / 2**20,
                   handoff_mean=st.mean(delay), handoff_p99=p99(delay), handoff_max=max(delay),
                   wait_mean=st.mean(wait), zero_wait_frac=sum(1 for w in wait if w == 0) / len(wait),
                   reconfigs=sum(int(t["reconfigured"]) for t in trs),
                   transfer_ms_mean=st.mean(int(t["transfer_time"]) / MS for t in trs))
    else:
        row.update(transfers=0, kv_mib=0.0, handoff_mean=0.0, handoff_p99=0.0, handoff_max=0.0,
                   wait_mean=0.0, zero_wait_frac=1.0, reconfigs=0, transfer_ms_mean=0.0)
    summ = open(os.path.join(d, "summary.md")).read()
    m = re.search(r"\| Total clocks \(ns\) \| (\d+) \|", summ)
    row["total_clocks_s"] = int(m.group(1)) / 1e9 if m else float("nan")
    return row


def collect(phase):
    rows = []
    for name in sorted(os.listdir(RESULTS)):
        m = NAME.match(name)
        if not m or m.group("phase") != phase:
            continue
        if not os.path.exists(os.path.join(RESULTS, name, "meta.json")):
            continue
        metrics = read_session(name)
        if metrics is None:
            continue
        g = m.groupdict()
        row = dict(session=name, fabric=g["fabric"], prefill=int(g["prefill"]), decode=int(g["decode"]),
                   topology=f"{g['prefill']}p{g['decode']}d", size=g["size"], load=g["load"],
                   reconfig_ms=int(g["reconfig"]) if g["reconfig"] else None,
                   ports=int(g["ports"]) if g["ports"] else 1,
                   policy=(g["policy"] or "greedy") if g["fabric"] == "ocs" else "",
                   routing=("CIRCUIT" if g["circuit"] else "LOAD"))
        row.update(metrics)
        rows.append(row)
    return rows


COLS = ["session", "fabric", "topology", "size", "load", "reconfig_ms", "ports", "policy", "routing", "n_requests",
        "ttft_mean", "ttft_p99", "tpot_mean", "tpot_p99", "latency_mean", "latency_p99",
        "first_itl_mean", "first_itl_p99", "handoff_mean", "handoff_p99", "handoff_max",
        "wait_mean", "zero_wait_frac", "reconfigs", "transfer_ms_mean", "kv_mib", "total_clocks_s"]


def write_tables(phase, rows):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"{phase}.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    fmt = lambda v: ("" if v is None else f"{v:.2f}" if isinstance(v, float) else str(v))
    short = ["fabric", "topology", "size", "load", "reconfig_ms", "ports", "policy", "routing", "n_requests", "ttft_mean",
             "first_itl_mean", "first_itl_p99", "tpot_p99", "latency_mean", "latency_p99",
             "handoff_mean", "handoff_max", "zero_wait_frac", "reconfigs"]
    with open(os.path.join(OUT, f"{phase}.md"), "w") as f:
        f.write(f"# {phase}: {len(rows)} sessions\n\nTimes in ms; latency/TPOT/TTFT/first ITL over requests, "
                "handoff over transfers.\n\n| " + " | ".join(short) + " |\n|" + "---|" * len(short) + "\n")
        for r in sorted(rows, key=lambda r: (r["size"], r["topology"], r["load"], r["fabric"], r["policy"], r["routing"], r["reconfig_ms"] or 0, r["ports"])):
            f.write("| " + " | ".join(fmt(r[c]) for c in short) + " |\n")


# ----------------------------------------------------------------------------
# Plots: one figure per (metric), lines are OCS over its x axis, EPS and
# shadow as dashed horizontal references at the same (topology, size, load).

def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _style(ax, xlabel, ylabel, title):
    ax.set_facecolor(SURFACE)
    ax.grid(axis="y", color=GRID, lw=0.8, zorder=0)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.set_xlabel(xlabel, fontsize=9, color=INK2)
    ax.set_ylabel(ylabel, fontsize=9, color=INK2)
    ax.set_title(title, fontsize=10, color=INK, loc="left")


METRICS = [("handoff_mean", "mean handoff delay (ms)"), ("first_itl_p99", "p99 first ITL (ms)"),
           ("tpot_p99", "p99 TPOT (ms)"), ("latency_p99", "p99 latency (ms)")]
LOAD_ORDER = {"low": 0, "mid": 1, "high": 2}
SIZE_ORDER = {"small": 0, "medium": 1, "large": 2}


def plot_vs_x(phase, rows, xkey, xlabel, panel_key, series_key, fname):
    """One panel per panel_key value, one line per series_key value, x = xkey (OCS rows);
    EPS and shadow rows drawn as dashed horizontals matching the series."""
    plt = _plt()
    ocs = [r for r in rows if r["fabric"] == "ocs"]
    if not ocs:
        return
    panels = sorted({r[panel_key] for r in ocs}, key=lambda v: (SIZE_ORDER.get(v, 0), LOAD_ORDER.get(v, 0), str(v)))
    series = sorted({r[series_key] for r in ocs}, key=lambda v: (SIZE_ORDER.get(v, 0), LOAD_ORDER.get(v, 0), str(v)))
    policies = sorted({(r["policy"], r["routing"]) for r in ocs})
    for metric, ylabel in METRICS:
        fig, axes = plt.subplots(1, len(panels), figsize=(4.6 * len(panels), 3.6), squeeze=False,
                                 facecolor=SURFACE)
        for ax, pv in zip(axes[0], panels):
            for ci, sv in enumerate(series):
                col = PALETTE[ci % len(PALETTE)]
                for (pol, rt), (mk, lw) in zip(policies, [("o", 2), ("s", 1.4), ("^", 1.2), ("D", 1.0)]):
                    pts = sorted((r[xkey], r[metric]) for r in ocs
                                 if r[panel_key] == pv and r[series_key] == sv and r["policy"] == pol and r["routing"] == rt)
                    if pts:
                        tag = pol + (" circuit" if rt == "CIRCUIT" else "")
                        lab = f"OCS {tag}, {series_key}={sv}" if len(policies) > 1 else f"OCS, {series_key}={sv}"
                        ax.plot([p[0] for p in pts], [p[1] for p in pts], marker=mk, ms=4, lw=lw, color=col,
                                label=lab, zorder=3)
                for fab, ls in (("eps", "--"), ("shadow", ":")):
                    ref = [r[metric] for r in rows if r["fabric"] == fab and r[panel_key] == pv and r[series_key] == sv]
                    if ref:
                        ax.axhline(st.mean(ref), ls=ls, lw=1.5, color=col, zorder=2,
                                   label=f"{fab.upper() if fab == 'eps' else fab}, {series_key}={sv}")
            _style(ax, xlabel, ylabel, f"{panel_key}={pv}")
            ax.set_ylim(bottom=0)
        axes[0][-1].legend(fontsize=7, frameon=False, loc="upper left", bbox_to_anchor=(1.02, 1))
        fig.suptitle(f"{phase}: {ylabel} vs {xlabel}  (solid OCS, dashed EPS, dotted shadow)",
                     fontsize=10, color=INK, x=0.01, ha="left")
        fig.tight_layout()
        fig.savefig(os.path.join(OUT, f"{fname}_{metric}.png"), dpi=160, facecolor=SURFACE, bbox_inches="tight")
        plt.close(fig)


def _variant(r):
    if r["fabric"] != "ocs":
        return r["fabric"]
    return (f"ocs r{r['reconfig_ms']}" + (f" ports{r['ports']}" if r["ports"] != 1 else "")
            + (f" {r['policy']}" if r["policy"] != "greedy" else "")
            + (" circuit" if r["routing"] == "CIRCUIT" else ""))


def plot_categorical(phase, rows, catkey, catlabel, order, panel_key, fname):
    """Grouped bars: x = category, one bar per fabric variant, one panel per panel_key."""
    plt = _plt()
    variants = []
    for r in rows:
        v = _variant(r)
        if v not in variants:
            variants.append(v)
    variants.sort(key=lambda v: (v != "shadow", v != "eps", v))
    panels = sorted({r[panel_key] for r in rows}, key=lambda v: (SIZE_ORDER.get(v, 0), LOAD_ORDER.get(v, 0), str(v)))
    cats = [c for c in order if any(r[catkey] == c for r in rows)]
    for metric, ylabel in METRICS:
        fig, axes = plt.subplots(1, len(panels), figsize=(max(4.6, 0.9 * len(cats) + 2) * len(panels), 3.6),
                                 squeeze=False, facecolor=SURFACE)
        w = 0.8 / max(1, len(variants))
        for ax, pv in zip(axes[0], panels):
            for vi, var in enumerate(variants):
                ys = []
                for c in cats:
                    sel = [r[metric] for r in rows if r[panel_key] == pv and r[catkey] == c and _variant(r) == var]
                    ys.append(st.mean(sel) if sel else 0)
                xs = [i + (vi - (len(variants) - 1) / 2) * w for i in range(len(cats))]
                ax.bar(xs, ys, width=w * 0.92, color=PALETTE[vi % len(PALETTE)], label=var, zorder=3)
            ax.set_xticks(range(len(cats)))
            ax.set_xticklabels([str(c) for c in cats], fontsize=8)
            _style(ax, catlabel, ylabel, f"{panel_key}={pv}")
        axes[0][-1].legend(fontsize=7, frameon=False, loc="upper left", bbox_to_anchor=(1.02, 1))
        fig.suptitle(f"{phase}: {ylabel} by {catlabel}", fontsize=10, color=INK, x=0.01, ha="left")
        fig.tight_layout()
        fig.savefig(os.path.join(OUT, f"{fname}_{metric}.png"), dpi=160, facecolor=SURFACE, bbox_inches="tight")
        plt.close(fig)


TOPO_ORDER = ["1p1d", "2p2d", "4p4d", "8p8d", "16p16d", "2p4d", "4p2d", "4p8d", "8p4d"]


def plots(phase, rows):
    if phase in ("p0", "p1", "p5", "full"):
        plot_vs_x(phase, rows, "reconfig_ms", "reconfiguration latency (ms)", "topology", "load", f"{phase}_reconfig")
    if phase in ("p2", "full"):
        plot_categorical(phase, rows, "topology", "topology", TOPO_ORDER, "load", f"{phase}_scale")
    if phase in ("p3", "full"):
        plot_categorical(phase, rows, "size", "request size", ["small", "medium", "large"], "load", f"{phase}_size")
    if phase == "p4":
        plot_categorical(phase, rows, "ports", "ports per instance", [1, 2, 4, 8, 16], "topology", f"{phase}_ports")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phases", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args()
    phases = a.phases or (["p0", "p1", "p2", "p3", "p4", "p5", "full"] if a.all else [])
    if not phases:
        ap.error("name a phase or pass --all")
    for ph in phases:
        rows = collect(ph)
        if not rows:
            print(f"{ph}: no completed sessions")
            continue
        write_tables(ph, rows)
        print(f"{ph}: {len(rows)} sessions -> {os.path.relpath(OUT, ROOT)}/{ph}.csv, {ph}.md")
        if not a.no_plots:
            try:
                plots(ph, rows)
                print(f"{ph}: plots written")
            except ImportError:
                print(f"{ph}: matplotlib not available here; run inside the container for plots", file=sys.stderr)


if __name__ == "__main__":
    main()
