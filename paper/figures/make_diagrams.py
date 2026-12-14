#!/usr/bin/env python3
"""Draw the two design figures for the paper into paper/figures/.

    python paper/figures/make_diagrams.py

system_design: where the request router and the circuit controller sit inside
the serving framework, and the calls between them (routing_cost / reserve /
transfer) that serving/core/router.py makes into serving/core/ocs_model.py.

network: the prefill and decode instances, their fabric ports, the MEMS
optical circuit switch between them, and the controller's control plane.
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle, Circle

OUT = os.path.dirname(os.path.abspath(__file__))

INK = "#1f2328"
INK2 = "#57606a"
GRAY_FILL = "#f6f8fa"
GRAY_EDGE = "#8c959f"
FRAME_FILL = "#ffffff"
ADD_FILL = "#fff4e0"      # components added in this work
ADD_EDGE = "#c2410c"
OPT = "#d97706"           # optical circuit / KV bytes
CTRL = "#1d4ed8"          # control plane
GPU_FILL = "#dbeafe"
GPU_EDGE = "#60a5fa"

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9})


def box(ax, x, y, w, h, title=None, lines=(), fill=GRAY_FILL, edge=GRAY_EDGE,
        lw=1.2, title_size=10, text_size=8.2, pad=0.6, align="left", ls="-"):
    p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={pad}",
                       fc=fill, ec=edge, lw=lw, ls=ls, zorder=2)
    ax.add_patch(p)
    ty = y + h - 1.6
    if title:
        ax.text(x + w / 2, ty, title, ha="center", va="top", fontsize=title_size,
                fontweight="bold", color=INK, zorder=3)
        ty -= 2.6
    for ln in lines:
        if align == "left":
            ax.text(x + 1.4, ty, ln, ha="left", va="top", fontsize=text_size, color=INK2, zorder=3)
        else:
            ax.text(x + w / 2, ty, ln, ha="center", va="top", fontsize=text_size, color=INK2, zorder=3)
        ty -= 2.2
    return p


def arrow(ax, p0, p1, color=INK2, label=None, ls="-", lw=1.4, lpos=0.5, loff=(0, 0),
          style="-|>", lsize=8, rad=0.0, ha="center", bbox=True):
    a = FancyArrowPatch(p0, p1, arrowstyle=style, mutation_scale=12, color=color,
                        lw=lw, ls=ls, connectionstyle=f"arc3,rad={rad}", zorder=4,
                        shrinkA=2, shrinkB=2)
    ax.add_patch(a)
    if label:
        mx = p0[0] + (p1[0] - p0[0]) * lpos + loff[0]
        my = p0[1] + (p1[1] - p0[1]) * lpos + loff[1]
        ax.text(mx, my, label, ha=ha, va="center", fontsize=lsize, color=color, zorder=5,
                bbox=dict(fc="white", ec="none", pad=1.2, alpha=0.9) if bbox else None)
    return a


def gpu_row(ax, x, y, n, w=3.2, h=2.4, gap=0.6, label="GPU"):
    for i in range(n):
        ax.add_patch(Rectangle((x + i * (w + gap), y), w, h, fc=GPU_FILL, ec=GPU_EDGE, lw=1, zorder=3))
        ax.text(x + i * (w + gap) + w / 2, y + h / 2, label, ha="center", va="center",
                fontsize=6.5, color=INK, zorder=4)
    return x + n * (w + gap) - gap


def finish(fig, name):
    for ext in ("png", "svg", "pdf"):
        fig.savefig(os.path.join(OUT, f"{name}.{ext}"), dpi=220, bbox_inches="tight",
                    facecolor="white")
    plt.close(fig)


# --------------------------------------------------------------------------
# Figure 1: system design
# --------------------------------------------------------------------------
def system_design():
    fig, ax = plt.subplots(figsize=(13, 8.2))
    ax.set_xlim(0, 170)
    ax.set_ylim(0, 102)
    ax.axis("off")

    # Clients
    box(ax, 2, 70, 22, 20, "Clients",
        ["request trace", "(prompt, output", "length, arrival time)"], align="center")

    # Serving framework frame
    ax.add_patch(FancyBboxPatch((28, 10), 140, 88, boxstyle="round,pad=0,rounding_size=1.2",
                                fc=FRAME_FILL, ec=INK, lw=1.6, zorder=1))
    ax.text(30, 96.6, "Inference serving framework   (LLMServingSim: vLLM-style disaggregated serving "
            "on an ASTRA-Sim backend)", ha="left", va="top", fontsize=9.6,
            fontweight="bold", color=INK, zorder=3)

    # Request router
    box(ax, 32, 58, 56, 33, "Request router   (router.py)",
        ["• prefill instance: least loaded",
         "• decode instance fixed at prefill admission:",
         "    LOAD:  least loaded",
         "    CIRCUIT:  cheapest routing_cost among the",
         "    instances within a load tolerance of the",
         "    least loaded  [added]",
         "• handoff queue: heap keyed by KV arrival time;",
         "    release_handoffs(t) admits a request to its",
         "    decode instance once its KV has landed  [added]"],
        fill=GRAY_FILL, edge=INK, lw=1.4)

    # Circuit controller
    box(ax, 104, 58, 60, 33, "Circuit controller   (ocs_model.py)",
        ["state: per-instance fabric ports (peer, busy_until),",
         "          reservation table, outstanding-transfer counts",
         "port policy:  greedy (displaces)  |  wait (non-preemptive)",
         "routing_cost(P, D, t)  → est. time until a usable circuit",
         "reserve(P, D, t_prefill_end)  → proactive circuit setup",
         "transfer(P, D, bytes, t)  → KV arrival time at D",
         "charges: reconfiguration latency, port/circuit wait,",
         "          bytes / circuit_bw"],
        fill=ADD_FILL, edge=ADD_EDGE, lw=1.6)

    # Prefill instances
    box(ax, 32, 21, 56, 31, "Prefill instances  P0 … Pn-1",
        ["per-instance scheduler: continuous batching,",
         "chunked prefill, token budget, KV blocks",
         "computes the prompt's KV cache, emits the first token (TTFT)"],
        fill=GRAY_FILL, edge=INK, lw=1.4)
    gpu_row(ax, 36, 23.5, 4)
    ax.text(52.5, 24.7, "TP group (ASTRA-Sim simulates\ncompute + collectives)", ha="left",
            va="center", fontsize=7, color=INK2, zorder=3)

    # Decode instances
    box(ax, 104, 21, 60, 31, "Decode instances  D0 … Dm-1",
        ["per-instance scheduler: continuous batching",
         "receives the KV cache, generates the remaining",
         "tokens (TPOT, end-to-end latency)"],
        fill=GRAY_FILL, edge=INK, lw=1.4)
    gpu_row(ax, 108, 23.5, 4)
    ax.text(124.5, 24.7, "TP group (ASTRA-Sim simulates\ncompute + collectives)", ha="left",
            va="center", fontsize=7, color=INK2, zorder=3)

    # Fabric strip
    box(ax, 32, 11.5, 132, 6, None, [], fill="#fffaf0", edge=OPT, lw=1.4, ls="--")
    ax.text(98, 14.5, "KV data plane: MEMS optical circuit switch between prefill and decode ports   "
            "(baseline: electrical packet switch, FIFO links)", ha="center", va="center",
            fontsize=7.6, color=ADD_EDGE, fontweight="bold", zorder=3)

    # Arrows: clients -> router
    arrow(ax, (24, 80), (32, 80), label="arrivals", lpos=0.5, loff=(0, 2.2))

    # router <-> controller, in the empty lower half of both boxes
    arrow(ax, (88, 70), (104, 70), color=CTRL, ls="--", label="routing_cost(P, D, t)",
          lpos=0.5, loff=(0, 1.8), style="<|-|>", lsize=7.6)
    arrow(ax, (88, 66), (104, 66), color=CTRL, label="reserve(P, D, t_end)",
          lpos=0.5, loff=(0, 1.8), lsize=7.6)
    arrow(ax, (88, 62), (104, 62), color=CTRL, label="transfer(P, D, bytes, t)",
          lpos=0.5, loff=(0, 1.8), lsize=7.6)
    arrow(ax, (104, 59), (88, 59), color=CTRL, label="KV arrival time",
          lpos=0.5, loff=(0, -1.8), lsize=7.6)

    # router -> prefill
    arrow(ax, (36, 58), (36, 52), label="admit:\nprefill P,\ndecode D", lpos=0.5,
          loff=(1.5, 0), ha="left", lsize=7.4)
    # prefill -> router
    arrow(ax, (60, 52), (60, 58), label="prefill done:\nKV ready,\nfirst token", lpos=0.5,
          loff=(1.5, 0), ha="left", lsize=7.4)
    # router -> decode (handoff): elbow through the gap between the instance boxes
    ax.plot([86, 86, 112], [58, 54.5, 54.5], color=INK2, lw=1.4, zorder=4)
    arrow(ax, (112, 54.5), (112, 52), color=INK2, lw=1.4)
    ax.text(99, 54.5, "handoff at KV arrival", ha="center", va="center", fontsize=7.4,
            color=INK2, zorder=5, bbox=dict(fc="white", ec="none", pad=1.2))

    # controller -> fabric (reconfigure), down the empty right side of the decode box
    arrow(ax, (156, 58), (156, 17.5), color=CTRL, ls="--", lw=1.3)
    ax.text(154.5, 38, "reconfigure\ncircuits\n(control plane)", ha="right", va="center",
            fontsize=7.4, color=CTRL, zorder=5)
    # KV bytes prefill -> fabric -> decode
    arrow(ax, (60, 21), (60, 17.5), color=OPT, lw=2.2, style="-|>")
    arrow(ax, (134, 17.5), (134, 21), color=OPT, lw=2.2, style="-|>")
    ax.text(59, 19.3, "KV bytes", ha="right", va="center", fontsize=7.5, color=OPT, zorder=5)
    ax.text(135, 19.3, "KV bytes", ha="left", va="center", fontsize=7.5, color=OPT, zorder=5)

    # Legend
    lx, ly = 2, 52
    ax.add_patch(Rectangle((lx, ly), 3, 2.4, fc=ADD_FILL, ec=ADD_EDGE, lw=1.4, zorder=3))
    ax.text(lx + 4, ly + 1.2, "added in this work", va="center", fontsize=7.8, color=INK)
    ax.add_patch(Rectangle((lx, ly - 4), 3, 2.4, fc=GRAY_FILL, ec=INK, lw=1.2, zorder=3))
    ax.text(lx + 4, ly - 2.8, "existing framework", va="center", fontsize=7.8, color=INK)
    arrow(ax, (lx, ly - 7), (lx + 3, ly - 7), color=CTRL, ls="--", lw=1.3)
    ax.text(lx + 4, ly - 7, "control / query", va="center", fontsize=7.8, color=INK)
    arrow(ax, (lx, ly - 10.5), (lx + 3, ly - 10.5), color=INK2, lw=1.4)
    ax.text(lx + 4, ly - 10.5, "request flow", va="center", fontsize=7.8, color=INK)
    arrow(ax, (lx, ly - 14), (lx + 3, ly - 14), color=OPT, lw=2.2)
    ax.text(lx + 4, ly - 14, "KV cache bytes", va="center", fontsize=7.8, color=INK)

    ax.text(2, 30, "TTFT comes from the\nprefill instance and is\nunaffected by the fabric;\n"
            "the transfer delay lands\nin the first inter-token\ninterval (TPOT, latency).",
            ha="left", va="top", fontsize=7.4, color=INK2)
    finish(fig, "system_design")


# --------------------------------------------------------------------------
# Figure 2: network
# --------------------------------------------------------------------------
def network():
    fig, ax = plt.subplots(figsize=(13, 7.6))
    ax.set_xlim(0, 170)
    ax.set_ylim(0, 96)
    ax.axis("off")

    inst_w, inst_h = 34, 16
    p_ys = [66, 40]
    d_ys = [72, 50, 28]

    # Controller + router (top centre)
    box(ax, 60, 82, 50, 11, "Circuit controller + request router",
        ["chooses each request's decode instance (CIRCUIT policy),",
         "reserves and reconfigures circuits, meters KV transfers"],
        fill=ADD_FILL, edge=ADD_EDGE, lw=1.6, text_size=7.6, align="center")

    # OCS
    sw_x, sw_y, sw_w, sw_h = 63, 18, 44, 58
    ax.add_patch(FancyBboxPatch((sw_x, sw_y), sw_w, sw_h, boxstyle="round,pad=0,rounding_size=1",
                                fc="#fffaf0", ec=OPT, lw=1.8, zorder=2))
    ax.text(sw_x + sw_w / 2, sw_y + sw_h - 1.5, "MEMS optical circuit switch",
            ha="center", va="top", fontsize=10, fontweight="bold", color=ADD_EDGE, zorder=3)
    ax.text(sw_x + sw_w / 2, sw_y + sw_h - 5, "one circuit per (prefill port, decode port);\n"
            "a circuit carries one KV transfer at a time\nat circuit_bw (50 GiB/s, 2 µs latency)",
            ha="center", va="top", fontsize=7.4, color=INK2, zorder=3)
    ax.text(sw_x + sw_w / 2, sw_y + 1.2, "reconfiguration: 10 to 100 ms (swept)\n"
            "ports per instance: 1 (swept)", ha="center", va="bottom", fontsize=7.4,
            color=INK2, zorder=3)

    # control plane
    arrow(ax, (85, 82), (85, 76), color=CTRL, ls="--", lw=1.4,
          label="set circuits", lpos=0.5, loff=(7, 0), ha="left")

    def instance(x, yc, name, role, ys_text):
        y = yc - inst_h / 2
        box(ax, x, y, inst_w, inst_h, name, [], fill=GRAY_FILL, edge=INK, lw=1.3)
        gpu_row(ax, x + 2, y + 2.2, 4, w=3.4, h=2.6, gap=0.5)
        ax.text(x + 2, y + inst_h - 4.6, role, ha="left", va="top", fontsize=7.2, color=INK2, zorder=3)
        ax.text(x + 2, y + 6.4, ys_text, ha="left", va="bottom", fontsize=6.6, color=INK2, zorder=3)

    port_r = 1.3
    left_ports, right_ports = [], []
    for i, yc in enumerate(p_ys):
        x = 4
        instance(x, yc, f"Prefill instance P{i}", "TP group of GPUs, chunked prefill",
                 "TP collectives on intra-instance links")
        px = x + inst_w + 2.4
        ax.add_patch(Circle((px, yc), port_r, fc="white", ec=ADD_EDGE, lw=1.5, zorder=4))
        ax.plot([x + inst_w, px - port_r], [yc, yc], color=INK, lw=1.2, zorder=3)
        ax.text(px, yc - 2.6, "port", ha="center", va="top", fontsize=6.6, color=INK2)
        ax.plot([px + port_r, sw_x], [yc, yc], color=OPT, lw=1.6, zorder=3)
        left_ports.append((sw_x, yc))
    for j, yc in enumerate(d_ys):
        x = 132
        instance(x, yc, f"Decode instance D{j}", "TP group of GPUs, continuous batching",
                 "TP collectives on intra-instance links")
        px = x - 2.4
        ax.add_patch(Circle((px, yc), port_r, fc="white", ec=ADD_EDGE, lw=1.5, zorder=4))
        ax.plot([px + port_r, x], [yc, yc], color=INK, lw=1.2, zorder=3)
        ax.text(px, yc - 2.6, "port", ha="center", va="top", fontsize=6.6, color=INK2)
        ax.plot([sw_x + sw_w, px - port_r], [yc, yc], color=OPT, lw=1.6, zorder=3)
        right_ports.append((sw_x + sw_w, yc))

    (lx0, ly0), (lx1, ly1) = left_ports
    (rx0, ry0), (rx1, ry1), (rx2, ry2) = right_ports
    a = FancyArrowPatch((lx0, ly0), (rx1, ry1), arrowstyle="-|>", mutation_scale=14, color=OPT,
                        lw=2.4, connectionstyle="arc3,rad=-0.15", zorder=5)
    ax.add_patch(a)
    ax.text(79, 52.5, "established circuit\nP0 → D1, carrying KV", ha="center", va="center",
            fontsize=7.4, color=OPT, zorder=6, bbox=dict(fc="white", ec="none", pad=1.2))
    b = FancyArrowPatch((lx1, ly1), (rx2, ry2), arrowstyle="-", mutation_scale=14, color=GRAY_EDGE,
                        lw=2.0, ls=(0, (4, 3)), connectionstyle="arc3,rad=0.15", zorder=5)
    ax.add_patch(b)
    ax.text(90, 39, "reconfiguring P1 → D2\n(mirror move, pays the\nreconfiguration latency)",
            ha="center", va="center", fontsize=7.4, color=INK2, zorder=6,
            bbox=dict(fc="white", ec="none", pad=1.2))
    ax.text(118, ry0 + 1.2, "idle port", ha="center", va="bottom", fontsize=6.8, color=INK2)

    # KV flow annotation, under the switch
    ax.text(85, 15.2, "KV cache flows prefill → decode\nonce each prefill finishes\n"
            "(Llama-3.1-8B: 128 KiB per token;\n2.5 to 27.5 MiB per request in the sweeps)",
            ha="center", va="top", fontsize=7.2, color=INK2)

    # baseline inset
    box(ax, 4, 2, 52, 12, "Baseline: electrical packet switch (EPS)",
        ["same ports; FIFO shared links at link_bw (50 GiB/s)",
         "no circuit setup; transfers queue behind each other"],
        fill=GRAY_FILL, edge=GRAY_EDGE, lw=1.2, title_size=8.6, text_size=7.2)

    # legend
    lx, ly = 122, 12
    arrow(ax, (lx, ly), (lx + 4, ly), color=OPT, lw=2.4)
    ax.text(lx + 5.5, ly, "established optical circuit", va="center", fontsize=7.4, color=INK)
    ax.plot([lx, lx + 4], [ly - 3, ly - 3], color=GRAY_EDGE, lw=2, ls=(0, (4, 3)))
    ax.text(lx + 5.5, ly - 3, "circuit being reconfigured", va="center", fontsize=7.4, color=INK)
    arrow(ax, (lx, ly - 6), (lx + 4, ly - 6), color=CTRL, ls="--", lw=1.4)
    ax.text(lx + 5.5, ly - 6, "control plane", va="center", fontsize=7.4, color=INK)
    ax.plot([lx, lx + 4], [ly - 9, ly - 9], color=OPT, lw=1.6)
    ax.text(lx + 5.5, ly - 9, "fibre to a switch port", va="center", fontsize=7.4, color=INK)

    finish(fig, "network")


if __name__ == "__main__":
    system_design()
    network()
    print("wrote", OUT)
