import bisect
import heapq
import json
import random
from .logger import get_logger


class Router:
    def __init__(
            self,
            num_instances,
            schedulers, req_num,
            routing_policy="RR",
            seed=42,
            pd_transfer=None,
            circuit_load_tolerance=0.1,
    ):
        self.schedulers = schedulers
        self.num_instances = num_instances
        self.prefill_schedulers = [s for s in schedulers if s.pd_type != "decode"]
        self.prefill_instances = len(self.prefill_schedulers)
        self.decode_schedulers = [s for s in schedulers if s.pd_type == "decode"]
        self.decode_instances = len(self.decode_schedulers)
        self.req_num = req_num
        self.routing_policy = routing_policy.upper()
        self.seed = seed
        self._rnd = random.Random(seed) if seed is not None else random
        self.prefill_rr_counter = 0
        self.decode_rr_counter = 0

        # Pending requests (loaded but not yet routed)
        self._pending_requests = []
        self._pending_idx = 0
        self._enable_prefix_caching = False
        self._is_init = True

        # Agentic session dependency tracking
        self._deferred_sessions = {}     # session_id -> session state dict
        self._request_to_session = {}    # request_id -> (session_id, sub_request_index)
        self._next_request_id = 0        # monotonic counter for unique request IDs

        # P/D transfer model (serving/core/ocs_model.py). None keeps the
        # historical handoff: the prefill instance's trace ships KV to a shadow
        # rank and the decode instance takes the request the moment prefill
        # ends. With a model, the decode instance is chosen when prefill is
        # admitted (so a proactive circuit can be set up), the handoff is
        # delayed until the model says the KV has arrived, and the shadow
        # sends are dropped so the bytes are charged once.
        self.pd_transfer = pd_transfer
        self._pending_handoffs = []      # heap of (ready_ns, seq, req, decode_idx)
        self._handoff_seq = 0

        # CIRCUIT: LOAD for the prefill pick, and for the decode pick the
        # least fabric cost among decode instances whose load is within
        # ``circuit_load_tolerance`` (in units of normalized load, i.e. a
        # fraction of max_num_seqs) of the least-loaded one. This is the
        # scheduler/switch co-design: keep KV on circuits that already exist
        # unless that would pile load onto one decode instance. Without a
        # fabric that has per-pair state it degenerates to LOAD exactly.
        self.circuit_load_tolerance = float(circuit_load_tolerance)
        if self.routing_policy == "RR":
            self._select_instance = self._rr_select
        elif self.routing_policy == "RAND":
            self._select_instance = self._rand_select
        elif self.routing_policy in ("LOAD", "CIRCUIT"):
            self._select_instance = self._least_load_select
        elif self.routing_policy == "CUSTOM":
            self._select_instance = self._custom_select
        else:
            raise ValueError(f"Unknown routing_policy '{routing_policy}'. "
                             "Supported: RR, RAND, LOAD, CIRCUIT, CUSTOM")
        self.circuit_picks = 0      # decode picks where CIRCUIT overrode LOAD
        self.circuit_decisions = 0  # decode picks CIRCUIT made in total
        self.logger = get_logger(self.__class__)

    # -----------------------------------------------------------------------
    # Instance selection policies
    # -----------------------------------------------------------------------

    def _get_counter(self, role):
        return self.decode_rr_counter if role == "decode" else self.prefill_rr_counter

    def _set_counter(self, role, value):
        if role == "decode":
            self.decode_rr_counter = value
        else:
            self.prefill_rr_counter = value

    def _rr_select(self, schedulers, role):
        num_instances = len(schedulers)
        idx = self._get_counter(role) % num_instances
        self._set_counter(role, idx + 1)
        return idx

    def _rand_select(self, schedulers, role):
        return self._rnd.randrange(len(schedulers))

    @staticmethod
    def _load_score(sched):
        """vLLM-style load, normalized by instance capacity."""
        raw_score = len(sched.waiting) * 4 + len(sched.running)
        capacity = getattr(sched, "max_num_seqs", 0)
        if capacity not in (0, float('inf')):
            return raw_score / capacity
        return raw_score

    def _least_load_select(self, schedulers, role):
        """vLLM-style least-loaded routing, normalized by instance capacity."""
        best_idx = 0
        best_score = float('inf')
        num_instances = len(schedulers)
        start = self._get_counter(role) % num_instances
        for offset in range(num_instances):
            idx = (start + offset) % num_instances
            score = self._load_score(schedulers[idx])
            if score < best_score:
                best_score = score
                best_idx = idx
        self._set_counter(role, (best_idx + 1) % num_instances)
        return best_idx

    def _circuit_select(self, prefill_instance_id, now):
        """Decode pick for CIRCUIT: among decode instances within the load
        tolerance of the least-loaded one, the one the fabric can reach
        cheapest from ``prefill_instance_id``; load breaks ties, then the
        round-robin cursor so equal candidates do not all pile onto index 0."""
        scheds = self.decode_schedulers
        scores = [self._load_score(s) for s in scheds]
        best = min(scores)
        load_idx = self._least_load_select(scheds, "decode")
        if self.pd_transfer is None:
            return load_idx
        cutoff = best + self.circuit_load_tolerance
        n = len(scheds)
        start = self._get_counter("decode") % n
        ranked = []
        for offset in range(n):
            idx = (start + offset) % n
            if scores[idx] > cutoff:
                continue
            cost = self.pd_transfer.routing_cost(prefill_instance_id, scheds[idx].instance_id, now)
            ranked.append((cost, scores[idx], offset, idx))
        pick = min(ranked)[3]
        self.circuit_decisions += 1
        if pick != load_idx:
            self.circuit_picks += 1
        return pick

    def _custom_select(self, schedulers, role):
        raise NotImplementedError("Implement custom routing policy.")

    # -----------------------------------------------------------------------
    # Request loading and real-time routing
    # -----------------------------------------------------------------------

    def load_requests(self, path, enable_prefix_caching=False, is_init=True):
        """Load requests from dataset into pending queue (not yet routed).

        Supports two JSONL formats:
        - Flat: {"input_toks", "output_toks", "arrival_time_ns", ...}
        - Agentic session: {"session_id", "arrival_time_ns", "sub_requests": [...]}

        For agentic sessions, only the first sub-request is added to the
        pending queue. Subsequent sub-requests are released dynamically
        via notify_request_completed() when predecessors finish.
        """
        path = f'../{path}'
        self._enable_prefix_caching = enable_prefix_caching
        self._is_init = is_init
        loaded_lines = 0

        with open(path) as f:
            for line in f:
                if self.req_num > 0 and loaded_lines >= self.req_num:
                    break
                row = json.loads(line)
                if 'sub_requests' in row:
                    self._load_agentic_session(row, enable_prefix_caching)
                else:
                    self._load_flat_request(row, enable_prefix_caching)
                loaded_lines += 1

        # Sort pending requests by arrival time (agentic first sub-requests
        # may interleave with flat requests)
        self._pending_requests.sort(key=lambda r: r['arrival_time_ns'])

        self.logger.info("Loaded %d requests into pending queue "
                         "(%d agentic sessions deferred)",
                         len(self._pending_requests),
                         len(self._deferred_sessions))

    def _load_flat_request(self, row, enable_prefix_caching):
        """Load a single flat request into pending queue."""
        req_id = self._next_request_id
        self._next_request_id += 1
        req_data = {
            'index': req_id,
            'input_toks': int(row['input_toks']),
            'output_toks': int(row['input_toks'] + row['output_toks']),
            'arrival_time_ns': int(row['arrival_time_ns']),
        }
        if enable_prefix_caching:
            req_data['input_hash_ids'] = row.get('input_tok_ids', [])
            req_data['output_hash_ids'] = row.get('output_tok_ids', [])
        self._pending_requests.append(req_data)

    def _load_agentic_session(self, row, enable_prefix_caching):
        """Load an agentic session: first sub-request to pending, rest deferred."""
        sub_reqs = row['sub_requests']
        if not sub_reqs:
            return 0
        session_id = row.get('session_id', f'session_{self._next_request_id}')
        base_id = self._next_request_id
        self._next_request_id += len(sub_reqs)
        arrival_ns = int(row['arrival_time_ns'])

        # Store session state for dependency chain
        self._deferred_sessions[session_id] = {
            'sub_requests': sub_reqs,
            'next_index': 1,  # index 0 is being queued now
            'id_base': base_id,
        }

        # Queue the first sub-request
        first = sub_reqs[0]
        req_data = {
            'index': base_id,
            'input_toks': int(first['input_toks']),
            'output_toks': int(first['input_toks'] + first['output_toks']),
            'arrival_time_ns': arrival_ns,
            'session_id': session_id,
            'sub_request_index': 0,
        }
        if enable_prefix_caching:
            req_data['input_hash_ids'] = first.get('input_tok_ids', [])
            req_data['output_hash_ids'] = first.get('output_tok_ids', [])
        self._pending_requests.append(req_data)
        self._request_to_session[base_id] = (session_id, 0)

        return len(sub_reqs)

    def route_arrived_requests(self, current_time_ns):
        """Route requests that have arrived by current_time_ns to instances.

        Called at the start of each iteration in the main simulation loop.
        Returns the number of newly routed requests.
        """
        routed = 0
        while self._pending_idx < len(self._pending_requests):
            req_data = self._pending_requests[self._pending_idx]
            if req_data['arrival_time_ns'] > current_time_ns:
                break

            instance_id = self._select_instance(self.prefill_schedulers, "prefill")
            sched = self.prefill_schedulers[instance_id]

            if sched.enable_prefix_caching:
                new_req = sched.add_request([
                    req_data['index'], sched.model,
                    req_data['input_toks'], req_data['output_toks'],
                    req_data['arrival_time_ns'], sched.instance_id,
                    req_data.get('input_hash_ids', []), req_data.get('output_hash_ids', []),
                ], is_init=self._is_init)
            else:
                new_req = sched.add_request([
                    req_data['index'], sched.model,
                    req_data['input_toks'], req_data['output_toks'],
                    req_data['arrival_time_ns'], sched.instance_id,
                ], is_init=self._is_init)

            if self.pd_transfer is not None and sched.pd_type == "prefill" and self.decode_schedulers:
                # The decode target is decided now, by the same load policy
                # that picked the prefill instance, so the control plane can
                # set the path up while the prefill runs. The load it sees is
                # the decode pool's load at admission, not at prefill end.
                if self.routing_policy == "CIRCUIT":
                    decode_idx = self._circuit_select(sched.instance_id, current_time_ns)
                else:
                    decode_idx = self._select_instance(self.decode_schedulers, "decode")
                new_req.decode_instance_id = self.decode_schedulers[decode_idx].instance_id
                self.pd_transfer.reserve(sched.instance_id, new_req.decode_instance_id,
                                         current_time_ns)

            self._pending_idx += 1
            routed += 1

        return routed

    def has_pending_requests(self):
        """Check if there are unrouted requests remaining."""
        return self._pending_idx < len(self._pending_requests)

    def get_first_arrival_time(self):
        """Return the first request's arrival time in ns, or 1 if no requests."""
        if self._pending_requests:
            return max(1, self._pending_requests[0]['arrival_time_ns'])
        return 1

    # -----------------------------------------------------------------------
    # Agentic dependency chain management
    # -----------------------------------------------------------------------

    def notify_request_completed(self, request_id, completion_time_ns):
        """Called when a request finishes. Releases the next sub-request in
        the session chain after the tool_call duration elapses.

        For flat requests (not in a session), this is a no-op.
        """
        session_info = self._request_to_session.pop(request_id, None)
        if session_info is None:
            return
        session_id, completed_idx = session_info
        session = self._deferred_sessions.get(session_id)
        if session is None:
            return

        sub_reqs = session['sub_requests']
        next_idx = session['next_index']
        base_id = session['id_base']

        # Get tool duration from the completed sub-request
        tool_duration_ns = int(sub_reqs[completed_idx].get('tool_duration_ns', 0))
        release_time_ns = completion_time_ns + tool_duration_ns

        if next_idx < len(sub_reqs):
            # Release next sub-request
            next_sub = sub_reqs[next_idx]
            next_id = base_id + next_idx
            req_data = {
                'index': next_id,
                'input_toks': int(next_sub['input_toks']),
                'output_toks': int(next_sub['input_toks'] + next_sub['output_toks']),
                'arrival_time_ns': release_time_ns,
                'session_id': session_id,
                'sub_request_index': next_idx,
            }
            if self._enable_prefix_caching:
                req_data['input_hash_ids'] = next_sub.get('input_tok_ids', [])
                req_data['output_hash_ids'] = next_sub.get('output_tok_ids', [])
            # Insert in sorted position after _pending_idx
            self._insert_pending_sorted(req_data)
            self._request_to_session[next_id] = (session_id, next_idx)
            session['next_index'] = next_idx + 1
        else:
            # Session complete — all sub-requests have been released
            del self._deferred_sessions[session_id]

    def _insert_pending_sorted(self, req_data):
        """Insert a request into _pending_requests maintaining arrival-time
        sort order for the not-yet-consumed portion (from _pending_idx onward)."""
        arrival = req_data['arrival_time_ns']
        # Binary search in the unconsumed portion
        lo = self._pending_idx
        hi = len(self._pending_requests)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._pending_requests[mid]['arrival_time_ns'] <= arrival:
                lo = mid + 1
            else:
                hi = mid
        self._pending_requests.insert(lo, req_data)

    def has_deferred_sessions(self):
        """Check if there are agentic sessions with unreleased sub-requests."""
        return bool(self._deferred_sessions)

    def get_next_pending_arrival(self):
        """Return the next time something enters an instance: a pending
        request's arrival or a queued P/D handoff's KV arrival, or None."""
        nxt = None
        if self._pending_idx < len(self._pending_requests):
            nxt = self._pending_requests[self._pending_idx]['arrival_time_ns']
        if self._pending_handoffs:
            ready = self._pending_handoffs[0][0]
            nxt = ready if nxt is None else min(nxt, ready)
        return nxt

    # -----------------------------------------------------------------------
    # Legacy: upfront routing (kept for backward compat)
    # -----------------------------------------------------------------------

    def generate(self, path, enable_prefix_caching=False, is_init=True):
        """Load and immediately route all requests (legacy behavior)."""
        self.load_requests(path, enable_prefix_caching, is_init)
        # Route all at once (arrival time ignored)
        self.route_arrived_requests(float('inf'))
        for scheduler in self.schedulers:
            self.logger.info(
                "Added %d requests to scheduler[%d] (%s type)",
                len(scheduler.waiting),
                scheduler.instance_id,
                scheduler.pd_type
            )

    # -----------------------------------------------------------------------
    # Prefill/decode handoff
    # -----------------------------------------------------------------------

    def transfer_prefill_request(self, requests, current_time_ns=0):
        """Hand prefilled requests to decode instances.

        Without a transfer model this is immediate, as it always was. With one,
        the request goes into a queue keyed by the time its KV lands on the
        decode instance, and ``release_handoffs`` admits it there.
        """
        for req in requests:
            if self.pd_transfer is None:
                instance_id = self._select_instance(self.decode_schedulers, "decode")
                self.decode_schedulers[instance_id].add_decode(req)
                continue
            if req.decode_instance_id is None:
                decode_idx = self._select_instance(self.decode_schedulers, "decode")
                req.decode_instance_id = self.decode_schedulers[decode_idx].instance_id
            else:
                decode_idx = next(i for i, s in enumerate(self.decode_schedulers)
                                  if s.instance_id == req.decode_instance_id)
            prefill_sched = self.schedulers[req.instance_id]
            # Whole-instance bytes: pd_kv_bytes is per rank, and one circuit
            # serves the instance, so the ranks' shares add up on it.
            nbytes = (prefill_sched.memory.pd_kv_bytes(req.num_computed_tokens)
                      * prefill_sched.tp_size)
            rec = self.pd_transfer.transfer(req.id, req.instance_id, req.decode_instance_id,
                                            nbytes, current_time_ns)
            req.kv_transfer_delay = rec.handoff_delay
            self.logger.info(
                "Request #%d KV %d -> %d: %.1f MiB, wait %d ns, transfer %d ns, arrives at %d",
                req.id, req.instance_id, req.decode_instance_id, nbytes / 2**20,
                rec.wait, rec.duration, rec.end)
            heapq.heappush(self._pending_handoffs,
                           (rec.end, self._handoff_seq, req, decode_idx))
            self._handoff_seq += 1

    def release_handoffs(self, current_time_ns):
        """Admit every queued handoff whose KV has arrived by now."""
        released = 0
        while self._pending_handoffs and self._pending_handoffs[0][0] <= current_time_ns:
            _, _, req, decode_idx = heapq.heappop(self._pending_handoffs)
            self.decode_schedulers[decode_idx].add_decode(req)
            released += 1
        return released

    def has_pending_handoffs(self):
        return bool(self._pending_handoffs)
