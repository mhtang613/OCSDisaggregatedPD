---
title: P/D disaggregation
sidebar_position: 3
---

# Prefill/decode disaggregation and the KV transfer

A request on a disaggregated cluster runs its prefill on one instance and
its decode on another, so its KV cache has to cross the fabric once. How
that crossing is charged is selected by `--pd-transfer-model`. The default
describes an ideal fabric; the two others describe a real one and let the
transfer delay the decode start.

## `shadow` (default): per-layer sends inside ASTRA-Sim

Every prefill instance is allocated twice its NPU count. The extra ranks are
**shadow receivers**: each `qkv_proj` layer of a prefill chunk emits a SEND
of that layer's K+V bytes from rank `n` to rank `n + num_npus`, overlapped
with the rest of the forward, and the batch completes only when the shadow
rank has received everything. When the prefill finishes, the router hands
the request to a decode instance in the same clock tick.

Two properties follow. The transfer is **congestion-free and setup-free**,
because the SEND runs over the topology's uniform `link_bw` / `link_latency`
and nothing else shares it. And **which decode instance receives the KV is
invisible** to the network model: the bytes went to the prefill instance's
own shadow rank. This is the right model for a fabric nobody is studying,
and it keeps every recorded regression clock unchanged.

## `ocs` and `shared`: an analytical transfer that delays the handoff

With either model the simulator does three things differently
(`serving/core/ocs_model.py`, `serving/core/router.py`):

1. **The decode instance is chosen when prefill is admitted**, by the same
   `--request-routing-policy` that picked the prefill instance. The choice
   is stored on the request and the fabric is told about the pair at once.
   The load the policy sees is the decode pool's load at admission, not at
   prefill completion, which is the price of setting a path up in advance.
2. **The shadow-rank sends are dropped** (`Scheduler.emit_pd_kv_send` is
   cleared), so the bytes are charged exactly once, by the model.
3. **The handoff is queued, not immediate.** When prefill finishes, the model
   is asked when the request's whole K+V context, for every rank of the
   prefill instance, is resident on the decode instance. The request waits
   in a heap keyed by that time; the main loop admits it to the decode
   scheduler once the clock reaches it, and the idle-clock advance and the
   termination check both see the queue, so a run neither spins nor exits
   with KV in flight.

TTFT is unaffected: the first token is produced by the prefill instance, as
it is in vLLM's disaggregated connectors. The transfer shows up as a longer
gap before the second token, so in **TPOT** and **end-to-end latency**, and
in the per-request `kv_transfer_delay`.

### `ocs`: an optical circuit switch

Every instance owns `ports` fabric ports. A transfer from prefill `p` to
decode `d` needs one circuit between a port of `p` and a port of `d`:

- A circuit that already connects the pair is **reused** with no setup.
- Otherwise a port on each side is **reconfigured**. The port with no
  circuit is preferred, then the one whose circuit frees up earliest. The
  reconfiguration starts once both ports are idle and takes
  `reconfig_latency_ns`; the circuit it displaces is torn down.
- A circuit carries **one transfer at a time** at `circuit_bw` GiB/s plus
  `circuit_latency_ns`, and nothing else shares it. That is what
  "congestion-free" means here.

`setup: proactive` requests the circuit at prefill admission, so the
reconfiguration overlaps the prefill and a transfer whose circuit came up
before prefill ended waits zero. `setup: reactive` requests it at prefill
end, so every new pair pays the reconfiguration on the critical path. A
proactive reservation that a later reservation displaced on a shared port
is re-established when the transfer runs.

With one port per instance, two prefills on the same instance bound for
two different decode instances serialize on that port: the second waits for
the first transfer to finish and then for a reconfiguration. Raising `ports`
is how to model an instance with several fabric links.

### `shared`: FIFO packet links

The baseline. `links` links of `link_bw` GiB/s each; a transfer takes the
earliest-free one and runs to completion before the next on that link
starts. Contention is queueing delay. It is deliberately simple, a
store-and-forward serialization rather than a fluid processor-sharing
model, so the two models differ only in how the fabric is shared and
whether setup costs anything.

## Reading the result

The run summary prints a **P/D KV Transfer** block: transfer count and
bytes, mean and max fabric wait (prefill end to transfer start), transfer
time, handoff delay (prefill end to decode admission), and for `ocs` the
reconfiguration and reuse counts. With `--output`, a second CSV named
`<output>_pd_transfer.csv` holds one row per transfer with the same fields
and the `prefill`/`decode` instance pair, which is what to join against the
per-request CSV when attributing a latency change.

What this model does not do: it does not move the bytes through
ASTRA-Sim, so the transfer does not compete with the prefill instance's TP
collectives or the decode instance's own traffic, and it does not model
the control-plane signalling delay between the scheduler and the switch.
Fold the latter into `reconfig_latency_ns` if it matters.

## Configuration

Instances with `pd_type` as in the [P/D example](/docs/examples/disaggregated/prefill-decode-split),
any number of each, plus a top-level `pd_transfer` block, documented in the
[cluster config reference](/docs/reference/cluster-config#pd_transfer-top-level-optional).
`configs/cluster/single_node_multi_pd_ocs_instance.json` is a two-prefill,
two-decode example:

```bash
python -m serving \
  --cluster-config configs/cluster/single_node_multi_pd_ocs_instance.json \
  --block-size 16 --pd-transfer-model ocs \
  --dataset workloads/example_trace.jsonl --num-reqs 10 \
  --output outputs/example_pd_ocs_run.csv
```

Swap `ocs` for `shared` to compare against packet links on the same
workload, or omit the flag for the shadow model.
