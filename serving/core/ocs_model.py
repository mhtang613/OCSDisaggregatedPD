"""Prefill-to-decode KV transfer models for disaggregated serving.

The default P/D path charges the KV transfer inside ASTRA-Sim: every
``qkv_proj`` layer of a prefill chunk sends K+V to a shadow rank owned by the
prefill instance, overlapped with compute, and the request is handed to a decode
instance at the same clock tick prefill finishes. That describes a fabric with
no contention and no setup cost, and it cannot say *which* decode instance the
bytes went to.

The models here replace that handoff with an analytical transfer that delays
the decode admission. Each one answers the same question -- given that request
``r`` finished prefill on instance ``p`` at time ``t`` and is bound for decode
instance ``d``, when does its KV arrive on ``d``? -- and the router queues the
handoff for that time.

Three models:

- ``shadow``: the historical behaviour. Handoff is immediate; the per-layer
  shadow sends stay in the ASTRA-Sim graph. Not an instance of
  :class:`PDTransferModel`; the router treats ``None`` as this.
- ``ocs``: an optical circuit switch. Every instance owns ``ports`` fabric
  ports; a transfer needs one circuit between a port of ``p`` and a port of
  ``d``. A circuit that already connects the pair is reused; otherwise a free
  port on each side is reconfigured, which costs ``reconfig_latency_ns`` and
  can only start once both ports are idle. A circuit carries one transfer at a
  time at ``circuit_bw`` with ``circuit_latency_ns`` of propagation, and is
  congestion-free by construction. With ``setup: proactive`` the circuit is
  requested when prefill *starts*, so the reconfiguration overlaps prefill;
  with ``reactive`` it is requested when prefill ends. ``policy`` decides what
  a reservation may do to a circuit that other requests still need:
  ``greedy`` re-points the port whose circuit frees up soonest, even if that
  circuit has reservations waiting on it (the displaced requests then rebuild
  it at transfer time, which under load cascades); ``wait`` only takes a port
  that is unconnected or whose circuit has no outstanding reservation, defers
  the reservation to transfer time if there is none, and displaces the
  least-waited-on circuit only when a transfer actually has to run.
- ``shared``: a packet fabric reduced to ``links`` FIFO links of
  ``link_bw`` each. A transfer takes the earliest-free link; contention shows
  up as queueing delay. This is the baseline the OCS is compared against.

All times are integer nanoseconds. Bandwidths are GiB/s, the convention
``link_bw`` already uses for the ASTRA-Sim network.
"""

GIB = 2 ** 30


def _bytes_to_ns(nbytes, bw_gib_s):
    if bw_gib_s <= 0:
        raise ValueError("bandwidth must be positive")
    return int(round(nbytes / (bw_gib_s * GIB) * 1e9))


class TransferRecord:
    """What one P/D handoff cost, kept on the request for the summary."""

    __slots__ = ("request_id", "prefill", "decode", "nbytes", "prefill_done",
                 "circuit_ready", "start", "end", "reconfigured")

    def __init__(self, request_id, prefill, decode, nbytes, prefill_done,
                 circuit_ready, start, end, reconfigured):
        self.request_id = request_id
        self.prefill = prefill
        self.decode = decode
        self.nbytes = nbytes
        self.prefill_done = prefill_done
        self.circuit_ready = circuit_ready
        self.start = start
        self.end = end
        self.reconfigured = reconfigured

    @property
    def wait(self):
        """Time the finished KV sat waiting for the fabric."""
        return self.start - self.prefill_done

    @property
    def duration(self):
        return self.end - self.start

    @property
    def handoff_delay(self):
        """Total delay between prefill end and decode admission."""
        return self.end - self.prefill_done


class PDTransferModel:
    """Base class: the calls the router makes, plus the record keeping."""

    name = "base"

    def __init__(self):
        self.records = []

    def routing_cost(self, prefill, decode, now):
        """Estimated extra delay, in ns, a transfer from ``prefill`` to
        ``decode`` reserved now would pay for the fabric. Zero for a fabric
        with no per-pair state; the ``CIRCUIT`` routing policy minimizes it."""
        return 0

    def reserve(self, prefill, decode, now):
        """A request bound for ``decode`` has just started prefill on
        ``prefill``. Models that set up a path proactively act here."""
        return None

    def transfer(self, request_id, prefill, decode, nbytes, now):
        """``prefill`` finished the request's prefill at ``now``. Returns the
        time its KV is resident on ``decode`` and records the transfer."""
        raise NotImplementedError

    # ----------------------------------------------------------------------

    def summary_lines(self):
        recs = self.records
        if not recs:
            return [f"P/D transfer model: {self.name} (no transfers)"]
        n = len(recs)
        waits = [r.wait for r in recs]
        durs = [r.duration for r in recs]
        delays = [r.handoff_delay for r in recs]
        total_bytes = sum(r.nbytes for r in recs)
        lines = [
            f"P/D transfer model: {self.name}",
            f"Transfers: {n}, total KV shipped: {total_bytes / 2**20:.1f} MiB",
            f"Fabric wait (ns)   mean {sum(waits) / n:.0f}  max {max(waits)}",
            f"Transfer time (ns) mean {sum(durs) / n:.0f}  max {max(durs)}",
            f"Handoff delay (ns) mean {sum(delays) / n:.0f}  max {max(delays)}",
        ]
        lines.extend(self._extra_summary())
        return lines

    def _extra_summary(self):
        return []

    def save_records(self, path):
        import csv
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["request id", "prefill instance", "decode instance",
                        "kv_bytes", "prefill_done", "circuit_ready",
                        "transfer_start", "transfer_end", "fabric_wait",
                        "transfer_time", "handoff_delay", "reconfigured"])
            for r in self.records:
                w.writerow([r.request_id, r.prefill, r.decode, r.nbytes,
                            r.prefill_done, r.circuit_ready, r.start, r.end,
                            r.wait, r.duration, r.handoff_delay,
                            int(r.reconfigured)])


class _Port:
    __slots__ = ("owner", "index", "peer", "busy_until")

    def __init__(self, owner, index):
        self.owner = owner
        self.index = index
        self.peer = None          # (instance, port index) at the far end
        self.busy_until = 0       # circuit is carrying bytes or reconfiguring


class OCSTransferModel(PDTransferModel):
    """MEMS-style optical circuit switch between prefill and decode racks."""

    name = "ocs"

    def __init__(self, prefill_instances, decode_instances, reconfig_latency_ns,
                 circuit_bw, circuit_latency_ns=0, ports=1, setup="proactive", policy="greedy"):
        super().__init__()
        if setup not in ("proactive", "reactive"):
            raise ValueError(f"pd_transfer.setup must be 'proactive' or 'reactive', got {setup!r}")
        if policy not in ("greedy", "wait"):
            raise ValueError(f"pd_transfer.policy must be 'greedy' or 'wait', got {policy!r}")
        if ports < 1:
            raise ValueError("pd_transfer.ports must be at least 1")
        self.policy = policy
        self.reconfig_latency_ns = int(reconfig_latency_ns)
        self.circuit_bw = float(circuit_bw)
        self.circuit_latency_ns = int(circuit_latency_ns)
        self.setup = setup
        self.ports = {inst: [_Port(inst, i) for i in range(ports)]
                      for inst in list(prefill_instances) + list(decode_instances)}
        self._prefill_set = set(prefill_instances)
        # (prefill, decode) -> circuit-ready time of a proactive reservation
        # that has not been consumed by a transfer yet.
        self._reserved = {}
        # (prefill, decode) -> reservations made and not yet transferred. The
        # ``wait`` policy reads it to know which circuits are still needed.
        self._outstanding = {}
        self.reconfigurations = 0
        self.reuse_hits = 0
        self.deferred = 0

    # -- circuit bookkeeping -------------------------------------------------

    def _connected_pair(self, prefill, decode):
        for p in self.ports[prefill]:
            if p.peer is not None and p.peer[0] == decode:
                q = self.ports[decode][p.peer[1]]
                return p, q
        return None

    def _pick_port(self, inst, now):
        """The port that can be reconfigured soonest: an idle unconnected one
        first, otherwise the one whose current circuit frees up earliest."""
        ports = self.ports[inst]
        free = [p for p in ports if p.peer is None]
        if free:
            return min(free, key=lambda p: p.busy_until)
        return min(ports, key=lambda p: p.busy_until)

    def _circuit_outstanding(self, port):
        if port.peer is None:
            return 0
        a, b = port.owner, port.peer[0]
        key = (a, b) if a in self._prefill_set else (b, a)
        return self._outstanding.get(key, 0)

    def _pick_port_wait(self, inst, displace):
        """``wait`` policy: an unconnected port, else one whose circuit nobody
        is waiting on, else (only when ``displace``) the circuit with the
        fewest reservations behind it. ``None`` means "nothing may be taken"."""
        ports = self.ports[inst]
        free = [p for p in ports if p.peer is None]
        if free:
            return min(free, key=lambda p: p.busy_until)
        idle = [p for p in ports if self._circuit_outstanding(p) == 0]
        if idle:
            return min(idle, key=lambda p: p.busy_until)
        if not displace:
            return None
        return min(ports, key=lambda p: (self._circuit_outstanding(p), p.busy_until))

    def _tear_down(self, port):
        if port.peer is None:
            return
        far_inst, far_idx = port.peer
        far = self.ports[far_inst][far_idx]
        far.peer = None
        port.peer = None

    def _establish(self, prefill, decode, now, displace=True):
        """Return (ready_time, reconfigured) for a circuit between the pair,
        reusing one if it exists and reconfiguring otherwise. Under the
        ``wait`` policy with ``displace=False`` it returns ``None`` instead of
        taking a port that a reserved circuit still needs."""
        pair = self._connected_pair(prefill, decode)
        if pair is not None:
            p, q = pair
            self.reuse_hits += 1
            return max(now, p.busy_until, q.busy_until), False
        if self.policy == "greedy":
            p = self._pick_port(prefill, now)
            q = self._pick_port(decode, now)
        else:
            p = self._pick_port_wait(prefill, displace)
            q = self._pick_port_wait(decode, displace)
            if p is None or q is None:
                return None
        start = max(now, p.busy_until, q.busy_until)
        ready = start + self.reconfig_latency_ns
        self._tear_down(p)
        self._tear_down(q)
        p.peer = (decode, q.index)
        q.peer = (prefill, p.index)
        p.busy_until = ready
        q.busy_until = ready
        self.reconfigurations += 1
        return ready, True

    # -- router calls --------------------------------------------------------

    def routing_cost(self, prefill, decode, now):
        """What a reservation between the pair would wait for, as the router
        sees it at admission time: nothing if a circuit is up or coming up,
        one reconfiguration if idle ports exist on both sides, and a
        reconfiguration plus the earliest port's remaining work otherwise."""
        pair = self._connected_pair(prefill, decode)
        if pair is not None:
            p, q = pair
            return max(0, max(p.busy_until, q.busy_until) - now)
        res = self._reserved.get((prefill, decode))
        if res is not None:
            return max(0, res[0] - now)
        if self.policy == "greedy":
            p = self._pick_port(prefill, now)
            q = self._pick_port(decode, now)
        else:
            p = self._pick_port_wait(prefill, displace=True)
            q = self._pick_port_wait(decode, displace=True)
        waiting = max(self._circuit_outstanding(p), self._circuit_outstanding(q))
        start = max(now, p.busy_until, q.busy_until)
        # A circuit others are waiting on costs them a rebuild as well; charge
        # one reconfiguration per outstanding reservation so the router prefers
        # a port nobody needs over one somebody does.
        return (start - now) + self.reconfig_latency_ns * (1 + waiting)

    def reserve(self, prefill, decode, now):
        if self.setup != "proactive":
            return None
        key = (prefill, decode)
        self._outstanding[key] = self._outstanding.get(key, 0) + 1
        if key in self._reserved:
            # The pair already has a circuit coming up (or a deferred
            # reservation); this request will share whatever it gets.
            res = self._reserved[key]
            return res[0] if res is not None else None
        res = self._establish(prefill, decode, now, displace=False)
        if res is None:
            # ``wait``: every port is holding a circuit someone is waiting on.
            # Set the circuit up when the transfer runs instead.
            self.deferred += 1
            self._reserved[key] = None
            return None
        self._reserved[key] = res
        return res[0]

    def transfer(self, request_id, prefill, decode, nbytes, now):
        key = (prefill, decode)
        if self._outstanding.get(key, 0) > 0:
            self._outstanding[key] -= 1
        if key in self._reserved:
            res = self._reserved.pop(key)
            pair = self._connected_pair(prefill, decode)
            if res is None or pair is None:
                # Deferred, or the reserved circuit was torn down by a later
                # reservation on a shared port before this transfer ran.
                # Establish it now; a transfer may displace.
                ready, reconfigured = self._establish(prefill, decode, now)
                pair = self._connected_pair(prefill, decode)
            else:
                ready, reconfigured = res
            p, q = pair
            ready = max(ready, p.busy_until, q.busy_until)
        else:
            ready, reconfigured = self._establish(prefill, decode, now)
            p, q = self._connected_pair(prefill, decode)
        start = max(now, ready)
        end = start + _bytes_to_ns(nbytes, self.circuit_bw) + self.circuit_latency_ns
        p.busy_until = end
        q.busy_until = end
        rec = TransferRecord(request_id, prefill, decode, nbytes, now, ready,
                             start, end, reconfigured)
        self.records.append(rec)
        return rec

    def _extra_summary(self):
        return [
            f"Circuit reconfigurations: {self.reconfigurations}, reused circuits: {self.reuse_hits}",
            f"Reconfiguration latency {self.reconfig_latency_ns} ns, circuit {self.circuit_bw:g} GiB/s "
            f"+ {self.circuit_latency_ns} ns, {len(next(iter(self.ports.values())))} port(s) per instance, "
            f"{self.setup} setup, {self.policy} port policy"
            + (f", {self.deferred} reservations deferred to transfer time" if self.policy == "wait" else ""),
        ]


class SharedTransferModel(PDTransferModel):
    """A packet fabric as ``links`` FIFO links; the congested baseline."""

    name = "shared"

    def __init__(self, link_bw, link_latency_ns=0, links=1):
        super().__init__()
        if links < 1:
            raise ValueError("pd_transfer.links must be at least 1")
        self.link_bw = float(link_bw)
        self.link_latency_ns = int(link_latency_ns)
        self.free_at = [0] * int(links)

    def transfer(self, request_id, prefill, decode, nbytes, now):
        idx = min(range(len(self.free_at)), key=lambda i: self.free_at[i])
        start = max(now, self.free_at[idx])
        end = start + _bytes_to_ns(nbytes, self.link_bw) + self.link_latency_ns
        self.free_at[idx] = end
        rec = TransferRecord(request_id, prefill, decode, nbytes, now, start,
                             start, end, False)
        self.records.append(rec)
        return rec

    def _extra_summary(self):
        return [f"Shared links: {len(self.free_at)} x {self.link_bw:g} GiB/s + {self.link_latency_ns} ns"]


def build_pd_transfer_model(kind, cfg, prefill_instances, decode_instances, default_link_bw,
                            default_link_latency):
    """Build the model ``--pd-transfer-model`` names from the cluster config's
    ``pd_transfer`` block. ``shadow`` returns ``None``: the router then keeps
    the historical immediate handoff and the scheduler keeps emitting the
    shadow-rank sends."""
    if kind == "shadow":
        return None
    if not prefill_instances or not decode_instances:
        raise ValueError(f"--pd-transfer-model {kind} needs at least one prefill and one "
                         "decode instance (pd_type) in the cluster config")
    cfg = dict(cfg or {})
    if kind == "ocs":
        if "reconfig_latency_ns" not in cfg:
            raise KeyError("pd_transfer.reconfig_latency_ns is required for --pd-transfer-model ocs")
        return OCSTransferModel(
            prefill_instances, decode_instances,
            reconfig_latency_ns=cfg["reconfig_latency_ns"],
            circuit_bw=cfg.get("circuit_bw", default_link_bw),
            circuit_latency_ns=cfg.get("circuit_latency_ns", default_link_latency),
            ports=int(cfg.get("ports", 1)),
            setup=cfg.get("setup", "proactive"),
            policy=cfg.get("policy", "greedy"),
        )
    if kind == "shared":
        return SharedTransferModel(
            link_bw=cfg.get("link_bw", default_link_bw),
            link_latency_ns=cfg.get("link_latency_ns", default_link_latency),
            links=int(cfg.get("links", 1)),
        )
    raise ValueError(f"Unknown pd transfer model {kind!r}")
