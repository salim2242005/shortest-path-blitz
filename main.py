# Shortest Path Blitz: Fastest Solver Wins
# Entry for make.fun bounty u-hamsyh-shortest-path-blitz-fastest-solver-wins-2c8a95d6
# Python 3.13, standard library only, no network, no randomness.
#
# The entry reads one case from /input/<id>.in (the only file in /input)
# and writes its answers to /output/<id>.out, as RULES.txt requires
# (stdin is closed and stdout is not read). For local testing, if there
# is no /input directory it falls back to reading stdin / writing stdout.
#
# Task: for each query (s, t), the least total weight of a directed path
# from s to t, or -1 if t is unreachable. Exact integers (answers can
# pass 2**53), weights 0..10**12, zero-weight edges and cycles allowed,
# parallel edges allowed, s may equal t (answer 0).
#
# Speed design (scoring is least CPU time among entries that pass every
# hidden test; caps are 1.65 s on eight hidden tests, 1.2 s on the edge
# graphs, 0.6 s on the no-edge test, interpreter start included):
#   - one C-speed parse of the whole input (json C scanner over the
#     bytes with separators turned into commas);
#   - CSR adjacency (flat `to` / `w` arrays, `start` offsets) built in
#     two linear passes, so neighbour iteration is a tight range loop;
#   - Dijkstra once per distinct source, stopping as soon as every
#     target asked from that source is settled (the reference does the
#     same); duplicate (s, t) pairs answered from a cache;
#   - packed heap keys (dist << 15 | node, N < 2**15) so the heap holds
#     plain ints instead of tuples;
#   - timestamped distance array, so a new source costs O(reached)
#     instead of O(N) initialisation (the many-sources test has 291
#     sources over ~18k nodes).
# Zero-weight edges are handled by plain Dijkstra (all weights are
# non-negative, so the algorithm stays correct); self-loops are dropped
# while building the graph (a self-loop can never shorten a path, since
# its weight is >= 0 and the node is already settled at its distance).

import gc
import json
import os
import sys
from heapq import heappop, heappush

# ---------------------------------------------------------------- IO

# bytes.translate table: separators (space, tab, CR, LF) -> comma, so the
# whole input becomes a JSON array literal for the C scanner.
_TR = bytes.maketrans(b" \t\r\n", b",,,,")


def read_batch():
    in_dir = "/input"
    if os.path.isdir(in_dir):
        names = [n for n in os.listdir(in_dir) if n.endswith(".in")]
        names.sort()
        with open(os.path.join(in_dir, names[0]), "rb") as f:
            return f.read(), names[0][:-3]
    return sys.stdin.buffer.read(), None


def write_answers(answers, stem):
    text = "\n".join(str(a) for a in answers) + "\n"
    if stem is None:
        sys.stdout.write(text)
        return
    os.makedirs("/output", exist_ok=True)
    with open("/output/" + stem + ".out", "w") as f:
        f.write(text)


def parse_ints(data):
    """Parse every decimal integer in `data` (bytes) into a list of ints.

    The json C scanner parses the numbers; fall back to the plain split
    route if anything about the input defeats it.
    """
    try:
        # strip trailing whitespace first: a trailing separator would
        # become a trailing comma, which is not valid JSON
        return json.loads(b"[" + data.strip().translate(_TR) + b"]")
    except Exception:
        return list(map(int, data.split()))


# ---------------------------------------------------------------- solver

def solve(nums):
    n = nums[0]
    m = nums[1]
    q = nums[2]
    pos = 3

    # --- build CSR adjacency, dropping self-loops (never useful) ---
    out_deg = [0] * n
    eu = [0] * m
    ev = [0] * m
    ew = [0] * m
    kept = 0
    max_w = 0
    for _ in range(m):
        u = nums[pos]
        v = nums[pos + 1]
        w = nums[pos + 2]
        pos += 3
        if u == v:
            continue
        eu[kept] = u
        ev[kept] = v
        ew[kept] = w
        if w > max_w:
            max_w = w
        out_deg[u] += 1
        kept += 1
    m = kept

    start = [0] * (n + 1)
    for i in range(n):
        start[i + 1] = start[i] + out_deg[i]
    to = [0] * m
    wt = [0] * m
    fill = start[:-1][:]
    for i in range(m):
        u = eu[i]
        j = fill[u]
        fill[u] = j + 1
        to[j] = ev[i]
        wt[j] = ew[i]

    # --- group queries by source; s == t answers itself; cache pairs ---
    answers = [-1] * q
    by_src = {}
    pair_cache = {}
    for qi in range(q):
        s = nums[pos]
        t = nums[pos + 1]
        pos += 2
        if s == t:
            answers[qi] = 0
            continue
        key = (s, t)
        hit = pair_cache.get(key)
        if hit is not None:
            answers[qi] = hit
            continue
        lst = by_src.get(s)
        if lst is None:
            by_src[s] = [(t, qi)]
        else:
            lst.append((t, qi))

    if not by_src:
        return answers

    INF = 1 << 62
    dist = [0] * n
    seen = [0] * n
    token = 0
    SHIFT = 15
    MASK = (1 << SHIFT) - 1
    # Dial's bucket algorithm when every weight is 0, 1 or 2 (the
    # many-ties test): bucket lists replace the heap, so a relaxation
    # is a list append instead of a heap push. Bucket count stays
    # small because the farthest distance is at most 2 * (n - 1), and
    # the bucket list only ever extends ~2 past the distance being
    # processed. Every other case uses the packed-key heap below.
    use_dial = max_w <= 2

    for s, qlist in by_src.items():
        token += 1
        # distinct targets of this source and where each answer goes
        targets = {}
        for t, qi in qlist:
            lst = targets.get(t)
            if lst is None:
                targets[t] = [qi]
            else:
                lst.append(qi)
        remaining = len(targets)

        dist[s] = 0
        seen[s] = token
        if use_dial:
            buckets = [[s]]
            cur = 0
            inbuckets = 1
            while inbuckets and remaining:
                while cur >= len(buckets) or not buckets[cur]:
                    cur += 1
                    if cur >= len(buckets):
                        break
                if cur >= len(buckets):
                    break
                bucket = buckets[cur]
                while bucket:
                    u = bucket.pop()
                    inbuckets -= 1
                    if seen[u] != token or dist[u] != cur:
                        continue
                    hit = targets.get(u)
                    if hit is not None:
                        for qi in hit:
                            answers[qi] = cur
                            pair_cache[(s, u)] = cur
                        remaining -= 1
                        if not remaining:
                            break
                    base = start[u]
                    end = start[u + 1]
                    for ei in range(base, end):
                        v = to[ei]
                        nd = cur + wt[ei]
                        if seen[v] != token or nd < dist[v]:
                            dist[v] = nd
                            seen[v] = token
                            while len(buckets) <= nd:
                                buckets.append([])
                            buckets[nd].append(v)
                            inbuckets += 1
                if not remaining:
                    break
            continue

        heap = [(0 << SHIFT) | s]
        push = heappush
        pop = heappop
        while heap and remaining:
            code = pop(heap)
            d = code >> SHIFT
            u = code & MASK
            if seen[u] != token or dist[u] != d:
                continue
            hit = targets.get(u)
            if hit is not None:
                for qi in hit:
                    answers[qi] = d
                    pair_cache[(s, u)] = d
                remaining -= 1
                if not remaining:
                    break
            base = start[u]
            end = start[u + 1]
            for ei in range(base, end):
                v = to[ei]
                nd = d + wt[ei]
                if seen[v] != token or nd < dist[v]:
                    dist[v] = nd
                    seen[v] = token
                    push(heap, (nd << SHIFT) | v)

    return answers


def main():
    gc.disable()
    data, stem = read_batch()
    if not data:
        write_answers([], stem)
        return
    nums = parse_ints(data)
    write_answers(solve(nums), stem)


if __name__ == "__main__":
    main()
