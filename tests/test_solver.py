"""Tests for main.py: correctness vs brute force, edge cases, benchmarks.

Run:  PYTHONDONTWRITEBYTECODE=1 python3 tests/test_solver.py
(Add --bench for the timing benchmarks.)
"""
import random
import subprocess
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 2)[0])

from main import (  # noqa: E402
    _bnb,
    _greedy,
    _mitm,
    _swar_value,
    _swar_weight,
    solve_case,
)


def brute(items, W):
    best = 0
    n = len(items)
    for mask in range(1 << n):
        w = v = 0
        for i in range(n):
            if mask >> i & 1:
                w += items[i][0]
                v += items[i][1]
        if w <= W and v > best:
            best = v
    return best


def list_dp(items, W):
    dp = [0] * (W + 1)
    for w, v in items:
        if w <= 0:
            continue
        for c in range(W, w - 1, -1):
            nv = dp[c - w] + v
            if nv > dp[c]:
                dp[c] = nv
    return dp[W]


def check_case(items, W, label=""):
    want = brute(items, W)
    got = solve_case(items, W)
    assert got == want, f"solve_case {label}: got {got} want {want} items={items} W={W}"
    # force each exact method (after the same preprocessing solve_case does)
    ws, vs, base = [], [], 0
    for w, v in items:
        if v <= 0:
            continue
        if w <= 0:
            base += v
            continue
        if w > W:
            continue
        ws.append(w)
        vs.append(v)
    if not ws:
        assert base == want, f"preprocess {label}"
        return
    if sum(ws) <= W:
        assert base + sum(vs) == want
        return
    S, TW = sum(vs), sum(ws)
    if (W + 1) * (S.bit_length() + 1) <= (1 << 26):
        g = _swar_weight(ws, vs, W, S)
        assert base + g == want, f"swar_weight {label}: {base+g} != {want}"
    if (S + 1) * ((2 * TW + 1).bit_length() + 1) <= (1 << 26):
        g = _swar_value(ws, vs, W, TW)
        assert base + g == want, f"swar_value {label}: {base+g} != {want}"
    if len(ws) <= 24:
        g = _mitm(ws, vs, W)
        assert base + g == want, f"mitm {label}: {base+g} != {want}"
    g = _bnb(ws, vs, W)
    assert base + g == want, f"bnb {label}: {base+g} != {want}"


def test_edge_cases():
    cases = [
        ([], 10, "n=0"),
        ([], 0, "n=0 W=0"),
        ([(5, 10)], 0, "W=0"),
        ([(5, 10)], 4, "single too heavy"),
        ([(5, 10)], 5, "single fits"),
        ([(0, 7), (5, 10)], 5, "zero-weight positive"),
        ([(0, 0), (0, -3), (5, 10)], 5, "zero-weight zero/negative"),
        ([(3, 0), (5, 10)], 5, "zero-value item"),
        ([(3, -5), (5, 10)], 5, "negative-value item"),
        ([(2, 3), (2, 3), (2, 3)], 4, "duplicates"),
        ([(1, 1)] * 10, 5, "all ones"),
        ([(10, 5), (10, 5), (10, 5)], 25, "ties"),
        ([(4, 6), (5, 5)], 9, "dominance trap: both fit, both optimal"),
        ([(4, 6), (5, 5)], 5, "dominance trap 2"),
        ([(100, 1), (1, 100)], 100, "heavy low-value vs light high-value"),
        ([(7, 10), (7, 10), (7, 10)], 14, "equal weights"),
        ([(3, 4), (4, 5), (5, 6), (6, 7)], 10, "small mixed"),
        ([(2, 3), (3, 4), (4, 5), (5, 8), (9, 10)], 10, "classic"),
        ([(1000000, 5), (2, 3)], 3, "huge weight item"),
        ([(1, 1000000), (2, 3)], 2, "huge value item"),
        ([(6, 10), (10, 1)], 10, "gcd scaling"),
        ([(6, 10), (10, 20), (14, 30)], 20, "gcd scaling 2"),
    ]
    for items, W, label in cases:
        check_case(items, W, label)
    print(f"edge cases: {len(cases)} passed")


def test_random_small(trials=400):
    rng = random.Random(20261210)
    for t in range(trials):
        n = rng.randint(0, 16)
        W = rng.randint(0, 60)
        items = [(rng.randint(0, 20), rng.randint(-5, 30)) for _ in range(n)]
        check_case(items, W, f"random#{t}")
    print(f"random small: {trials} passed")


def test_random_medium(trials=60):
    rng = random.Random(777)
    for t in range(trials):
        n = rng.randint(17, 22)
        W = rng.randint(50, 500)
        items = [(rng.randint(1, 100), rng.randint(1, 100)) for _ in range(n)]
        check_case(items, W, f"medium#{t}")
    print(f"random medium (brute-force verified): {trials} passed")


def test_random_vs_listdp(trials=40):
    """Larger cases: verify SWAR methods against plain list DP."""
    rng = random.Random(4242)
    for t in range(trials):
        n = rng.randint(30, 120)
        W = rng.randint(200, 3000)
        items = [(rng.randint(1, 200), rng.randint(1, 200)) for _ in range(n)]
        want = list_dp(items, W)
        got = solve_case(items, W)
        assert got == want, f"listdp#{t}: {got} != {want}"
    print(f"random vs list-DP: {trials} passed")


def test_cli():
    inp = b"3\n3 10\n5 10\n4 9\n6 12\n0 5\n2 7\n1 100\n2 3\n"
    p1 = subprocess.run([sys.executable, "-B", "main.py"], input=inp,
                        capture_output=True, cwd=__file__.rsplit("/", 2)[0])
    p2 = subprocess.run([sys.executable, "-B", "main.py"], input=inp,
                        capture_output=True, cwd=__file__.rsplit("/", 2)[0])
    assert p1.returncode == 0, p1.stderr.decode()
    assert p1.stdout == p2.stdout, "non-deterministic output"
    assert p1.stdout.decode().split() == ["21", "0", "103"], p1.stdout
    # single case, T=1
    p3 = subprocess.run([sys.executable, "-B", "main.py"], input=b"1\n4 10\n3 4\n4 5\n5 6\n6 7\n",
                        capture_output=True, cwd=__file__.rsplit("/", 2)[0])
    assert p3.stdout.decode().strip() == "12", p3.stdout
    print("CLI: passed (incl. determinism, T=1 and T=3)")


def bench():
    rng = random.Random(99)

    def timed(fn, *args):
        t0 = time.process_time()
        r = fn(*args)
        return time.process_time() - t0, r

    print("\n--- benchmarks (CPython %s, process_time) ---" % sys.version.split()[0])
    # SWAR weight DP, moderate
    items = [(rng.randint(1, 1000), rng.randint(1, 1000)) for _ in range(100)]
    dt, r = timed(solve_case, items, 100000)
    print(f"weight-DP  n=100  W=100000 : {dt*1000:8.1f} ms  ans={r}")
    items = [(rng.randint(1, 100), rng.randint(1, 100)) for _ in range(1000)]
    dt, r = timed(solve_case, items, 10000)
    print(f"weight-DP  n=1000 W=10000  : {dt*1000:8.1f} ms  ans={r}")
    items = [(rng.randint(1, 1000), rng.randint(1, 1000)) for _ in range(50)]
    dt, r = timed(solve_case, items, 1000000)
    print(f"weight-DP  n=50   W=1000000: {dt*1000:8.1f} ms  ans={r}")
    # SWAR value DP: small values, huge weights
    items = [(rng.randint(50000, 100000), rng.randint(1, 20)) for _ in range(100)]
    dt, r = timed(solve_case, items, 3000000)
    print(f"value-DP   n=100  S~1000 W=3e6: {dt*1000:8.1f} ms  ans={r}")
    # MITM: small n, huge W and values
    items = [(rng.randint(10**9, 10**12), rng.randint(10**6, 10**9)) for _ in range(34)]
    dt, r = timed(solve_case, items, 10**13)
    print(f"MITM       n=34   W=1e13     : {dt*1000:8.1f} ms  ans={r}")
    # BnB: large n, huge W (DP infeasible)
    items = [(rng.randint(10**6, 10**9), rng.randint(10**3, 10**6)) for _ in range(100)]
    dt, r = timed(solve_case, items, 10**10)
    print(f"BnB        n=100  W=1e10     : {dt*1000:8.1f} ms  ans={r}")
    # correlated BnB-hard-ish
    items = [(w, w + rng.randint(0, 10)) for w in (rng.randint(10**5, 10**6) for _ in range(60))]
    dt, r = timed(solve_case, items, 10**7)
    print(f"BnB correl n=60   W=1e7      : {dt*1000:8.1f} ms  ans={r}")
    # startup overhead
    t0 = time.process_time()
    subprocess.run([sys.executable, "-B", "main.py"], input=b"1\n0 10\n",
                   capture_output=True, cwd=__file__.rsplit("/", 2)[0])
    print(f"empty-case process wall: {(time.process_time()-t0)*1000:8.1f} ms (incl. interpreter start)")


if __name__ == "__main__":
    test_edge_cases()
    test_random_small()
    test_random_medium()
    test_random_vs_listdp()
    test_cli()
    if "--bench" in sys.argv:
        bench()
    print("ALL TESTS PASSED")
