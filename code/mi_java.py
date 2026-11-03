from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import lizard
from pygments.lexers import JavaLexer
from pygments.token import Comment, Keyword, Literal, Name, Operator, Punctuation, Text

# Longest sequences first; merge only adjacent operator tokens.
JAVA_MULTI_OPERATORS = (
    ">>>=", "<<=", ">>=",
    ">>>", "<<", ">>", "<=", ">=", "==", "!=", "&&", "||",
    "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "->", "::",
)


@dataclass
class MethodMetrics:
    file: str
    name: str
    start_line: int
    end_line: int
    volume: float
    complexity: int
    loc: int
    comment_fraction: float
    comment_percent: float
    distinct_operators: int
    distinct_operands: int
    total_operators: int
    total_operands: int


def measure_method(source: str):
    """Return Halstead Volume, physical LOC and comment fraction for a method."""
    tokens = list(JavaLexer().get_tokens_unprocessed(source))
    operators, operands = [], []
    code_lines, comment_lines = set(), set()

    i = 0
    while i < len(tokens):
        pos, typ, val = tokens[i]
        if not val:
            i += 1
            continue

        # Track line ranges for each token: comments can span many lines.
        row = source.count("\n", 0, pos)
        for piece in val.splitlines(keepends=True):
            if piece.strip():
                if typ in Comment:
                    comment_lines.add(row)
                elif not (typ in Text):
                    code_lines.add(row)
            row += piece.count("\n")

        if typ in Comment or typ in Text:
            i += 1
            continue

        if typ in Name or typ in Literal or typ in Keyword.Constant:
            operands.append(val)
        elif typ in Operator:
            # Pygments splits some Java operators (e.g. &&) into adjacent pieces.
            merged, count = val, 1
            for extra in range(1, 4):
                if i + extra >= len(tokens):
                    break
                p2, t2, v2 = tokens[i + extra]
                if t2 not in Operator or p2 != pos + len(merged):
                    break
                possible = merged + v2
                if any(op.startswith(possible) for op in JAVA_MULTI_OPERATORS):
                    merged, count = possible, extra + 1
                else:
                    break
            operators.append(merged)
            i += count
            continue
        elif typ in Keyword or typ in Punctuation:
            operators.append(val)
        # Other token categories are intentionally not counted.
        i += 1

    n1, n2 = len(set(operators)), len(set(operands))
    n_total = len(operators) + len(operands)
    vocabulary = n1 + n2
    volume = n_total * math.log2(vocabulary) if vocabulary > 1 else 0.0
    nonblank_lines = len(code_lines | comment_lines)
    comment_fraction = len(comment_lines) / nonblank_lines if nonblank_lines else 0.0
    return {
        "volume": volume,
        "loc": len(code_lines),
        "comment_fraction": comment_fraction,
        "comment_percent": comment_fraction * 100,
        "distinct_operators": n1,
        "distinct_operands": n2,
        "total_operators": len(operators),
        "total_operands": len(operands),
    }


def coleman_index(avg_volume, avg_cc, avg_loc, avg_comments):
    if avg_volume <= 0 or avg_loc <= 0:
        raise ValueError("Halstead Volume и LOC должны быть > 0")
    base = 171 - 5.2 * math.log(avg_volume) - 0.23 * avg_cc - 16.2 * math.log(avg_loc)
    with_comments = base + 50 * math.sin(math.sqrt(2.46 * avg_comments))
    return base, with_comments


def scan_project(root: Path):
    results = []
    files = [root] if root.is_file() else sorted(root.rglob("*.java"))
    for path in files:
        if path.suffix != ".java":
            continue
        text = path.read_text(encoding="utf-8-sig")
        lines = text.splitlines(keepends=True)
        info = lizard.analyze_file(str(path))
        for fn in info.function_list:
            snippet = "".join(lines[fn.start_line - 1:fn.end_line])
            metrics = measure_method(snippet)
            if metrics["loc"] == 0 or metrics["volume"] == 0:
                continue
            results.append(MethodMetrics(
                file=str(path), name=fn.long_name,
                start_line=fn.start_line, end_line=fn.end_line,
                complexity=fn.cyclomatic_complexity,
                **metrics,
            ))
    return results


def calculate_mi(root: Path):
    methods = scan_project(root)

    def average(field):
        return sum(getattr(m, field) for m in methods) / len(methods)

    avg_v = average("volume")
    avg_c = average("complexity")
    avg_loc = average("loc")
    avg_comment = average("comment_percent")
    _, mi = coleman_index(avg_v, avg_c, avg_loc, avg_comment)

    print(f"Методов: {len(methods)}")
    print(f"Средний Halstead Volume: {avg_v:.3f}")
    print(f"Средняя расширенная CC (proxy): {avg_c:.3f}")
    print(f"Средний LOC: {avg_loc:.3f}")
    print(f"Средняя доля комментариев: {avg_comment/100:.4f} ({avg_comment:.1f}%)")
    print(f"MI с комментариями (Coleman 1994): {mi:.3f}")
    
    return mi
