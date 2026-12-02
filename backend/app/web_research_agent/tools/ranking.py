"""
tools/ranking.py
================
Picks the passages of each source that matter for the question.

Sending the first N characters of every page wastes the LLM's context on
cookie banners and introductions. Instead each source is split into passages,
scored against the question with BM25, and the best passages (kept in
document order, opening passage always included) fill that source's share of
the context budget.
"""

import math
import re
from collections import Counter
from typing import Iterable, List, Sequence

_WORD = re.compile(r"[a-z0-9][a-z0-9\-\+\.]*[a-z0-9]|[a-z0-9]")
_STOP = set("""
a an and are as at be been but by can could did do does for from had has have how i if in into is it its
of on or our over should so such than that the their them then there these they this those to too was we
were what when where which while who why will with would you your about after also any between both each
more most new not only other same some very vs versus using use used via per
""".split())


def terms(text: str) -> List[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1]


def split_passages(text: str, size: int = 1200) -> List[str]:
    """Split on paragraph boundaries into passages of roughly `size` characters."""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=[A-Z0-9#•\-\*])", text) if p.strip()]
    out: List[str] = []
    buf = ""
    for p in paras:
        while len(p) > size * 1.5:  # one huge paragraph: cut at a sentence end
            cut = p.rfind(". ", 0, size)
            cut = cut + 1 if cut > size // 3 else size
            if buf:
                out.append(buf)
                buf = ""
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if len(buf) + len(p) + 1 <= size:
            buf = f"{buf}\n{p}" if buf else p
        else:
            if buf:
                out.append(buf)
            buf = p
    if buf:
        out.append(buf)
    return out


def bm25_scores(passages: Sequence[str], query_terms: Iterable[str], k1: float = 1.4, b: float = 0.75) -> List[float]:
    q = list(dict.fromkeys(query_terms))
    if not passages or not q:
        return [0.0] * len(passages)
    docs = [Counter(terms(p)) for p in passages]
    lengths = [sum(d.values()) or 1 for d in docs]
    avg = sum(lengths) / len(lengths)
    n = len(docs)
    scores = []
    for d, length in zip(docs, lengths):
        s = 0.0
        for t in q:
            tf = d.get(t, 0)
            if not tf:
                continue
            df = sum(1 for x in docs if t in x)
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            s += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / avg))
        scores.append(s)
    return scores


def select_passages(text: str, query_terms: Sequence[str], budget: int) -> str:
    """The most relevant parts of `text` within `budget` characters, in reading order."""
    if len(text) <= budget:
        return text
    passages = split_passages(text)
    if not passages:
        return text[:budget]
    scores = bm25_scores(passages, query_terms)
    # The opening passage (title, abstract, lede) is almost always worth keeping
    order = [0] + sorted(range(1, len(passages)), key=lambda i: scores[i], reverse=True)
    chosen, used = [], 0
    for i in order:
        cost = len(passages[i]) + 6
        if used + cost > budget:
            continue
        chosen.append(i)
        used += cost
    chosen.sort()
    pieces, prev = [], -1
    for i in chosen:
        if prev != -1 and i != prev + 1:
            pieces.append("[…]")
        pieces.append(passages[i])
        prev = i
    return "\n".join(pieces)
