"""
web_research_agent/modes.py
===========================
Research modes: what kind of reader the report is for, and the structure it
must follow.

    general  — a researched answer to any question
    paper    — studying a research paper or academic topic: a full study guide
    compare  — choosing between options: tables, trade-offs, "pick X when…"
    news     — analyst brief: what happened, timeline, numbers, what to watch
    explain  — learning a concept from scratch: intuition first, then depth

Each mode gives the planner its search angles and the writer a fixed section
layout, so the same kind of question always produces the same kind of
document — a reader studying ten papers gets ten guides with the same shape.
"""

import re
from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class Mode:
    id: str
    label: str
    reader: str             # who the report is written for
    planner_angles: str     # search angles the planner should cover
    template: str           # section layout the writer must follow
    academic: bool = False  # search scholarly indexes by default
    news: bool = False      # search news by default


GENERAL = Mode(
    id="general",
    label="Research report",
    reader="a professional who wants a well-sourced, balanced answer they can act on",
    planner_angles="overview/definition, how it works, evidence and data, real-world use and examples, "
                   "limitations and criticism, recent developments",
    template="""\
# <Specific, descriptive title>

> **Bottom line:** <the answer in 2 sentences, with citations>

## TL;DR
- <3–5 bullets: the most important findings, each cited>

## Key findings
### <Finding 1 as a short claim>
<explanation with evidence, numbers and citations>
### <Finding 2> …
(3–6 findings)

## How it works / background
<the context a reader needs to understand the findings>

## Evidence at a glance
| Claim | Evidence | Strength | Sources |
|---|---|---|---|
(one row per major claim; Strength = Strong / Moderate / Weak depending on how many independent, reliable sources agree)

## Where sources disagree
<conflicting claims and why they might differ; write "No significant disagreements found." if none>

## Practical implications
- <what this means for someone acting on it>

## Gaps & open questions
- <what the sources did not answer or answered weakly>
""",
)

PAPER = Mode(
    id="paper",
    label="Paper study guide",
    reader="a student or researcher studying this paper/topic in depth who needs to fully understand it, "
           "explain it to others, and judge its contribution",
    planner_angles="the paper itself (exact title, authors, arXiv/DOI), the method explained, "
                   "benchmarks/experimental results, limitations and critiques, follow-up and related work, "
                   "code implementations and reproductions",
    academic=True,
    template="""\
# <Paper title> — Study Guide

> **At a glance** — **Authors:** <names> · **Year / venue:** <…> · **Link:** <url> · **Citations:** <if known>
> **One-sentence summary:** <what the paper does and why it matters>

## TL;DR
- <3–5 bullets: problem, idea, key result, why it matters — cited>

## 1. The problem
<What problem the paper tackles, why it matters, and what was lacking in prior approaches.>

## 2. Background you need first
<The prerequisite concepts, each explained in 2–3 plain sentences.>

| Term | Meaning in this paper |
|---|---|
(5–10 key terms)

## 3. Core idea in plain words
<The key insight explained with an intuition or analogy before any technical detail.>

## 4. Method — step by step
1. <step> …
<Explain architecture/algorithm/proof structure. Describe important equations in words: what each part
represents and why it is there. Use a fenced code block only for pseudo-code that clarifies the algorithm.>

## 5. Experimental setup
| Aspect | Details |
|---|---|
| Datasets / benchmarks | … |
| Baselines compared | … |
| Metrics | … |
| Compute / scale | … (if reported) |

## 6. Key results
| Result | Number / finding | Compared to | Source |
|---|---|---|---|
<Then 2–4 sentences on what the results actually show and how strong they are.>

## 7. Contributions
- <What is genuinely new: method, dataset, analysis, theory>

## 8. Limitations & critiques
- **Stated by the authors:** …
- **Raised by others:** … (only if sources mention them)

## 9. How it relates to other work
| Work | Relationship (builds on / competes with / extends) | Source |
|---|---|---|

## 10. Impact & follow-up
<Adoption, notable follow-up papers, implementations/code repos, citation count if known.>

## 11. How to read the paper
<Suggested reading order of the paper's sections, what to skim on the first pass, which figures/tables matter most.>

## 12. Check your understanding
1. **<question>** — <short answer>
(5 questions that test real understanding, not trivia)

## Gaps & open questions
- <open research questions and what these sources could not confirm>
""",
)

COMPARE = Mode(
    id="compare",
    label="Comparison",
    reader="someone deciding between options who needs an objective, criteria-based comparison",
    planner_angles="each option's features and design, performance/benchmarks, pricing/cost, "
                   "developer or user experience, limitations, head-to-head comparisons, adoption",
    template="""\
# <Option A> vs <Option B> (…): <what is being decided>

> **Verdict:** <one or two sentences: which fits which situation, cited>

## TL;DR
- <3–5 bullets>

## What is being compared
<One short paragraph per option: what it is and who makes it.>

## Side-by-side
| Criterion | <Option A> | <Option B> | … |
|---|---|---|---|
(8–12 criteria: purpose, approach, performance, cost, ecosystem, maturity, learning curve, limits…;
cite cells where possible; write "Not found" rather than guessing)

## Strengths and weaknesses
### <Option A>
- ✅ …
- ⚠️ …
### <Option B> …

## Performance & evidence
<benchmarks, data, case studies — note who ran each benchmark>

## Choose <A> when… / Choose <B> when…
- **Choose <A> when** …
- **Choose <B> when** …

## Where sources disagree
<conflicting claims; "No significant disagreements found." if none>

## Gaps & open questions
- …
""",
)

NEWS = Mode(
    id="news",
    label="Analyst brief",
    reader="an analyst who needs the current state of affairs, the facts and numbers, and what to watch next",
    planner_angles="latest developments, timeline of key events, key figures and data, stakeholders and "
                   "their positions, market/industry impact, expert analysis, what happens next",
    news=True,
    template="""\
# <Topic>: <what is happening>

> **Situation in one line:** <cited>  ·  **As of:** <latest date found in the sources>

## Key takeaways
- <4–6 bullets, most important first, cited>

## Timeline
| Date | Event | Source |
|---|---|---|
(chronological; use the dates stated in sources)

## Key numbers
| Metric | Value | Context | Source |
|---|---|---|---|

## Who's involved
| Party | Role / position | Source |
|---|---|---|

## Analysis
### Drivers
### Implications
<for markets, industry, users, policy — as relevant>

## Where sources disagree
<conflicting reports or interpretations; "No significant disagreements found." if none>

## What to watch next
- <upcoming events, decisions, indicators>

## Gaps & open questions
- <unconfirmed reports, missing data>
""",
)

EXPLAIN = Mode(
    id="explain",
    label="Explainer",
    reader="a curious learner new to the topic who wants to really understand it, step by step",
    planner_angles="simple definition and intuition, how it works step by step, concrete examples, "
                   "common misconceptions, history/origin, where to learn more",
    template="""\
# <Topic>, explained

> **In one sentence:** <plain-language definition, cited>

## The intuition
<An analogy or everyday example that makes the idea click.>

## How it works, step by step
1. …

## A worked example
<A concrete, realistic example walked through from start to finish.>

## Key terms
| Term | Plain meaning |
|---|---|

## Common misconceptions
- **Myth:** … — **Reality:** … (cited)

## Where it's used
- …

## Limitations
- …

## Learning path
1. **Start with:** … 2. **Then:** … 3. **Go deeper:** … (point to the sources that suit each step)

## Gaps & open questions
- …
""",
)

MODES: Dict[str, Mode] = {m.id: m for m in (GENERAL, PAPER, COMPARE, NEWS, EXPLAIN)}

_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)


def find_urls(text: str) -> list:
    return [u.rstrip(".,;") for u in _URL.findall(text)][:5]


def strip_urls(text: str) -> str:
    return " ".join(_URL.sub(" ", text).split())


def guess_mode(query: str) -> str:
    """Keyword fallback for when the planner can't classify the question."""
    q = query.lower()
    if re.search(r"arxiv\.org|doi\.org|\bdoi:|\.pdf\b|\bpaper\b|\bpublication\b|\bpreprint\b|\bstudy guide\b", q):
        return "paper"
    if re.search(r"\bvs\.?\b|\bversus\b|\bcompare\b|\bcomparison\b|\bdifference between\b|\bbetter than\b|\balternatives? to\b", q):
        return "compare"
    if re.search(r"\blatest\b|\bnews\b|\btoday\b|\bthis (week|month)\b|\brecent(ly)?\b|\bannounce", q):
        return "news"
    if re.search(r"^(what is|what are|explain|how does|how do|why does|eli5|teach me)\b", q.strip()):
        return "explain"
    return "general"


def get_mode(mode_id: str) -> Mode:
    return MODES.get(mode_id, GENERAL)
