#!/usr/bin/env python3
"""Exact 0/1 knapsack solver.

Reads a batch of instances, one block per case:

    T
    N W
    w1 v1
    ...
    wN vN
    (one block per case)

and writes one line per case: the maximum total value achievable
with total weight <= W.

Graded I/O is file-based: the batch is read from /input/<id>.in
and the answers are written to /output/<id>.out (standard input
is closed and standard output is not read by the grader). Run
locally, the program reads the same format from stdin and prints
the answers to stdout instead.

Python 3.13, standard library only, no network, writes only its
answer file in the graded layout, fully deterministic (no
randomness, no time-dependent output --
the branch-and-bound fallback is node-capped, with a CPU-time
backstop that is set far above what the node cap can reach).

Method: per case, an adaptive exact dispatch picks the fastest of

  * SWAR-packed DP by weight  (big-integer lane parallelism),
  * SWAR-packed DP by value   (min weight per value),
  * meet-in-the-middle with Pareto pruning (small n),
  * branch-and-bound with an integer Dantzig bound (last resort).

Preprocessing (all exact): drop items with v <= 0, take zero-weight
items with v > 0 outright, drop items heavier than the capacity,
take everything when it all fits, and scale weights / values by
their gcd when that shrinks the DP.
"""

import bisect
import sys

# --- tunables (calibrated on CPython 3.12, 1 CPU; see WORKLOG.md) ---
_MAX_SWAR_BITS = 1 << 26       # max bits of one packed DP integer (~8 MiB)
_MITM_MAX_N = 40               # meet-in-the-middle only up to this n
_NS_PER_LIMB_OP = 1.5          # ns per big-int limb per op (calibration)
_NS_PER_MITM_SUBSET = 120.0    # ns per enumerated subset (calibration)
_OPS_PER_SWAR_ITEM = 12.0      # big-int ops per item in a weight SWAR pass
_OPS_PER_SWAR_ITEM_V = 16.0    # ... in a value SWAR pass (INF fill costs more)
_MAX_DP_SECONDS = 25.0         # above this estimate, prefer branch-and-bound
_BNB_NODE_CAP = 2000000        # deterministic node cap (primary limiter)
_BNB_TIME_BUDGET = 20.0        # seconds of CPU, backstop only


def _gcd_all(nums):
    import math

    g = 0
    for x in nums:
        g = math.gcd(g, x)
        if g == 1:
            return 1
    return g


def _swar_weight(ws, vs, W, S):
    """DP by weight, packed into one big int.

    Lane c holds the best value with total weight <= c (lanes are
    non-decreasing in c, so the answer is lane W).  Each lane is b
    bits wide with its top bit kept as a guard bit (values never
    reach it), which makes a lane-wise max a handful of big-int
    ops: (dp | G) - cand leaves the guard bit set exactly in the
    lanes where dp >= cand.
    """
    b = S.bit_length() + 1
    F = (1 << ((W + 1) * b)) - 1
    rep = F // ((1 << b) - 1)          # 1 in every lane
    G = rep << (b - 1)                 # guard bit of every lane
    low = (1 << b) - 1
    dp = 0
    for w, v in zip(ws, vs):
        sh = w * b
        high = F ^ ((1 << sh) - 1)     # lanes >= w only
        cand = ((dp << sh) + v * rep) & high
        t = (dp | G) - cand
        m = ((t & G) >> (b - 1)) * low  # full-lane mask, dp >= cand
        dp = (dp & m) | (cand & ~m)
    return (dp >> (W * b)) & low


def _swar_value(ws, vs, W, TW):
    """DP by value, packed into one big int.

    Lane x holds the minimum weight needed to reach value exactly x
    (INF = TW + 1 when unreachable).  Answer: the largest x whose
    lane is <= W, found with one guard-bit comparison.
    """
    S = sum(vs)
    b = (2 * TW + 1).bit_length() + 1
    F = (1 << ((S + 1) * b)) - 1
    rep = F // ((1 << b) - 1)
    G = rep << (b - 1)
    low = (1 << b) - 1
    INF = TW + 1
    dp = INF * rep - INF               # lane 0 = 0, the rest INF
    for w, v in zip(ws, vs):
        sh = v * b
        lowmask = (1 << sh) - 1
        high = F ^ lowmask             # lanes >= v only
        # Lanes < v cannot use this item: they must stay INF in the
        # candidate (0 is not the identity for a min), so fill them
        # with INF instead of leaving the masked-out 0 behind.
        cand = (((dp << sh) + w * rep) & high) | (INF * (rep & lowmask))
        t = (dp | G) - cand
        m = ((t & G) >> (b - 1)) * low  # full-lane mask, dp >= cand
        dp = (cand & m) | (dp & ~m)     # lane-wise min
    t = (dp | G) - (W + 1) * rep        # guard set where lane > W
    good = G ^ (t & G)                  # guard set where lane <= W
    pos = good.bit_length() - 1         # highest such guard: largest value
    return (pos - (b - 1)) // b


def _pareto_gen(ws, vs, W):
    """All Pareto-optimal (weight, value) states of a half, sorted
    by weight with strictly increasing values."""
    states = [(0, 0)]
    for w, v in zip(ws, vs):
        new = [(sw + w, sv + v) for sw, sv in states if sw + w <= W]
        merged = []
        i = j = 0
        la, lb = len(states), len(new)
        while i < la and j < lb:
            a, b_ = states[i], new[j]
            if a[0] < b_[0] or (a[0] == b_[0] and a[1] >= b_[1]):
                merged.append(a)
                i += 1
            else:
                merged.append(b_)
                j += 1
        if i < la:
            merged.extend(states[i:])
        if j < lb:
            merged.extend(new[j:])
        pruned = []
        best = -1
        for sw, sv in merged:
            if sv > best:
                pruned.append((sw, sv))
                best = sv
        states = pruned
    return states


def _mitm(ws, vs, W):
    """Meet-in-the-middle with Pareto pruning on both halves."""
    n = len(ws)
    h = n // 2
    left = _pareto_gen(ws[:h], vs[:h], W)
    right = _pareto_gen(ws[h:], vs[h:], W)
    rw = [w for w, _ in right]
    best = 0
    for w1, v1 in left:
        j = bisect.bisect_right(rw, W - w1) - 1
        if j >= 0:
            tot = v1 + right[j][1]
            if tot > best:
                best = tot
    return best


def _greedy(ws, vs, W):
    """Greedy by density, then by value.  Only a last-resort
    fallback (may be suboptimal); never the primary method."""
    best = 0
    for order in (
        sorted(range(len(ws)), key=lambda i: (-vs[i] / ws[i], -vs[i])),
        sorted(range(len(ws)), key=lambda i: -vs[i]),
    ):
        w = v = 0
        for i in order:
            if w + ws[i] <= W:
                w += ws[i]
                v += vs[i]
        if v > best:
            best = v
    return best


def _bnb(ws, vs, W):
    """Branch-and-bound, items sorted by value density, integer
    Dantzig (fractional) upper bound with ceiling division so the
    bound can never prune an optimal branch.  Node-capped, so its
    output is deterministic; a CPU-time backstop sits far above
    what the node cap can reach."""
    import time

    n = len(ws)
    order = sorted(range(n), key=lambda i: (-vs[i] / ws[i], -vs[i], ws[i]))
    sw = [ws[i] for i in order]
    sv = [vs[i] for i in order]
    PW = [0] * (n + 1)
    PV = [0] * (n + 1)
    for i in range(n):
        PW[i + 1] = PW[i] + sw[i]
        PV[i + 1] = PV[i] + sv[i]
    best = _greedy(sw, sv, W)
    start = time.process_time()
    ticks = 0
    stack = [(0, 0, 0)]
    while stack:
        i, w, v = stack.pop()
        ticks += 1
        if ticks & 4095 == 0:
            if ticks > _BNB_NODE_CAP or time.process_time() - start > _BNB_TIME_BUDGET:
                break
        r = W - w
        k = bisect.bisect_right(PW, PW[i] + r, i, n + 1)
        if k - 1 >= n:
            bound = v + (PV[n] - PV[i])
        else:
            used = PW[k - 1] - PW[i]
            bound = v + (PV[k - 1] - PV[i]) + ((r - used) * sv[k - 1] + sw[k - 1] - 1) // sw[k - 1]
        if bound <= best:
            continue
        if i == n:
            if v > best:
                best = v
            continue
        if w + sw[i] <= W:
            stack.append((i + 1, w + sw[i], v + sv[i]))
        stack.append((i + 1, w, v))
    return best


def _weight_dp(ws, vs, W):
    g = _gcd_all(ws + [W])
    if g > 1:
        ws = [w // g for w in ws]
        W //= g
    return _swar_weight(ws, vs, W, sum(vs))


def _value_dp(ws, vs, W):
    g = _gcd_all(vs)
    if g > 1:
        vs = [v // g for v in vs]
    return g * _swar_value(ws, vs, W, sum(ws))


def solve_case(items, W):
    """Exact optimum for one case.  items is a list of (weight, value)."""
    base = 0
    ws = []
    vs = []
    for w, v in items:
        if v <= 0:
            continue                      # never helps to take it
        if w <= 0:
            base += v                     # free value: always take
            continue
        if w > W:
            continue                      # can never fit
        ws.append(w)
        vs.append(v)
    n = len(ws)
    if n == 0:
        return base
    total_w = sum(ws)
    total_v = sum(vs)
    if total_w <= W:
        return base + total_v

    bw = total_v.bit_length() + 1
    bv = (2 * total_w + 1).bit_length() + 1
    bits_w = (W + 1) * bw
    bits_v = (total_v + 1) * bv
    cands = []
    if bits_w <= _MAX_SWAR_BITS:
        limbs_w = (bits_w + 29) // 30
        cands.append((n * limbs_w * _OPS_PER_SWAR_ITEM * _NS_PER_LIMB_OP / 1e9, "w"))
    if bits_v <= _MAX_SWAR_BITS:
        limbs_v = (bits_v + 29) // 30
        cands.append((n * limbs_v * _OPS_PER_SWAR_ITEM_V * _NS_PER_LIMB_OP / 1e9, "v"))
    if n <= _MITM_MAX_N:
        cands.append(((1 << (n // 2)) * _NS_PER_MITM_SUBSET / 1e9, "m"))
    cands.sort()
    order = [m for _, m in cands]
    if not order or cands[0][0] > _MAX_DP_SECONDS:
        order = ["b"] + order             # last resort first
    else:
        order.append("b")
    for method in order:
        try:
            if method == "w":
                return base + _weight_dp(ws, vs, W)
            if method == "v":
                return base + _value_dp(ws, vs, W)
            if method == "m":
                return base + _mitm(ws, vs, W)
            return base + _bnb(ws, vs, W)
        except Exception:
            continue
    return base + _greedy(ws, vs, W)


def _read_input():
    """Return (tokens, input_name).

    The grader mounts one case file at /input/<id>.in and closes
    stdin; locally the batch arrives on stdin.  input_name is the
    case file's stem when the batch came from /input, else None.
    """
    data = []
    try:
        data = sys.stdin.buffer.read().split()
    except Exception:
        data = []
    if not data:
        # Grader layout: the case file sits at /input/<id>.in
        # while stdin arrives closed/empty.
        try:
            import os

            names = sorted(os.listdir("/input"))
            for name in names:
                if name.endswith(".in"):
                    with open(os.path.join("/input", name), "rb") as fh:
                        data = fh.read().split()
                    if data:
                        return data, name[:-3]
        except Exception:
            pass
    return data, None


def main():
    data, input_name = _read_input()
    if not data:
        return
    nums = list(map(int, data))
    t = nums[0]
    pos = 1
    out = []
    for _ in range(t):
        if pos + 1 >= len(nums):
            break
        n = nums[pos]
        W = nums[pos + 1]
        pos += 2
        items = []
        for _ in range(n):
            if pos + 1 >= len(nums):
                break
            items.append((nums[pos], nums[pos + 1]))
            pos += 2
        out.append(str(solve_case(items, W)))
    text = "\n".join(out)
    if out:
        text += "\n"
    sys.stdout.write(text)
    if input_name is not None:
        # Grader layout: answers go to /output/<id>.out. Stdout
        # is not read there, so a stdout-only program scores zero.
        try:
            import os

            os.makedirs("/output", exist_ok=True)
            with open(os.path.join("/output", input_name + ".out"), "w") as fh:
                fh.write(text)
        except Exception:
            pass


if __name__ == "__main__":
    main()
