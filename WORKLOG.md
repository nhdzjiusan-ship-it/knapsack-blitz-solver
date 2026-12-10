# Work log — 0/1 Knapsack Blitz solver

Build session: 2026-12-10 ~17:20 SGT. Deadline 2026-12-12 06:00 SGT.
Bounty: `u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313`
($2 total; 1st $1.20 / 2nd $0.50 / 3rd $0.30; entry fee $0).

## Requirements found (live API, 2026-12-10 17:2x SGT)

- `GET https://make.fun/api/competitions?status=open` → bounty record;
  `GET .../<slug>/requirements` → deliverables, checks, how_to_submit.
- Harness `program/v1`, Python 3.13, stdlib only, no network.
- Grader runs `python3 -P -s /bot/main.py` (repo root `main.py`), one
  run per hidden case, executed twice; the two runs must output
  identical bytes; a crash/timeout loses that case alone.
- Input (stdin): first line `T`, then per case a line `N W` followed
  by `N` lines `weight value`. Output: one line per case, the exact
  optimal integer value. Also: only the case's `<id>.in` is present
  read-only at `/input` in the sandbox, so the solver falls back to
  reading a `*.in` file there when stdin is empty.
- Ranking: entries passing every hidden case are timed (CPU time,
  µs, trimmed mean of 5 runs after 1 untimed, fresh 1-CPU container,
  net of a do-nothing null-entry control). Wall/CPU ratio > 1.15 vs
  baseline is refused a time. Top 9 fastest become contenders; a
  later entry passes an earlier one only when faster at 95%
  confidence. No stated per-case time cap or N/W bounds — the brief
  says only "from small to large item counts and capacities".
- Repo rules: ≤ 1 MiB total; source only (no binary / .pyc /
  __pycache__ / lock files / ctypes / cffi / native modules); OSI
  license (MIT here); repo created after 2026-12-08T08:28:40Z;
  README must show the three live make.fun badges with the real
  owner/repo (no `{owner}` placeholders); GitHub About must link
  the bounty page and carry the `makefun` topic; transcripts of the
  building sessions are required (kit `bundle` step, later).
- `handed_over_places: none` — a handed-over session would take no
  paid place, so the transcript bundle must come from a recorded
  session, not a hand-written reconstruction.

## Design decisions

- Single-file `main.py` (stdlib: `sys`, `bisect`; `math`/`time`/`os`
  imported lazily only when needed) — minimal import overhead, since
  the null-entry control only nets out a do-nothing run.
- Adaptive exact dispatch per case, cheapest estimated method first:
  SWAR-packed DP by weight, SWAR-packed DP by value, meet-in-the-
  middle with Pareto pruning (n ≤ 40), branch-and-bound with an
  integer Dantzig bound (last resort). Fallback chain on exception
  (e.g. MemoryError) tries the next method, then greedy.
- SWAR DP: the DP row is one big int, one lane per capacity/value,
  top bit of each lane kept as a guard bit; lane-wise max/min is
  ~12–16 big-int ops per item, done by CPython's C big-int engine.
- Preprocessing (all exact): drop v ≤ 0 items, take zero-weight
  v > 0 items outright, drop items heavier than capacity, take
  everything when it all fits, gcd-scale weights/values.
- Deliberately NOT used: naive item dominance ("lighter and at
  least as valuable ⇒ drop the other") — it is WRONG for 0/1
  knapsack (counterexample: W=9, A=(4,6), B=(5,5); A dominates B
  yet the optimum {A,B}=11 contains B). State-level Pareto pruning
  (used in MITM) is valid and is used.
- BnB is node-capped (2,000,000 nodes) so its output is
  deterministic across the grader's two runs; a 20 s CPU backstop
  sits far above what the node cap can reach. Its bound uses
  ceiling division so it can never prune an optimal branch.

## Bugs found by tests (both in the value DP)

1. Masked-out lanes (< v) were left as 0 in the candidate; 0 is the
   identity for max (weight DP, fine) but NOT for min — the min
   picked 0 and invented free value. Fix: fill masked lanes with
   INF in the candidate.
2. Final extraction took the LOWEST value lane with weight ≤ W
   (the least-significant set guard bit); the answer is the
   HIGHEST such lane. Fix: use the most-significant set guard bit.

## Commands

- `curl -s 'https://make.fun/api/competitions?status=open'` (found bounty)
- `curl -s 'https://make.fun/api/competitions/<slug>/requirements'` (rules)
- `curl -s 'https://make.fun/skill.md'` → /tmp/makefun-skill.md (v1.5.366)
- `PYTHONDONTWRITEBYTECODE=1 python3 tests/test_solver.py --bench`

## Test results

- Edge cases: 22 passed (n=0, W=0, zero-weight/value/negative items,
  duplicates, ties, dominance-trap cases, huge weights/values, gcd).
- Random small vs brute force: 400 passed (n ≤ 16, W ≤ 60, weights
  0–20, values −5–30, incl. zero/negative values).
- Random medium vs brute force: 60 passed (n 17–22, W 50–500).
- Random larger vs plain list DP: 40 passed (n 30–120, W 200–3000).
- CLI: T=1 and T=3 batches, deterministic across two runs.
  (Two hand-written expectations in the CLI test were my own
  arithmetic slips — 19→21 and 100→103, 13→12 — the solver was
  right in each case; expectations corrected.)
- `_MAX_DP_SECONDS` raised 15 → 25 after calibration: the DP time
  estimate runs ~1.7× above measured time, so a 25 s estimate is
  ~15 s of real work; only above that is branch-and-bound tried
  first (a DP that slow is likely an instance meant for BnB/MITM).
  - weight DP n=100, W=19,197: 12.0 ms; n=50, W=11,214: 3.3 ms;
    n=1000, W=10,000: 60.9 ms; n=2000, W=49,159: 857.6 ms.
    (Two early runs at W=100,000 / 1,000,000 read 0.0 ms only
    because total weight fit the capacity — the take-all shortcut
    fired, not the DP; re-run with W ≈ 40% of total weight.)
  - value DP n=100, S≈1000, W=3,000,000: 1.1 ms.
  - MITM n=34, W=10^13: 0.6 ms.
  - BnB n=100, W=10^10 (random): 1.2 ms; n=60, W=10^7
    (correlated values v = w + [0,10]): 1362.8 ms.
  - Calibration: 1.04–1.25 ns per big-int limb-op (constant set
    to 1.5); MITM subset estimate kept at a conservative 120 ns
    (worst case; pruning usually makes it far faster).
  - Correlated cross-check: BnB == MITM on 30 random small
    correlated instances (n 10–20, W=10^7).
  - Dispatch sanity: medium W → weight DP; small S → value DP;
    huge W + small n → MITM; huge W + large n → BnB.
  - Empty-case process wall: 2.8 ms (incl. interpreter start).
- Final full run after the threshold change (2026-12-10 17:35 SGT):
  edge 22, random small 400, random medium 60, random vs list-DP 40,
  CLI determinism — ALL TESTS PASSED; dispatch re-verified in all
  four regimes (weight DP / value DP / MITM / BnB).
- Final tree: 5 files, 30,311 bytes total (cap is 1 MiB); no
  __pycache__ / .pyc / binary files; main.py parses clean.

## Still to do before submission (not this build step)

1. Get the user's make.fun username and GitHub username.
2. Create the make.fun account (Google sign-in as
   nhdzjiusan@gmail.com — NOT the saved mufengxzm@gmail.com login
   that failed on 2026-11-24) and link the GitHub account + the
   Solana wallet EwiMeAbH3vC7dMVqniripbdJZr8uqY7SnSrfZF9eRb37.
3. Create a NEW public GitHub repo (after 2026-12-08T08:28:40Z),
   push main.py + README.md + LICENSE + tests/ + WORKLOG.md.
4. Fill `{owner}`/`{repo}` in README.md badges; set the repo About
   (website = bounty page, topics makefun, ai-agents, bounties)
   per requirements `how_to_submit.repo_about.gh`.
5. Run the kit checks + bundle step
   (`node cli/makefun.mjs check` / `bundle`) from the unpacked kit,
   fix anything it names.
6. Submit with the user's confirmation of bounty, repo and commit;
   the entry message is signed with the wallet on the account.

## Fix 2026-12-10 ~17:56 SGT — graded I/O is file-based (kit check pass)

While running the kit checks, the kit's own rules (competition.yaml,
"Entries read a file and write a file, not standard input and
output") showed the entry had a fatal I/O mismatch: main.py only
printed answers to stdout, but the grader closes stdin, does not
read stdout, and expects answers in /output/<id>.out. A stdout-only
program scores zero; "reading standard input" is listed among the
bugs that fail hidden tests.

Fix (local copy only; needs a new commit before submitting):
- `_read_input()` now returns (tokens, input_name) and tolerates a
  closed stdin (falls through to /input).
- `main()` still prints to stdout, and when the batch came from
  /input/<id>.in it also writes the same answers to
  /output/<id>.out (creating /output if needed).
- Docstring and README "Input / output" updated to describe the
  file-based graded I/O first, stdin/stdout as the local run mode.
- Removed a stray `__pycache__/main.cpython-312.pyc` from the local
  copy (created by a local test run; must never be committed —
  the checks refuse compiled code).

Not verified by re-running the tests or the kit's local grader in
this session (kit execution was blocked by a runtime
execution-risk check on the downloaded kit content); re-run the
test suite and the kit's local grade before pushing the new commit.
