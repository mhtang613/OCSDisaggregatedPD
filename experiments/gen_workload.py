#!/usr/bin/env python3
"""Write a JSONL workload defined by request size, offered load per prefill
instance, and run duration.

    python experiments/gen_workload.py --size medium --rate 15 --prefill 4 \
        --duration 2 --out experiments/generated/workloads/medium_r15_4p.jsonl

Load is requests per second *per prefill instance*: the aggregate arrival rate
is rate * prefill, so the same (size, rate) means the same per-instance load
on a 2+2 and a 16+16 cluster, which is what makes topologies comparable.
Arrivals are Poisson. Request count is rate * prefill * duration, floored at
--min-reqs.

Sizes are the base trace's (prompt, output) pairs, scaled:

    small    prompt x1,   output x1    (2 to 22 prompt tokens, 9 to 104 output)
    medium   prompt x10,  output x10   (20 to 220, 90 to 1040)
    large    prompt x100, output x10   (200 to 2200, 90 to 1040)

Large scales only the prompt because prompt length sets KV bytes (the fabric
axis) while output length only sets decode duration; scaling output 100x would
make every run tens of seconds of decode for no fabric information. Pairs are
drawn with replacement from the base trace with a seeded RNG. Token ids are
unique per request so prefix caching cannot hit across requests.
"""
import argparse
import json
import os
import random

SIZES = {
    "small": (1, 1),
    "medium": (10, 10),
    "large": (100, 10),
}


def repo_root():
    cur = os.path.abspath(os.path.dirname(__file__))
    while cur != os.path.dirname(cur):
        if os.path.isdir(os.path.join(cur, "serving")) and os.path.isdir(os.path.join(cur, "workloads")):
            return cur
        cur = os.path.dirname(cur)
    raise SystemExit("could not find the repo root above this script")


def base_pairs(root):
    pairs = []
    with open(os.path.join(root, "workloads", "example_trace.jsonl")) as f:
        for line in f:
            r = json.loads(line)
            pairs.append((int(r["input_toks"]), int(r["output_toks"])))
    return pairs


def generate(size, rate, prefill, duration, seed=0, min_reqs=10, start_ns=50_000_000):
    pscale, oscale = SIZES[size]
    rng = random.Random(seed)
    pairs = base_pairs(repo_root())
    n = max(min_reqs, int(round(rate * prefill * duration)))
    agg = rate * prefill
    t = start_ns
    rows = []
    nxt = 1
    for _ in range(n):
        p, o = rng.choice(pairs)
        i, out = p * pscale, o * oscale
        rows.append({"input_toks": i, "output_toks": out, "arrival_time_ns": int(t),
                     "input_tok_ids": list(range(nxt, nxt + i)),
                     "output_tok_ids": list(range(nxt + i, nxt + i + out))})
        nxt += i + out
        t += rng.expovariate(agg) * 1e9
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", choices=sorted(SIZES), required=True)
    ap.add_argument("--rate", type=float, required=True, help="requests/s per prefill instance")
    ap.add_argument("--prefill", type=int, required=True, help="prefill instances the workload is sized for")
    ap.add_argument("--duration", type=float, default=2.0, help="seconds of arrivals")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-reqs", type=int, default=10)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = generate(a.size, a.rate, a.prefill, a.duration, a.seed, a.min_reqs)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    print(f"{a.out}: {len(rows)} requests, {a.rate * a.prefill:g} req/s aggregate, "
          f"prompt {min(r['input_toks'] for r in rows)}-{max(r['input_toks'] for r in rows)}, "
          f"output {min(r['output_toks'] for r in rows)}-{max(r['output_toks'] for r in rows)}")


if __name__ == "__main__":
    main()
