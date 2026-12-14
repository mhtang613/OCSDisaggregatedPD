# Design

## Overview

The system is a disaggregated serving cluster in which prefill and decode
run on separate GPU instances and the only traffic between them is the KV
cache of each request. We place an optical circuit switch (OCS) on that
path and give the serving scheduler enough knowledge of the switch to keep
it from reconfiguring. The design has three parts: the physical connection
of instances to the switch, a circuit controller that decides when ports
are re-pointed, and a request router that decides which decode instance a
request goes to, with the switch state as one of its inputs.

```text
            prefill instances                decode instances
            +-----+ +-----+ +-----+          +-----+ +-----+ +-----+
            | P0  | | P1  | | P2  |   ...    | D0  | | D1  | | D2  |  ...
            +--+--+ +--+--+ +--+--+          +--+--+ +--+--+ +--+--+
               |       |       |                |       |       |      one fabric
            ===|=======|=======|================|=======|=======|===   port per
               |       |       |                |       |       |      instance
            +--+-------+-------+----------------+-------+-------+--+
            |          optical circuit switch (MEMS, any-to-any)      |
            +------------------------------+---------------------------+
                                           |
                                +----------+-----------+
                                |   circuit controller  |   reserve / transfer
                                |   + request router    |   routing_cost
                                +----------------------+
```

Every instance attaches to the switch through a fixed number of fabric
ports, one in the configurations we evaluate. The switch is any-to-any: a
port on a prefill instance can be connected to any port on any decode
instance, and a connection is a dedicated circuit at the full port
bandwidth with no contention from other circuits. Changing which decode port
a prefill port is connected to is a reconfiguration of the MEMS mirror
array, which takes tens of milliseconds and during which neither port can
carry data. With one port per instance a prefill instance can be connected
to exactly one decode instance at a time, so a request bound for any other
decode instance must either wait for the circuit to be re-pointed or be
routed elsewhere. That constraint is what the controller and router manage.

## Request lifecycle

A request passes through the fabric once, and the decisions that determine
its cost are made at admission rather than at transfer time.

1. **Admission and routing.** When a request arrives, the router picks a
   prefill instance by load and, in the same step, a decode instance. The
   decode choice is made now, before prefill starts, because it is the
   choice that determines whether a circuit will be needed, and the earlier
   the controller knows, the more of the reconfiguration it can hide.
2. **Reservation.** The router tells the controller the (prefill, decode)
   pair. If a circuit between the two already exists, the request will
   share it. If not, the controller may re-point a port on each side now,
   so that the reconfiguration runs concurrently with the prefill
   computation and the circuit is ready by the time the KV cache is.
3. **Prefill.** The prefill instance computes the prompt under its ordinary
   continuous-batching schedule and emits the first token. Nothing about
   the fabric changes TTFT.
4. **Transfer.** When prefill completes, the controller is asked to carry the
   request's KV cache, whose size is the prompt length times the per-token
   KV footprint. If the reserved circuit is up, the transfer starts at once;
   if the circuit is still reconfiguring, it starts when the circuit is
   ready; if the reservation was deferred or the circuit was torn down in
   the meantime, the controller establishes one now and the transfer pays a
   full reconfiguration. The circuit is busy for the serialization time
   plus propagation.
5. **Decode admission.** The request is admitted to the decode instance at
   the instant its KV cache is resident there. Everything between the end
   of prefill and that instant is the handoff delay, and it appears in the
   request's first inter-token interval.

A packet-switched fabric follows the same lifecycle with steps 2 and the
circuit logic of step 4 removed: the transfer takes the earliest free link
and queues behind any transfer already on it.

## Circuit controller

The controller holds, for every port, the port it is currently connected to
and the time until which it is busy, either carrying bytes or
reconfiguring. It answers three calls from the router.

**`routing_cost(p, d)`** estimates the delay a transfer from prefill
instance *p* to decode instance *d* would pay if reserved now. If a circuit
between the pair is up, or has been reserved and is coming up, the cost is
the remaining time until that circuit is free, which is zero once it is up
and idle. Otherwise the controller picks the port on each side that its
port policy would take (an unconnected port first, then one whose circuit
nobody is waiting on, then the one with the fewest waiters) and charges the
time until both are free plus one reconfiguration latency for the new
circuit, multiplied by one plus the larger of the two ports' outstanding
reservation counts. That multiplier makes the router prefer a port nobody
needs over one somebody does.

**`reserve(p, d)`** records that a request bound for *d* has begun prefill
on *p* and, under proactive setup, tries to put the circuit up now. The
controller keeps a count of outstanding reservations per pair, which is the
number of requests that have reserved a circuit and not yet transferred on
it. That count is what distinguishes a circuit that is still needed from
one that merely exists.

**`transfer(p, d, bytes)`** carries the KV cache and returns its arrival
time, re-establishing the circuit first if the reservation did not survive.

Which port a reservation may take is the **port policy**, and it is the
first of the two policies under study:

- *Greedy* takes an unconnected port if one exists and otherwise the port
  whose circuit frees up soonest, regardless of whether other requests hold
  reservations on that circuit. The displaced
  requests find no circuit when their transfer runs, rebuild it then, and in
  doing so may displace the newcomer's circuit in turn. Under load this
  cascades, and nearly every transfer ends up paying a reconfiguration.
- *Wait* is non-preemptive. A reservation may take an unconnected port, or
  a port whose circuit has no outstanding reservations; if every port is
  holding a circuit that someone still needs, the reservation is deferred
  and the circuit is set up when the transfer runs. Only a transfer, which
  cannot be deferred, is allowed to displace a circuit, and it displaces the
  one with the fewest reservations waiting on it. A circuit that was
  reserved is therefore never torn down under a request that is still
  waiting for it, at the price of some requests not getting a proactive
  circuit at all.

## Request router

The router chooses the decode instance at admission. Its baseline is the
**load** policy, the simulator's vLLM-style score: each decode instance
has a load equal to four times its waiting requests plus its running
requests, normalized by the instance's sequence capacity, and the
least-loaded instance wins. The
score counts a queued request as four running ones because a request in
the waiting queue has its whole prompt still ahead of it. Load routing is
blind to the switch: consecutive requests from one prefill instance scatter
across every decode instance, and with one port per instance each change of
destination is a reconfiguration.

The **circuit-aware** policy is the second policy under study and the one
that makes the switch usable. It takes the load scores, finds the minimum,
and considers every decode instance whose score is within a tolerance of
that minimum. Among those it picks the one with the lowest `routing_cost`
from the request's prefill instance, breaking ties by load and then by a
round-robin cursor so that equal candidates do not all land on the same
index. The tolerance is a fraction of the sequence capacity; at 0.1 and a
capacity of 128 a decode instance stays eligible while it holds at most
12.8 more running requests than the emptiest one.

The effect is a matching that holds itself. The first request from each
prefill instance pays one reconfiguration to reach some decode instance;
every later request from that prefill instance finds that circuit at cost
zero and, as long as its decode instance has not drifted past the
tolerance, takes it. A reconfiguration after the first happens only when
the connected decode instance's load has risen more than the tolerance above
the least-loaded one's, at which point the router moves the prefill instance to a less
loaded one and the controller re-points the port. On a symmetric cluster
under balanced arrivals that never happens, and the switch reconfigures
exactly once per prefill instance for the whole run. The tolerance is the
single knob that trades reconfiguration count against load balance: zero
restricts the choice to the least-loaded instances, as load routing does
(differing only in how ties are broken), and a tolerance of one lets a
prefill instance hold its circuit until its decode instance holds a full
sequence capacity more running requests than the emptiest one.

The two policies are independent and compose. Non-preemptive ports stop the
displacement cascade but do nothing about scatter, because load routing
still asks for a different decode instance on nearly every request.
Circuit-aware routing removes the scatter, and with it the need for either
port policy to do much, since a port is rarely asked to change. We evaluate
the three combinations that isolate each contribution: greedy ports with
load routing, non-preemptive ports with load routing, and non-preemptive
ports with circuit-aware routing.

## What the design does not do

The router sees the switch state instantly and the controller's decisions
are free; in a deployment the reservation and the reconfiguration command
are messages to a switch controller, and their latency is folded into the
reconfiguration latency we sweep. The circuit-aware router does not plan
ahead across requests or batch reconfigurations; it makes one greedy choice
per request from the current port state. And the design assumes one port
per instance; more ports per instance would let a prefill instance hold
standing circuits to several decode instances and reduce reconfigurations
further, at the cost of transceivers, and is left for the port-count
experiments.

# Evaluation

## Experimental setup

### Simulator

We evaluate with LLMServingSim, a cycle-level simulator for LLM serving that
replays a vLLM-style continuous-batching scheduler against per-kernel latency
tables profiled on real hardware, and charges communication through the
ASTRA-Sim analytical network backend. Each simulated instance runs its own
scheduler with vLLM's token and sequence budgets (2048 batched tokens and
128 sequences per step), chunked prefill, and a paged KV cache of 16-token
blocks sized from the device memory. The scheduler, memory model and kernel
latencies are unchanged from the upstream simulator; our contribution to the
simulator is the prefill-to-decode (P/D) transfer layer described below,
which is implemented entirely in the Python frontend and leaves every
recorded regression clock of the upstream simulator (85 scenarios) intact.

The simulator is deterministic. Repeating a configuration reproduces every
timestamp exactly, so differences between two runs are attributable to the
configuration and not to measurement noise.

### Model, hardware and cluster

Every instance serves Llama-3.1-8B in bfloat16 on one NVIDIA RTX PRO 6000
(96 GB) at tensor-parallel degree 1, using the kernel latency tables that
ship with the simulator for that pair, profiled from vLLM 0.28. This is the
only model and hardware combination for which the simulator both bundles a
profile and pins the P/D path with recorded regression scenarios. Those
scenarios fix the simulator's clocks deterministically; the simulator's
single-instance latency has been validated against vLLM for this model and
hardware, but its disaggregated transfer path has no ground-truth
comparison against a real P/D deployment. A cluster consists of *P*
prefill instances and *D* decode instances, written *P*+*D*; the roles are
fixed for the run. Prefill instances admit requests, compute the prompt and
produce the first token; decode instances receive the request's KV cache and
generate the remaining tokens. With tensor-parallel degree 1 no instance
performs any collective, so the only inter-instance traffic in the system is
the KV transfer from a prefill instance to a decode instance.

The KV cache of Llama-3.1-8B occupies 128 KiB per token (32 layers, 8
key-value heads of dimension 128, two bytes per element, keys and values).
A request's transfer size is therefore its prompt length times 128 KiB: 2.5
to 27.5 MiB for the prompts used here.

### Prefill-to-decode transfer models

The upstream simulator hands a request from prefill to decode at the instant
prefill finishes and charges the KV bytes as per-layer sends to a shadow
rank inside ASTRA-Sim, overlapped with the prefill computation. That path
describes a fabric with unlimited capacity and no setup cost, and because
the bytes go to a shadow rank it cannot say which decode instance received
them. We keep it as the **ideal** reference and add two analytical fabric
models that answer one question: given that request *r* finished prefill on
instance *p* at time *t* and is bound for decode instance *d*, when is its
KV cache resident on *d*? The decode admission of the request is delayed to
that time. In every model the prefill instance produces the first token, as
vLLM's disaggregated connectors do, so time to first token (TTFT) is
unaffected by construction; the fabric's cost appears in the first
inter-token interval and therefore in time per output token (TPOT) and
end-to-end latency.

**Electrical packet switch (EPS).** The packet fabric is modelled as a set
of FIFO links of fixed bandwidth and latency. A transfer takes the earliest
free link and occupies it for its serialization time; overlapping transfers
queue. We use a single link at the same bandwidth as one optical circuit, so
that a comparison between the two fabrics isolates reconfiguration and
contention from raw bandwidth.

**Optical circuit switch (OCS).** Each instance owns a fixed number of
fabric ports on a MEMS-style circuit switch. A transfer needs a circuit
between a port of the prefill instance and a port of the decode instance.
If such a circuit already exists it is reused; otherwise a port on each side
is re-pointed, which costs the switch's reconfiguration latency and can
begin only once both ports are idle. A circuit carries one transfer at a
time at the circuit bandwidth plus a fixed propagation latency, and is
contention-free by construction. The switch has no radix limit of its own:
it connects every instance port to every other, so a *P*+*D* cluster with
one port per instance implies a (*P*+*D*)-port switch of which at most
2·min(*P*, *D*) ports can be in use at any instant.

Circuit setup is **proactive**: the circuit is requested when the request
is admitted to prefill, so that reconfiguration overlaps the prefill
computation and a transfer whose circuit came up during prefill waits for
nothing. (A reactive variant, requesting the circuit when prefill ends, is
supported but not used in the experiments reported here.)

Both non-ideal models charge the transfer analytically, outside ASTRA-Sim.
Control-plane signalling is folded into the reconfiguration latency, and the
transfer does not contend with any traffic internal to an instance, of
which there is none at tensor-parallel degree 1.

### Control plane: port policy and circuit-aware routing

Two controller decisions determine how often the switch reconfigures, and
we evaluate them as separate variants.

**Port policy.** When a reservation needs a port and none is unconnected,
the *greedy* policy takes the port whose circuit becomes free soonest, even if other requests have reserved that circuit and are still
waiting for their transfers; those displaced requests then rebuild the
circuit when their transfer runs, which can displace the newcomer in turn.
The *wait* policy is non-preemptive: a reservation may take only an
unconnected port or one whose circuit has no outstanding reservation, and
otherwise it is deferred to transfer time, where the transfer that must run
displaces the circuit with the fewest requests waiting on it.

**Decode routing.** The decode instance for a request is chosen when the
request is admitted to prefill, under both fabric models. The baseline
*load* policy picks the least-loaded decode instance, with load defined by
the simulator's vLLM-style score, four times the number of waiting requests
plus the number of running requests, normalized by the instance's sequence
capacity. The
*circuit-aware* policy restricts the choice to decode instances whose load
is within a tolerance of the least-loaded one, and among those picks the
one the fabric can reach most cheaply from the request's prefill instance:
the remaining busy time of a circuit that is up or being set up (zero once
it is idle), one reconfiguration if unconnected ports exist on both sides,
and otherwise the time until the chosen ports are free plus one
reconfiguration, multiplied by one plus the number of reservations
outstanding on the circuit the choice would displace. The tolerance is 0.1 of the
sequence capacity, that is, a decode instance remains eligible while it
holds at most 12.8 more running requests than the emptiest one. Under the
EPS, which has no per-pair state, circuit-aware routing reduces exactly to
the load policy, so the EPS is always run with load routing.

We report three OCS variants: *greedy* (greedy ports, load routing, the
original controller), *wait* (non-preemptive ports, load routing) and
*wait + circuit* (non-preemptive ports with circuit-aware routing, the
scheduler/switch co-design).

### Fabric parameters

| Parameter | OCS | EPS |
|---|---|---|
| Bandwidth | 50 GiB/s per circuit | 50 GiB/s per link |
| Per-transfer latency | 2 µs | 20 µs |
| Ports or links | 1 port per instance | 1 link |
| Reconfiguration latency | 10 to 100 ms (swept) | none |
| Circuit setup | proactive | not applicable |

At 50 GiB/s the largest transfer in our workloads (27.5 MiB) serializes in
0.55 ms and the mean transfer takes about 0.3 ms, two orders of magnitude
below the reconfiguration latencies swept. The OCS's cost is therefore set
by reconfiguration and port contention, not by bytes, which is what the
sweep is designed to expose. The reconfiguration range covers MEMS switches
from the fast end of what is commercially available (about 10 ms) to the
slow end (100 ms) [CITATION NEEDED: MEMS OCS switching times].

### Workloads

Requests are drawn with replacement from the simulator's example trace, a
set of (prompt, output) length pairs, with both lengths scaled by 10 to
give prompts of 20 to 220 tokens and outputs of 90 to 1040 tokens. Prompt
length sets the KV bytes a transfer carries, output length sets how long a
request occupies its decode instance. Token ids are unique per request so
that prefix caching cannot hit across requests.

Arrivals are Poisson at a fixed offered load, expressed in **requests per
second per prefill instance** so that the same load level places the same
demand on each prefill instance regardless of cluster size. Each workload
holds the rate times *P* times two seconds of requests (with a floor of ten),
drawn with exponential inter-arrival times at the aggregate rate, so the
arrival window is two seconds in expectation and 2.0 to 2.8 s in the
generated traces.
Three load levels are used: low (5 req/s), mid (15 req/s) and high
(40 req/s) per prefill instance. Because load is defined on the prefill
side, a cluster with fewer decode than prefill instances offers each decode
instance *P*/*D* times the per-instance rate; at 3+1 high load, for
example, one decode instance receives 120 requests per second. Comparisons
are always made against the EPS and ideal references on the same cluster
and workload, which carry the same imbalance.

The same seed is used for every run of a given (size, load, *P*), so every
fabric variant on a cluster sees the identical request sequence.

### Experimental grid

We sweep four axes.

- **Reconfiguration latency**, 10 to 100 ms, in 10 ms steps on the
  symmetric clusters and at 10, 20, 50 and 100 ms on the imbalanced ones.
- **Offered load**, the three levels above.
- **Cluster shape**: symmetric 2+2 and 8+8, and the imbalanced ratios 2:1,
  3:1, 1:2 and 1:3 at base scale (2+1, 3+1, 1+2, 1+3) and at four times that
  scale (8+4, 12+4, 4+8, 4+12).
- **Controller variant**: the three OCS variants, each run over the whole
  grid, with the EPS and ideal references run once per (cluster, load).

Each (cluster, load, reconfiguration latency, variant) cell is one
simulation run with its own generated cluster configuration and workload.
The symmetric sweep is 192 runs and the imbalanced sweep is 336 runs.

Two smaller sets preceded the sweeps. Six hand runs on a 2+2 cluster
(ideal, EPS and OCS at 20 ms, each on the base trace and on the same trace
with prompts and outputs scaled by ten, using the simulator's shipped
example configuration, whose EPS link is 16 GiB/s rather than the 50 GiB/s
of the sweeps) established that request size does not move the OCS's cost:
a tenfold increase in KV bytes raised the EPS handoff from 0.1 to 0.9 ms
and left the OCS's unchanged at about 10 ms. A
fourteen-run sanity phase (2+2 and 1+1 at mid load, 10 and 100 ms, all
three controller variants, with EPS and ideal references) checked the
consistency conditions below before the grid was run; its cells are a
subset of the symmetric sweep and are not reported separately.

### Metrics

Per request we record TTFT, the first inter-token interval, TPOT (mean
inter-token interval over the generated tokens after the first) and
end-to-end latency, and report means and 99th percentiles over the
requests of a run. Per transfer we record the fabric wait (time the
finished KV cache sat waiting for a link or circuit), the transfer time, and
the **handoff delay**, the sum of the two, which is the total delay between
the end of prefill and admission to decode. Per run we count
reconfigurations, circuit reuses and, for the OCS, deferred reservations.
The handoff delay is the fabric's direct cost; TPOT and latency are what a
user observes.

Two checks guard the consistency of every run. First, the number of
completed requests must equal the workload size. Second, for every
transfer, the request's first inter-token interval minus its handoff delay
must be a normal first decode step on this model and hardware: 11 to 31 ms
on the symmetric clusters depending on batch size, and up to 40 ms at 12+4,
where four decode instances absorb twelve prefill instances' output and the
first decode step is correspondingly larger. A value outside that range
would mean the delay was charged in the wrong place or twice. Both checks
were verified on the extreme cells of each sweep (highest load, largest
cluster, both ends of the reconfiguration axis).
