"""Generate the standalone hard_v1 extension. Run with python scripts/build_hard_v1.py."""

import json
from pathlib import Path
from textwrap import indent

from build_suite_v1 import _blood_task

OUTPUT = Path(__file__).resolve().parents[1] / "benchmarks" / "hard_v1"
CATEGORIES = {"e": "E_event_streams", "f": "F_text_parsing", "g": "G_algorithms"}


def task(
    slug: str,
    title: str,
    params: str,
    prompt: str,
    starter: str,
    solution: str,
    cases: list[tuple[str, int | str]],
) -> dict:
    """Case outcomes are either a u64 result or an exact refusal label."""
    namespace = f"task_{slug}"
    header = (
        f"namespace {namespace}\n\npriv struct Refused {{ reason: str }}\n\n"
        f"priv fn solve({params}) -> u64 fails {{ Refused }} {{\n"
    )

    def source(body: str) -> str:
        return header + indent(body.strip(), "    ") + "\n}\n"

    checks = []
    for args, result in cases:
        expected = (
            f".Ok({result})"
            if isinstance(result, int)
            else f'.Err(Refused {{ reason: "{result}" }})'
        )
        checks.append(f"    assert (try solve({args})) is {expected}\n")
    tests = f'namespace {namespace}\n\ntest "checks_{slug}" {{\n' + "".join(checks) + "}\n"
    return _blood_task(
        f"blood_{slug}",
        title,
        CATEGORIES[slug[0]],
        prompt,
        namespace,
        "solution.blood",
        "cases.blood",
        source(starter),
        source(solution),
        tests,
    )


def events() -> list[dict]:
    return [
        task(
            "e01_union",
            "Total covered time",
            "starts: Vec<u64>, ends: Vec<u64>",
            "Return the length of the union of half-open intervals [starts[i], ends[i]). "
            'First refuse unequal vector lengths with "shape". Scan in input order. At each '
            'index refuse a decreasing start with "order", then an end below its start with '
            '"range". Allow empty intervals, equal starts, nesting and touching endpoints. '
            "Empty input gives zero. Use Refused for errors.",
            "ends.len()",
            """
let total: u64 = 0
let right: u64 = 0
if starts.len() != ends.len() { fail Refused { reason: "shape" } }
for i in 0..starts.len() {
    let a = starts[i]
    let b = ends[i]
    if i > 0 && a < starts[i-1] { fail Refused { reason: "order" } }
    if b < a { fail Refused { reason: "range" } }
    if a > right { right = a }
    if b > right {
        total += b - right
        right = b
    }
}
total
""",
            [
                ("[], []", 0),
                ("[2, 4], [4, 9]", 7),
                ("[2, 2, 3, 5], [9, 3, 4, 12]", 10),
                ("[0, 3, 7], [2, 5, 7]", 4),
                ("[4, 4], [4, 6]", 2),
                ("[8], []", "shape"),
                ("[7, 5], [8, 4]", "order"),
                ("[5, 2], [4, 8]", "range"),
                ("[2, 3], [9, 2]", "range"),
            ],
        ),
        task(
            "e02_peak",
            "Peak load in a sliding window",
            "times: Vec<u64>, loads: Vec<u64>, width: u64",
            "For every arrival time t sum loads of all events in (t - width, t], including "
            "all tied arrivals. Return the largest sum, or zero for no events. Times are "
            "unsigned and the lower boundary can be negative. Assume total load fits u64. "
            'Refuse in this order with Refused reasons "shape" for unequal lengths, '
            '"width" for zero width and "order" for any decreasing timestamp.',
            "times.len()",
            """
if times.len() != loads.len() { fail Refused { reason: "shape" } }
if width == 0 { fail Refused { reason: "width" } }
let peak: u64 = 0
for i in 0..times.len() {
    if i > 0 && times[i] < times[i-1] { fail Refused { reason: "order" } }
    let sum: u64 = 0
    for j in 0..(i+1) {
        if times[i] - times[j] < width { sum += loads[j] }
    }
    if sum > peak { peak = sum }
}
peak
""",
            [
                ("[], [], 1", 0),
                ("[0, 0, 1], [4, 5, 2], 1", 9),
                ("[0, 2, 4], [7, 4, 9], 2", 9),
                ("[1, 3, 3, 6], [4, 1, 2, 5], 4", 8),
                ("[1, 2, 4, 9], [2, 6, 8, 1], 3", 14),
                ("[2], [0], 5", 0),
                ("[1], [], 0", "shape"),
                ("[9, 4], [1, 2], 0", "width"),
                ("[5, 5, 3], [2, 0, 0], 1", "order"),
            ],
        ),
        task(
            "e03_journal",
            "Nested savepoint journal",
            "ops: Vec<u64>",
            "Start at balance zero. For each code in order, 0 opens a nested savepoint "
            "of the current balance, 1 commits the innermost savepoint keeping changes, "
            "2 rolls it back restoring its saved balance, and n >= 3 credits n - 2. "
            "Commit and rollback each close exactly one savepoint. An outer rollback "
            'also undoes inner commits. Refuse an unmatched close immediately with "close" '
            'or any still open savepoint at end with "open". Otherwise return the final '
            "balance. Assume credits sum to a u64. Use Refused for errors.",
            "ops.len()",
            """
let saved: Vec<u64> = []
let parents: Vec<u64> = []
let top: u64 = 0
let balance: u64 = 0
for op in ops {
    if op == 0 {
        saved.push(balance)
        parents.push(top)
        top = saved.len()
    } else if op <= 2 {
        if top == 0 { fail Refused { reason: "close" } }
        if op == 2 { balance = saved[top-1] }
        top = parents[top-1]
    } else {
        balance += op - 2
    }
}
if top != 0 { fail Refused { reason: "open" } }
balance
""",
            [
                ("[]", 0),
                ("[3, 7]", 6),
                ("[3, 0, 5, 0, 8, 1, 2]", 1),
                ("[0, 4, 0, 9, 2, 1, 3]", 3),
                ("[0, 5, 1, 0, 4, 2, 6]", 7),
                ("[0, 0, 0, 6, 1, 2, 1]", 0),
                ("[1, 0]", "close"),
                ("[0, 1, 2]", "close"),
                ("[0, 0, 1]", "open"),
            ],
        ),
        task(
            "e04_bucket",
            "Saturating admission counter",
            "times: Vec<u64>, costs: Vec<u64>, cap: u64, rate: u64",
            "A bucket starts full with cap tokens at time 0. Before each request add "
            "elapsed time times rate, saturating at cap even if the product would exceed "
            "u64. Admit and deduct the cost only when affordable. Rejected requests "
            "consume nothing. Process ties in order, including zero costs. Return the "
            'number admitted. First refuse unequal lengths with "shape", then decreasing '
            'timestamps with "order". Use Refused for errors.',
            "costs.len()",
            """
if times.len() != costs.len() { fail Refused { reason: "shape" } }
let prev: u64 = 0
let left = cap
let count: u64 = 0
for i in 0..times.len() {
    if times[i] < prev { fail Refused { reason: "order" } }
    let dt = times[i] - prev
    prev = times[i]
    if rate > 0 && dt > (cap - left) / rate {
        left = cap
    } else {
        left += dt * rate
    }
    if costs[i] <= left {
        count += 1
        left -= costs[i]
    }
}
count
""",
            [
                ("[], [], 0, 0", 0),
                ("[0, 0, 1, 2], [4, 3, 2, 3], 5, 2", 3),
                ("[0, 1, 2], [4, 4, 3], 4, 1", 1),
                ("[1, 1, 1], [9, 3, 2], 5, 0", 2),
                ("[0, 3], [0, 1], 0, 2", 1),
                ("[0, 10, 10], [4, 4, 1], 4, 1", 2),
                ("[0, 9223372036854775808], [5, 5], 5, 2", 2),
                ("[3, 1], [1], 2, 1", "shape"),
                ("[0, 4, 3], [1, 2, 3], 1, 0", "order"),
            ],
        ),
    ]


def strings(cases: list[tuple[str, int | str]]) -> list[tuple[str, int | str]]:
    return [(json.dumps(text, ensure_ascii=False), result) for text, result in cases]


def parsing() -> list[dict]:
    return [
        task(
            "f01_csv",
            "Longest decoded field",
            "row: str",
            "For one comma-separated row without line breaks return the longest decoded "
            "field length in UTF-8 bytes. Empty fields are legal. A quoted field starts "
            "with a double quote at field start, allows commas and decodes each doubled "
            "quote inside to one byte. Its closing quote must be followed by comma or end. "
            'Scan left to right. Use Refused reason "quote" for a quote inside an unquoted '
            'field, "tail" for data after a closing quote and "open" for an unclosed field.',
            "row.len()",
            """
let best: u64 = 0
let size: u64 = 0
let quoted = false
let closed = false
for i in 0..row.len() {
    let b = row.byte(i)
    if quoted {
        if b == 34 {
            quoted = false
            closed = true
        } else { size += 1 }
    } else if b == 44 {
        if size > best { best = size }
        size = 0
        closed = false
    } else if b == 34 {
        if closed {
            size += 1
        } else if size > 0 { fail Refused { reason: "quote" } }
        quoted = true
        closed = false
    } else {
        if closed { fail Refused { reason: "tail" } }
        size += 1
    }
}
if quoted { fail Refused { reason: "open" } }
if size > best { best = size }
best
""",
            strings(
                [
                    ("", 0),
                    (",,", 0),
                    ('"a,b",x', 3),
                    ('"a""b",cc', 3),
                    ('""""', 1),
                    ('"",é', 2),
                    ('abc,,"x"', 3),
                    ('a"b', "quote"),
                    ('"x" y', "tail"),
                    ('x,"a""', "open"),
                    ('"x",z"q', "quote"),
                ]
            ),
        ),
        task(
            "f02_frames",
            "Length-prefixed stream",
            "wire: str",
            "Return the number of frames in a concatenation of <decimal>:<payload>, frames. "
            "The length is one to three ASCII digits, no leading zeros except 0, and counts "
            "payload bytes. Payload may include any byte, even comma or colon. Empty stream "
            'gives zero. For each frame require a canonical length and colon first ("header"), '
            'then enough payload bytes ("short"), then a comma ("terminator"). Stop at the '
            "first error with that Refused reason. Do not slice inside UTF-8 characters.",
            "wire.len()",
            """
let pos: u64 = 0
let count: u64 = 0
while pos < wire.len() {
    let start = pos
    while pos < wire.len() && std.text.is_ascii_digit(wire.byte(pos)) {
        pos += 1
    }
    if pos == start || pos - start > 3 || pos == wire.len() || wire.byte(pos) != 58 {
        fail Refused { reason: "header" }
    }
    if pos - start > 1 && wire.byte(start) == 48 { fail Refused { reason: "header" } }
    let n = std.num.parse_u64(wire[start..pos]) catch {
        std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "header" }
    }
    pos += 1
    if n > wire.len() - pos { fail Refused { reason: "short" } }
    pos += n
    if pos == wire.len() || wire.byte(pos) != 44 { fail Refused { reason: "terminator" } }
    pos += 1
    count += 1
}
count
""",
            strings(
                [
                    ("", 0),
                    ("0:,", 1),
                    ("3:a,b,0:,1::,", 3),
                    ("2:é,2:xy,", 2),
                    ("10:0123456789,", 1),
                    ("00:,", "header"),
                    ("1:a,:x,", "header"),
                    ("1234:", "header"),
                    ("3:ab", "short"),
                    ("3:abc", "terminator"),
                    ("1:é,", "terminator"),
                    ("0:,x", "header"),
                    ("2x:ok,", "header"),
                ]
            ),
        ),
        task(
            "f03_depth",
            "Expression depth outside string literals",
            "text: str",
            "Return maximum nesting depth of parentheses outside double-quoted strings. "
            "Inside strings only, backslash escapes the next byte unconditionally. Ignore "
            'other bytes. Refuse an unmatched closing parenthesis immediately with "close". '
            'At end check in order for a trailing escape inside a string ("escape"), '
            'an unclosed string ("string"), then unclosed parentheses ("open"). Use Refused.',
            "text.len()",
            """
let inside = false
let escape = false
let depth: u64 = 0
let high: u64 = 0
for i in 0..text.len() {
    let b = text.byte(i)
    if escape {
        escape = false
    } else if inside && b == 92 {
        escape = true
    } else if b == 34 {
        inside = !inside
    } else if !inside && b == 40 {
        depth += 1
        if depth > high { high = depth }
    } else if !inside && b == 41 {
        if depth == 0 { fail Refused { reason: "close" } }
        depth -= 1
    }
}
if escape { fail Refused { reason: "escape" } }
if inside { fail Refused { reason: "string" } }
if depth > 0 { fail Refused { reason: "open" } }
high
""",
            strings(
                [
                    ("", 0),
                    ("(a)(b(c))", 2),
                    ('("(")', 1),
                    ('"a\\"))"()', 1),
                    ('"\\\\"((()))', 3),
                    ("\\()", 1),
                    (')"', "close"),
                    ('("a\\', "escape"),
                    ('("a', "string"),
                    ("(()", "open"),
                    ('"(())"', 0),
                ]
            ),
        ),
        task(
            "f04_postfix",
            "Bounded postfix arithmetic",
            "tokens: Vec<str>, cap: u64",
            "Evaluate a postfix expression left to right. Tokens are +, -, or decimal u64 "
            "literals as accepted by std.num.parse_u64. Each operator replaces the last two "
            'values with left op right. Refuse with "stack" if fewer than two are available, '
            '"negative" on subtraction below zero, "number" on parse failure including '
            'overflow and "limit" if a literal or sum exceeds cap (even beyond u64). '
            'Fail immediately. At end require exactly one value ("arity") and return it. '
            "Use Refused for errors.",
            "tokens.len()",
            """
let values: Vec<u64> = []
let links: Vec<u64> = []
let top: u64 = 0
for token in tokens {
    let n: u64 = 0
    if token == "+" || token == "-" {
        if top == 0 { fail Refused { reason: "stack" } }
        let b = values[top-1]
        top = links[top-1]
        if top == 0 { fail Refused { reason: "stack" } }
        let a = values[top-1]
        top = links[top-1]
        if token == "+" {
            if b > cap - a { fail Refused { reason: "limit" } }
            n = a + b
        } else {
            if a < b { fail Refused { reason: "negative" } }
            n = a - b
        }
    } else {
        n = std.num.parse_u64(token) catch {
            std.Malformed { .. } | std.Overflow {} => fail Refused { reason: "number" }
        }
        if n > cap { fail Refused { reason: "limit" } }
    }
    values.push(n)
    links.push(top)
    top = values.len()
}
if top == 0 || links[top-1] != 0 { fail Refused { reason: "arity" } }
values[top-1]
""",
            [
                ('["0"], 0', 0),
                ('["8","3","2","+","-"], 8', 3),
                ('["5","3","-","4","+"], 6', 6),
                ('["2","3","+","5","-"], 5', 0),
                ("[], 9", "arity"),
                ('["1","2"], 3', "arity"),
                ('["1","-","x"], 4', "stack"),
                ('["1","2","-"], 4', "negative"),
                ('["9","x"], 8', "limit"),
                ('["5","4","+"], 8', "limit"),
                ('["7","x"], 8', "number"),
                ('["18446744073709551616"], 1', "number"),
                ('["18446744073709551615","1","+"], 18446744073709551615', "limit"),
            ],
        ),
    ]


def algorithms() -> list[dict]:
    return [
        task(
            "g01_schedule",
            "Weighted interval scheduling",
            "starts: Vec<u64>, ends: Vec<u64>, rewards: Vec<u64>",
            "Return the largest total reward attainable by selecting nonoverlapping "
            "half-open jobs [start,end). Touching is allowed. Selecting none gives zero. "
            'Assume total reward fits u64. First refuse unequal lengths with "shape". '
            'Then scan in input order. For each job refuse start >= end with "range" '
            'before checking for a decrease in end time ("order"). Equal ends are valid. '
            "Use Refused for errors. Inputs have at most 50 jobs.",
            "rewards.len()",
            """
if starts.len() != ends.len() || ends.len() != rewards.len() {
    fail Refused { reason: "shape" }
}
let best: Vec<u64> = [0]
for i in 0..ends.len() {
    if starts[i] >= ends[i] { fail Refused { reason: "range" } }
    if i > 0 && ends[i] < ends[i-1] { fail Refused { reason: "order" } }
    let prior: u64 = 0
    for j in 0..i {
        if ends[j] <= starts[i] { prior = best[j+1] }
    }
    let gain = prior + rewards[i]
    if gain > best[i] { best.push(gain) } else { best.push(best[i]) }
}
best[ends.len()]
""",
            [
                ("[], [], []", 0),
                ("[0, 0, 3], [3, 5, 6], [4, 7, 4]", 8),
                ("[0, 2, 0, 4], [2, 4, 4, 7], [3, 4, 8, 1]", 9),
                ("[0, 0, 1], [1, 2, 3], [1, 20, 1]", 20),
                ("[1, 0, 2, 3, 4], [2, 3, 4, 5, 6], [5, 8, 5, 8, 5]", 16),
                ("[3], [3], []", "shape"),
                ("[0, 2], [4, 2], [1, 1]", "range"),
                ("[0, 1], [4, 3], [1, 1]", "order"),
                ("[3], [2], [1]", "range"),
            ],
        ),
        task(
            "g02_crossing",
            "Minimum toll crossing",
            "tolls: Vec<u64>, stride: u64",
            "Start on index 0 and reach the last index by jumps of 1 through stride positions "
            "forward. Pay each visited toll, including both endpoints. Zero marks a blocked "
            'position. Return the minimum total cost. Refuse in order with "empty" for no '
            'positions, "stride" for zero stride, "blocked" for either blocked endpoint, '
            'and "gap" if no route exists. Use Refused. At most 60 positions and each toll '
            "is at most one million.",
            "tolls.len()",
            """
if tolls.len() == 0 { fail Refused { reason: "empty" } }
if stride == 0 { fail Refused { reason: "stride" } }
if tolls[0] == 0 || tolls[tolls.len()-1] == 0 { fail Refused { reason: "blocked" } }
let costs: Vec<u64> = [tolls[0]]
for i in 1..tolls.len() {
    let best: u64 = 0
    if tolls[i] > 0 {
        for j in 0..i {
            if i - j <= stride && costs[j] > 0 && (best == 0 || costs[j] < best) {
                best = costs[j]
            }
        }
        if best > 0 { best += tolls[i] }
    }
    costs.push(best)
}
let answer = costs[tolls.len()-1]
if answer == 0 { fail Refused { reason: "gap" } }
answer
""",
            [
                ("[9], 2", 9),
                ("[1, 2, 3], 1", 6),
                ("[2, 99, 1, 2, 9], 2", 12),
                ("[2, 0, 6, 1], 2", 9),
                ("[2, 9, 1, 50, 0, 1], 3", 4),
                ("[4, 2, 7], 99", 11),
                ("[], 0", "empty"),
                ("[0], 0", "stride"),
                ("[0, 7], 3", "blocked"),
                ("[3, 0, 0], 1", "blocked"),
                ("[1, 0, 0, 1], 2", "gap"),
                ("[3, 0, 1, 2, 3], 1", "gap"),
            ],
        ),
        task(
            "g03_distance",
            "Bounded edit distance",
            "a: str, b: str, limit: u64",
            "Compute the minimum number of single-byte insertions, deletions and substitutions "
            "to turn a into b. All cost one, identical bytes cost zero, swaps are not a "
            "single edit. Return the distance unless greater than limit, then refuse with "
            '"limit". First refuse either string longer than 24 bytes with "length", then '
            'any non-ASCII byte with "ascii". Case and spaces matter. Use Refused.',
            "a.len()",
            """
if a.len() > 24 || b.len() > 24 { fail Refused { reason: "length" } }
for i in 0..a.len() {
    if a.byte(i) > 127 { fail Refused { reason: "ascii" } }
}
for i in 0..b.len() {
    if b.byte(i) > 127 { fail Refused { reason: "ascii" } }
}
let width = b.len() + 1
let dist: Vec<u64> = []
for j in 0..width { dist.push(j) }
for i in 0..a.len() {
    dist.push(i + 1)
    for j in 0..b.len() {
        let diag = i * width + j
        let n = dist[diag]
        if a.byte(i) != b.byte(j) { n += 1 }
        if dist[diag+1] + 1 < n { n = dist[diag+1] + 1 }
        if dist[diag+width] + 1 < n { n = dist[diag+width] + 1 }
        dist.push(n)
    }
}
let answer = dist[dist.len()-1]
if answer > limit { fail Refused { reason: "limit" } }
answer
""",
            [
                ('"", "", 0', 0),
                ('"ab", "ba", 2', 2),
                ('"kitten", "sitting", 3', 3),
                ('"abc", "bc", 1', 1),
                ('"", "xyz", 3', 3),
                ('" a", "A", 2', 2),
                ('"abc", "zabc", 1', 1),
                ('"ab", "ba", 1', "limit"),
                ('"abc", "", 2', "limit"),
                ('"é", "é", 0', "ascii"),
                ('"a", "ñ", 0', "ascii"),
                ('"é", "1234567890123456789012345", 0', "length"),
                ('"123456789012345678901234", "", 24', 24),
            ],
        ),
        task(
            "g04_cycle",
            "Cycle length of a successor chain",
            "edges: Vec<u64>, start: u64",
            "Vertices are numbered from zero. Follow edges[i] from start until a vertex "
            "repeats. Return the number of vertices in that cycle, excluding the initial "
            'tail. Refuse a start outside the vector with "start". While walking, a successor '
            'equal to edges.len() means termination without a cycle ("exit"), and a larger '
            'successor means "edge". Ignore unreachable entries. Use Refused. At most 64 vertices.',
            "edges.len()",
            """
if start >= edges.len() { fail Refused { reason: "start" } }
let seen: Vec<u64> = []
let node = start
for step in 0..(edges.len()+1) {
    if node == edges.len() { fail Refused { reason: "exit" } }
    if node > edges.len() { fail Refused { reason: "edge" } }
    for i in 0..step {
        if seen[i] == node { return step - i }
    }
    seen.push(node)
    node = edges[node]
}
fail Refused { reason: "exit" }
""",
            [
                ("[0], 0", 1),
                ("[1, 2, 3, 1], 0", 3),
                ("[1, 2, 3, 0], 2", 4),
                ("[7, 2, 1, 4], 1", 2),
                ("[3, 2, 3, 3], 1", 1),
                ("[1, 0, 3, 4, 2], 4", 3),
                ("[], 0", "start"),
                ("[0], 1", "start"),
                ("[1, 2], 0", "exit"),
                ("[1, 7], 0", "edge"),
                ("[3, 0], 1", "edge"),
            ],
        ),
    ]


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for item in events() + parsing() + algorithms():
        path = OUTPUT / (item["task_id"] + ".json")
        path.write_text(json.dumps(item, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
