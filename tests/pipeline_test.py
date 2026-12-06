"""End-to-end check on the sample plan with the real Gemini API (needs .streamlit/secrets.toml and data/index).
Run: python tests/pipeline_test.py [kk|ru]"""
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qn.llm import LLM  # noqa: E402
from qn.plan import annotate, check_plan, norm_context, read_plan, verify  # noqa: E402
from qn.rag import NormIndex  # noqa: E402

lang = sys.argv[1] if len(sys.argv) > 1 else "ru"
sec = tomllib.loads((ROOT / ".streamlit" / "secrets.toml").read_text(encoding="utf-8"))
index = NormIndex(ROOT / "data" / "index")
llm = LLM(sec["GEMINI_API_KEY"], sec.get("CHAT_MODEL"), index.meta["embed_model"])
print("models:", llm.chat_model, llm.embed_model)

png = (ROOT / "assets" / "sample_plan.png").read_bytes()
t0 = time.time()
reading = read_plan(llm, png, lang, "apartment")
print(f"\n== reading ({time.time() - t0:.0f}s): {reading.title}; scale: {reading.scale_note}")
for e in reading.elements:
    print(f"  {e.id}. {e.kind:<18} {e.name:<16} S={e.area_m2} w={e.width_m} l={e.length_m} src={e.source} box={e.box_2d}")
print("  uncertain:", reading.uncertainties)

t1 = time.time()
ctx = norm_context(llm, index, reading, lang, "apartment")
print(f"\n== {len(ctx)} fragments ({time.time() - t1:.0f}s):", ", ".join(f"{c['code'].split()[-1]} п.{c['clause']}" for c in ctx[:14]))

t2 = time.time()
res = check_plan(llm, reading, ctx, lang, "apartment", "III класс")
found = verify(res, ctx)
print(f"\n== check ({time.time() - t2:.0f}s): {res.summary}")
for f in found:
    flag = "OK " if f["verified"] else "?? "
    print(f"  [{f['status']:<7}] {flag}{f['element']} — {f['topic']}: {f['measured']} vs {f['required']} | {f['doc']} п.{f['clause']}")
    print(f"           «{f['quote'][:110]}» → {f['recommendation'][:110]}")
(ROOT / "tests" / "out_marked.png").write_bytes(annotate(png, reading, found))
print(f"\ntotal {time.time() - t0:.0f}s; verified {sum(f['verified'] for f in found)}/{len(found)}")
