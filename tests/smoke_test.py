"""Offline checks (no API key): login hashes, chunking, the reference guard, plan marks and the DOCX report.
Run: python tests/smoke_test.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qn import auth  # noqa: E402
from qn.chunking import chunk  # noqa: E402
from qn.plan import Check, Element, Finding, PlanReading, annotate, verify  # noqa: E402
from qn.report import build_docx  # noqa: E402

h = auth.make_hash("secret-1")
assert auth.check("secret-1", h) and not auth.check("secret-2", h)

text = "4.4.4.10 Площадь спальни должна быть не менее 8 м2 для класса III.\nПродолжение пункта.\n4.4.4.11 Ширина кухни не менее 1,7 м."
cs = chunk(text * 3, "СП РК 3.02-101-2012", "Здания жилые многоквартирные")
assert cs and cs[0]["clause"] == "4.4.4.10", cs

ctx = [{**cs[0], "id": 0, "score": 1.0}]
good = Finding(element_id=1, element="Жатын бөлме", topic="Ауданы", status="fail", measured="7,6 м²", required="≥ 8 м²",
               doc="СП РК 3.02-101-2012", clause="4.4.4.10", quote="Площадь спальни должна быть не менее 8 м2",
               recommendation="Қабырғаны 300 мм жылжыту")
bad = good.model_copy(update={"doc": "СНиП 31-01-2003", "clause": "5.3", "quote": "выдуманная цитата из чужой нормы"})
v = verify(Check(summary="x", findings=[good, bad]), ctx)
assert v[0]["verified"] and v[0]["quote_found"], v[0]
assert not v[1]["verified"], v[1]

png = (ROOT / "assets" / "sample_plan.png").read_bytes()
reading = PlanReading(building_type="apartment", title="test", scale_note="printed", uncertainties=[],
                      elements=[Element(id=1, kind="bedroom", name="Жатын бөлме", area_m2=7.6, box_2d=[150, 520, 380, 880], source="written")])
marked = annotate(png, reading, v)
assert marked[:4] == b"\x89PNG"
docx = build_docx("kk", {"file": "sample_plan.png", "building_label": "Пәтер", "klass": "III", "summary": "Тест",
                         "sources": [{"code": "СП РК 3.02-101-2012", "title": "Здания жилые", "url": "https://example"}]},
                  reading, v, marked)
assert docx[:2] == b"PK"
(ROOT / "tests" / "out_report.docx").write_bytes(docx)
from qn import store  # noqa: E402
from qn.improve import Change, Improvement, apply, draw  # noqa: E402
imp = Improvement(summary="x", tradeoffs=[], changes=[Change(element_id=1, element="bedroom", action="move wall", new_width_m=2.9,
                                                                  new_length_m=3.5, new_area_m2=10.2, fixes="4.4.4.10")])
better = apply(reading, imp)
assert better.elements[0].area_m2 == 10.2 and better.elements[0].source == "written"
assert draw(png, reading, imp)[:4] == b"\x89PNG"
store.ROOT = ROOT / "tests" / "out_store"
tok = store.new_session("tester")
assert store.user_for(tok) == "tester" and store.user_for("nope") is None
cid = store.new_id()
store.save_check("tester", cid, {"id": cid, "ts": 1, "counts": {"fail": 1}}, {"plan": png})
assert store.load_check("tester", cid)["images"]["plan"] == png and store.list_checks("tester")[0]["id"] == cid
store.delete_check("tester", cid)
store.drop_session(tok)
assert store.user_for(tok) is None and not store.list_checks("tester")
print("smoke test: OK")
