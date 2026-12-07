"""
===============================================================================
EXAMPROCTOR — AUTO-EVALUATION & SIMILARITY ANALYSIS
===============================================================================
  * Test cases per paper set: {id, name, entry_file, stdin, expected_output,
    match: exact|ignore_whitespace|contains|regex, hidden, marks}
    Visible tests can be run by students; hidden tests only by the server on
    submission / faculty evaluation.
  * Code similarity: winnowing fingerprints (MOSS-style) over normalised
    tokens, reported pair-wise per slot so faculty can spot copied answers.
===============================================================================
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List


def _norm_lines(text: str) -> List[str]:
    lines = [
        ln.rstrip()
        for ln in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return lines


def output_matches(actual: str, expected: str, mode: str = "exact") -> bool:
    mode = (mode or "exact").lower().replace("-", "_")
    if mode == "contains":
        exp = "\n".join(_norm_lines(expected)).strip()
        if not exp:
            return not _norm_lines(actual)
        return exp in "\n".join(_norm_lines(actual))
    if mode == "regex":
        try:
            return re.search(expected or "", actual or "", re.M | re.S) is not None
        except re.error:
            return False
    if mode == "ignore_whitespace":
        return " ".join((actual or "").split()) == " ".join((expected or "").split())
    if mode == "ignore_case":
        return _norm_lines((actual or "").lower()) == _norm_lines(
            (expected or "").lower()
        )
    return _norm_lines(actual) == _norm_lines(expected)


def sanitize_test_cases(raw: Any) -> List[Dict[str, Any]]:
    out = []
    for i, tc in enumerate(raw or []):
        if not isinstance(tc, dict):
            continue
        import math

        try:
            marks = float(tc.get("marks", 1) or 0)
            if math.isnan(marks) or math.isinf(marks):
                marks = 1.0
        except (TypeError, ValueError):
            marks = 1.0
        out.append(
            {
                "id": str(tc.get("id") or f"tc{i + 1}")[:40],
                "name": str(tc.get("name") or f"Test {i + 1}")[:120],
                "entry_file": str(tc.get("entry_file") or "").strip(),
                "stdin": str(tc.get("stdin") or ""),
                "expected_output": str(tc.get("expected_output") or ""),
                "match": str(tc.get("match") or "exact"),
                "hidden": bool(tc.get("hidden", False)),
                "marks": max(0.0, marks),
            }
        )
    return out


def public_view(test_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What a student may see: hidden tests are reduced to name/marks only."""
    view = []
    for tc in test_cases:
        if tc.get("hidden"):
            view.append(
                {
                    "id": tc["id"],
                    "name": tc["name"],
                    "hidden": True,
                    "marks": tc["marks"],
                    "entry_file": tc["entry_file"],
                }
            )
        else:
            view.append(dict(tc))
    return view


# -----------------------------------------------------------------------------
# Similarity (winnowing)
# -----------------------------------------------------------------------------
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|==|!=|<=|>=|&&|\|\||[^\s\w]")
_COMMENT_OR_STRING = re.compile(
    r'(?P<str>"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')'
    r"|(?P<cmt>#[^\n]*|//[^\n]*|/\*[\s\S]*?\*/|--[^\n]*)",
)
_KEYWORDS = set(
    "if else elif for while do return def class int float double char void bool true false True False None "
    "public private static new import from include using namespace std print printf cout cin scanf select "
    "insert update delete create table where from join on group by order having values into and or not "
    "function var let const struct break continue switch case try except catch finally in is lambda".split()
)


def _tokens(code: str) -> List[str]:
    code = _COMMENT_OR_STRING.sub(
        lambda m: " S " if m.group("str") is not None else " ",
        code or "",
    )
    toks = []
    for t in _TOKEN.findall(code):
        if t[0].isalpha() or t[0] == "_":
            toks.append(t if t in _KEYWORDS else "V")
        elif t[0].isdigit():
            toks.append("N")
        else:
            toks.append(t)
    return toks


def fingerprints(code: str, k: int = 6, w: int = 4) -> set:
    toks = _tokens(code)
    if len(toks) < k:
        return (
            {hashlib.md5(" ".join(toks).encode(), usedforsecurity=False).hexdigest()[:12]} if toks else set()
        )
    grams = [
        hashlib.md5(" ".join(toks[i : i + k]).encode(), usedforsecurity=False).hexdigest()[:12]
        for i in range(len(toks) - k + 1)
    ]
    if len(grams) <= w:
        return set(grams)
    fp = set()
    for i in range(len(grams) - w + 1):
        fp.add(min(grams[i : i + w]))
    return fp


def similarity_report(
    workspaces: Dict[str, Dict[str, Any]], threshold: float = 0.45
) -> List[Dict[str, Any]]:
    """
    workspaces: {roll: {"name": str, "set": str, "files": {path: content}}}
    Returns pairs (same paper set, or any set when files share a name) sorted by score.
    """
    prints: Dict[str, Dict[str, set]] = {}
    for roll, ws in workspaces.items():
        prints[roll] = {}
        combined = []
        for path, content in (ws.get("files") or {}).items():
            if len((content or "").strip()) < 40:
                continue
            prints[roll][path] = fingerprints(content)
            combined.append(content)
        prints[roll]["__all__"] = fingerprints("\n".join(combined))

    rolls = sorted(prints.keys())
    pairs = []
    for i in range(len(rolls)):
        for j in range(i + 1, len(rolls)):
            a, b = rolls[i], rolls[j]
            fa, fb = prints[a]["__all__"], prints[b]["__all__"]
            if not fa or not fb:
                continue
            inter = len(fa & fb)
            score = inter / max(1, min(len(fa), len(fb)))
            if score < threshold:
                continue
            per_file = []
            for path, fpa in prints[a].items():
                if path == "__all__" or path not in prints[b]:
                    continue
                fpb = prints[b][path]
                if fpa and fpb:
                    s = len(fpa & fpb) / max(1, min(len(fpa), len(fpb)))
                    per_file.append({"file": path, "score": round(s, 3)})
            pairs.append(
                {
                    "roll_a": a,
                    "name_a": workspaces[a].get("name", ""),
                    "set_a": workspaces[a].get("set", ""),
                    "roll_b": b,
                    "name_b": workspaces[b].get("name", ""),
                    "set_b": workspaces[b].get("set", ""),
                    "score": round(score, 3),
                    "files": sorted(per_file, key=lambda x: -x["score"])[:10],
                }
            )
    pairs.sort(key=lambda p: -p["score"])
    return pairs[:300]
