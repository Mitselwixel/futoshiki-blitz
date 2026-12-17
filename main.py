"""Futoshiki Blitz solver.

Reads one batch of Futoshiki puzzles and writes the solved grids.
In grading the batch is the only file in /input (MAKEFUN_INPUT_DIR when
set, as grade-local does) and the answer goes to /output/<id>.out
(MAKEFUN_OUTPUT_DIR when set). Run by hand with no /input file, it
reads standard input and writes standard output instead.

Method: every cell keeps a bitmask of its possible values. A work
queue propagates each shrink: a cell down to one value removes that
value from its row and column, and each inequality a < b trims a to
below b's largest value and b to above a's smallest, so bounds travel
through chains of empty cells. After the queue drains, rows and
columns are scanned for hidden singles (a value that fits in only one
cell of the unit, found with a seen/twice bit trick) and naked pairs
(two cells holding the same two values clear them from the unit).

Search branches on the cell minimising values / (1 + degree + weight),
where degree counts its inequalities and weight grows each time a
value tried there fails, so cells that keep causing failures are
branched on earlier. Values are tried most-constraining first (the
value present in the most peer domains). A puzzle whose search passes
600 nodes restarts once with singleton probing at the root: every
value of every open cell is tried under propagation and values that
contradict are removed, which only hard puzzles pay for.
"""

import os
import sys

# Per-size tables, built once and reused across the batch:
# peers[i]  cells sharing a row or column with i
# units     every row and column, as tuples of cell indices
_TABLES = {}


def tables(n):
    t = _TABLES.get(n)
    if t is None:
        peers = []
        for r in range(n):
            for c in range(n):
                peers.append(tuple(
                    [r * n + cc for cc in range(n) if cc != c]
                    + [rr * n + c for rr in range(n) if rr != r]
                ))
        units = [tuple(r * n + c for c in range(n)) for r in range(n)]
        units += [tuple(r * n + c for r in range(n)) for c in range(n)]
        t = (peers, units)
        _TABLES[n] = t
    return t


class _BudgetExceeded(Exception):
    pass


def solve(n, givens, cons):
    """givens: flat list of n*n ints (0 = empty).
    cons: list of (a, b) cell indices meaning value[a] < value[b].
    Returns the flat list of solved values."""
    peers, units = tables(n)
    full = (1 << n) - 1
    gt = [[] for _ in range(n * n)]  # gt[a]: cells that must exceed a
    lt = [[] for _ in range(n * n)]  # lt[b]: cells that must stay below b
    degree = [0] * (n * n)
    for a, b in cons:
        gt[a].append(b)
        lt[b].append(a)
        degree[a] += 1
        degree[b] += 1
    weight = [0] * (n * n)
    nodes = [0]
    budget = [600]

    def propagate(dom, stack):
        """Apply every deduction forced by the cells on stack (already
        shrunk). Returns False on a contradiction."""
        inq = bytearray(n * n)
        for i in stack:
            inq[i] = 1
        while True:
            while stack:
                i = stack.pop()
                inq[i] = 0
                d = dom[i]
                if not d:
                    return False
                if not d & (d - 1):  # one value left: clear its row/column
                    for p in peers[i]:
                        if dom[p] & d:
                            nd = dom[p] & ~d
                            if not nd:
                                return False
                            dom[p] = nd
                            if not inq[p]:
                                inq[p] = 1
                                stack.append(p)
                # Inequalities: neighbours of i must stay on their side
                # of i's whole remaining range.
                above = full & ~((d & -d) * 2 - 1)  # values > min(d)
                for j in gt[i]:
                    nd = dom[j] & above
                    if nd != dom[j]:
                        if not nd:
                            return False
                        dom[j] = nd
                        if not inq[j]:
                            inq[j] = 1
                            stack.append(j)
                below = (1 << (d.bit_length() - 1)) - 1  # values < max(d)
                for j in lt[i]:
                    nd = dom[j] & below
                    if nd != dom[j]:
                        if not nd:
                            return False
                        dom[j] = nd
                        if not inq[j]:
                            inq[j] = 1
                            stack.append(j)
            # Hidden singles and naked pairs, per row/column.
            assigned = False
            for unit in units:
                seen = 0
                twice = 0
                singles = 0
                pair_masks = []
                for i in unit:
                    d = dom[i]
                    twice |= seen & d
                    seen |= d
                    if not d & (d - 1):
                        singles |= d
                    elif d.bit_count() == 2:
                        pair_masks.append(d)
                if seen != full:
                    return False  # some value fits nowhere in this unit
                hidden = seen & ~twice & ~singles
                while hidden:
                    bit = hidden & -hidden
                    hidden ^= bit
                    for i in unit:
                        if dom[i] & bit:
                            if dom[i] != bit:
                                dom[i] = bit
                                if not inq[i]:
                                    inq[i] = 1
                                    stack.append(i)
                                assigned = True
                            break
                    else:
                        return False
                for d in set(pair_masks):
                    if pair_masks.count(d) == 2:
                        for i in unit:
                            if dom[i] != d and dom[i] & d:
                                nd = dom[i] & ~d
                                if not nd:
                                    return False
                                dom[i] = nd
                                if not inq[i]:
                                    inq[i] = 1
                                    stack.append(i)
                                assigned = True
            if not assigned:
                return True

    def probe(dom):
        """Singleton consistency at the root, to a fixed point."""
        changed = True
        while changed:
            changed = False
            for i in range(n * n):
                d = dom[i]
                if d.bit_count() < 2:
                    continue
                bits = d
                while bits:
                    bit = bits & -bits
                    bits ^= bit
                    child = dom[:]
                    child[i] = bit
                    if not propagate(child, [i]):
                        dom[i] &= ~bit
                        changed = True
                        if not dom[i]:
                            return False
                if dom[i] != d:
                    if not propagate(dom, [i]):
                        return False
                    changed = True
        return True

    def search(dom):
        nodes[0] += 1
        if nodes[0] > budget[0]:
            raise _BudgetExceeded
        best = -1
        best_key = None
        for i, d in enumerate(dom):
            c = d.bit_count()
            if c > 1:
                key = (c / (1 + degree[i] + weight[i]), c)
                if best_key is None or key < best_key:
                    best = i
                    best_key = key
        if best < 0:
            return dom
        values = []
        d = dom[best]
        while d:
            bit = d & -d
            d ^= bit
            values.append(bit)
        # Most-constraining value first.
        values.sort(key=lambda bit: -sum(
            1 for p in peers[best] if dom[p] & bit))
        for bit in values:
            child = dom[:]
            child[best] = bit
            if propagate(child, [best]):
                solved = search(child)
                if solved is not None:
                    return solved
            weight[best] += 1
        return None

    dom = [full] * (n * n)
    for i, g in enumerate(givens):
        if g:
            dom[i] = 1 << (g - 1)
    if not propagate(dom, list(range(n * n))):
        raise ValueError("unsolvable puzzle")
    try:
        solved = search(dom)
    except _BudgetExceeded:
        budget[0] = 1 << 62
        if not probe(dom):
            raise ValueError("unsolvable puzzle")
        solved = search(dom)
    if solved is None:
        raise ValueError("unsolvable puzzle")
    return [d.bit_length() for d in solved]


def run(data):
    nums = list(map(int, data.split()))
    pos = 0
    t = nums[pos]
    pos += 1
    out = []
    for _ in range(t):
        n = nums[pos]
        k = nums[pos + 1]
        pos += 2
        givens = nums[pos:pos + n * n]
        pos += n * n
        cons = []
        for _ in range(k):
            r1, c1, r2, c2 = nums[pos:pos + 4]
            pos += 4
            cons.append((r1 * n + c1, r2 * n + c2))
        grid = solve(n, givens, cons)
        for r in range(n):
            out.append(" ".join(map(str, grid[r * n:(r + 1) * n])))
    return "\n".join(out) + "\n"


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    name = None
    try:
        for entry in sorted(os.listdir(in_dir)):
            if entry.endswith(".in"):
                name = entry
                break
    except OSError:
        name = None
    if name is None:
        sys.stdout.write(run(sys.stdin.buffer.read()))
        return
    with open(os.path.join(in_dir, name), "rb") as f:
        answer = run(f.read())
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, name[:-3] + ".out"), "w") as f:
        f.write(answer)


if __name__ == "__main__":
    main()
