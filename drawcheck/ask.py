"""Answer questions about the parts graph. Read-only: nothing here changes data.

Offline: a tiny pattern parser handles questions like
  "which drawings use part KEY-0806 at revision A?"
With an LLM: agent.py wraps the same functions as tools for a LangGraph agent.
"""
import re


def answer(graph, question: str) -> str:
    q = question.strip()
    m = re.search(r"use[s]?\s+(?:part\s+)?([A-Za-z0-9\- ]+?)(?:\s+at\s+rev(?:ision)?\s+([A-Za-z0-9]+))?\s*\??$", q, re.I)
    if m:
        part, rev = m.group(1).strip(), m.group(2)
        hits = graph.drawings_using(part, rev)
        if not hits:
            return f"No drawing uses {part}" + (f" at revision {rev.upper()}." if rev else ".")
        lines = [f"- {h['drawing']} rev {h['revision']}: {h['qty']} off ({h['file']})" for h in hits]
        return f"{len(hits)} drawing(s) use {part}" + (f" at revision {rev.upper()}" if rev else "") + ":\n" + "\n".join(lines)
    m = re.search(r"(?:what|which) parts.*?(DRW-\d+)", q, re.I)
    if m:
        dwg = m.group(1).upper()
        parts = graph.parts_of(dwg)
        if not parts:
            return f"I have no parts for {dwg}."
        return f"{dwg} uses:\n" + "\n".join(f"- {graph.parts[k]['part_no']} x{qty}" for k, qty in sorted(parts.items()))
    return ("I can answer: 'which drawings use part X (at revision Y)?' "
            "or 'what parts are on DRW-1001?'")
