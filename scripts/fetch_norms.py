"""Download the official texts of the norms from the State fund of normative and technical documents
(ЕГФНТД, new-shop.ksm.kz) and turn them into clean text files in data/norms/.

Run:  python scripts/fetch_norms.py
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "norms"
BASE = "https://new-shop.ksm.kz"

# code, title, link in the fund (checked 2026-12-06 on https://new-shop.ksm.kz/egfntd/ntdgo/kds/)
NORMS = [
    ("СН РК 3.02-01-2023", "Здания жилые многоквартирные",
     "/media/egfntd/ntdgo/%D0%A1%D0%9D_%D0%A0%D0%9A_3.02-01-2023_2.pdf"),
    ("СП РК 3.02-101-2012", "Здания жилые многоквартирные",
     "/media/egfntd/ntdgo/%D0%A1%D0%9F_%D0%A0%D0%9A_3_iRUFCC1.02-101-2012.pdf"),
    ("СН РК 2.02-01-2023", "Пожарная безопасность зданий и сооружений",
     "/media/egfntd/ntdgo/2_02_01_2023.pdf"),
    ("СП РК 2.02-101-2022", "Пожарная безопасность зданий и сооружений",
     "/media/egfntd/ntdgo/C%D0%9F_%D0%A0%D0%9A_2_5p3E3XW.02-101.pdf"),
    ("СП РК 3.02-107-2014", "Общественные здания и сооружения",
     "/media/egfntd/ntdgo/%D0%A1%D0%9F_%D0%A0%D0%9A_3.02-107-2014_80%D0%BD%D0%BA.pdf"),
    ("СН РК 2.04-01-2011", "Естественное и искусственное освещение",
     "/media/egfntd/ntdgo/2_04_01_2011.pdf"),
    ("СП РК 3.06-101-2012", "Проектирование зданий и сооружений с учетом доступности для маломобильных групп населения",
     "/media/egfntd/ntdgo/%D0%A1%D0%9F_%D0%A0%D0%9A_3.06-101-2012.pdf"),
]


def slug(code: str) -> str:
    return re.sub(r"[^0-9A-Za-z]+", "_", code.replace("СН", "SN").replace("СП", "SP").replace("РК", "RK")).strip("_")


def clean(text: str, code: str) -> str:
    num = re.escape(code.split(" ", 2)[-1])
    lines = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        # running page headers and page numbers
        if re.fullmatch(r"(ҚР\s+)?(ҚН|ЕЖ|СН|СП)\s*(РК|ҚР)?\s*" + num + r"\*?", s):
            continue
        if re.fullmatch(r"[IVXLC]+|\d{1,3}", s):
            continue
        lines.append(re.sub(r"\s+", " ", s))
    out = "\n".join(lines)
    out = re.sub(r"-\n(?=[а-яәғқңөұүһі])", "", out)  # words split by hyphen at line end
    return out


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    meta = []
    for code, title, href in NORMS:
        pdf = RAW / f"{slug(code)}.pdf"
        if not pdf.exists():
            print("download", code)
            req = urllib.request.Request(BASE + href, headers={"User-Agent": "Mozilla/5.0"})
            pdf.write_bytes(urllib.request.urlopen(req, timeout=120).read())
        reader = PdfReader(str(pdf))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        text = clean(text, code)
        (OUT / f"{slug(code)}.txt").write_text(text, encoding="utf-8")
        meta.append({"code": code, "title": title, "file": f"{slug(code)}.txt",
                     "url": BASE + href, "pages": len(reader.pages), "chars": len(text)})
        print(f"{code}: {len(reader.pages)} pages, {len(text)} chars")
    (OUT / "sources.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
