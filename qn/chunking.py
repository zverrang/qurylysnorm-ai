"""Split a norm's text into chunks that keep their clause number (пункт / тармақ)."""
from __future__ import annotations

import re

CLAUSE = re.compile(r"^(\d{1,2}(?:\.\d{1,3}){1,4})\.?\s+(?=\S)")
TABLE = re.compile(r"^(Таблица|Кесте)\s+([\dА-ЯA-Z.]+)")
KK_LETTERS = re.compile(r"[әғқңөұүһіӘҒҚҢӨҰҮҺІ]")
CYR = re.compile(r"[а-яА-ЯёЁ]")

# large enough to keep the knowledge base under the free tier's 1000 embeddings a day
MAX = 2600
OVERLAP = 250


def lang_of(text: str) -> str:
    kk = len(KK_LETTERS.findall(text))
    cyr = len(CYR.findall(text)) or 1
    return "kk" if kk / cyr > 0.03 else "ru"


def units(text: str):
    """(clause id, text) blocks in document order."""
    cur_id, cur = "", []
    for line in text.splitlines():
        m = CLAUSE.match(line) or TABLE.match(line)
        if m and cur:
            yield cur_id, "\n".join(cur)
            cur = []
        if m:
            cur_id = m.group(1) if m.re is CLAUSE else f"{m.group(1)} {m.group(2)}"
        cur.append(line)
    if cur:
        yield cur_id, "\n".join(cur)


def chunk(text: str, code: str, title: str):
    chunks = []
    buf, ids = "", []

    def flush():
        nonlocal buf, ids
        if buf.strip():
            chunks.append({"code": code, "title": title, "clause": ids[0] if ids else "",
                           "clauses": ids[:], "lang": lang_of(buf), "text": buf.strip()})
        buf, ids = "", []

    for cid, body in units(text):
        if len(body) > MAX:  # one long clause: cut it into overlapping pieces
            flush()
            start = 0
            while start < len(body):
                piece = body[start:start + MAX]
                chunks.append({"code": code, "title": title, "clause": cid, "clauses": [cid] if cid else [],
                               "lang": lang_of(piece), "text": piece.strip()})
                start += MAX - OVERLAP
            continue
        if len(buf) + len(body) > MAX:
            flush()
        buf += body + "\n"
        if cid and cid not in ids:
            ids.append(cid)
    flush()
    # language halves of bilingual documents: drop pieces of the title pages that carry no text
    return [c for c in chunks if len(c["text"]) > 80]


def embed_text(c: dict) -> str:
    where = f", п. {c['clause']}" if c["clause"] else ""
    return f"{c['code']} «{c['title']}»{where}\n{c['text']}"
