"""Only the Vision step on the sample plan (no knowledge base needed). Run: python tests/read_test.py [kk|ru]"""
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qn.llm import LLM  # noqa: E402
from qn.plan import annotate, read_plan  # noqa: E402

lang = sys.argv[1] if len(sys.argv) > 1 else "ru"
sec = tomllib.loads((ROOT / ".streamlit" / "secrets.toml").read_text(encoding="utf-8"))
llm = LLM(sec["GEMINI_API_KEY"], sec.get("CHAT_MODEL"), "gemini-embedding-001")
print("chat model:", llm.chat_model)
png = (ROOT / "assets" / "sample_plan.png").read_bytes()
t = time.time()
r = read_plan(llm, png, lang, "apartment")
print(f"{time.time() - t:.0f}s · {r.title} · rooms={r.rooms_count} total={r.total_area_m2} · {r.scale_note}")
for e in r.elements:
    print(f"  {e.id}. {e.kind:<18} {e.name:<16} S={e.area_m2} w={e.width_m} l={e.length_m} h={e.height_m} win={e.has_window} door={e.door_width_m} [{e.source}] {e.box_2d}")
print("uncertain:", r.uncertainties)
fake = [{"element_id": e.id, "status": "warn"} for e in r.elements]
(ROOT / "tests" / "out_marked.png").write_bytes(annotate(png, r, fake))
