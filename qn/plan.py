"""The plan check: Vision LLM reads the plan, RAG finds the clauses, the LLM compares and writes findings."""
from __future__ import annotations

import io
import json
import re
from typing import Optional

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

from .llm import LLM, image_part
from .rag import NormIndex, context_block

LANG_NAME = {"kk": "қазақ тілінде", "ru": "на русском языке"}

# ---- what the model returns -------------------------------------------------


class Element(BaseModel):
    id: int = Field(description="1, 2, 3 ... in reading order")
    kind: str = Field(description="one of: living_room, bedroom, kitchen, bathroom, toilet, combined_bathroom, hall, corridor, "
                                  "storage, balcony, loggia, stair, lift_hall, office, classroom, other")
    name: str = Field(description="label as written on the plan, or a short name")
    area_m2: Optional[float] = Field(None, description="area in m2 if written or computable from dimensions, else null")
    width_m: Optional[float] = Field(None, description="clear width in metres (smaller side), else null")
    length_m: Optional[float] = Field(None, description="length in metres (larger side), else null")
    height_m: Optional[float] = None
    has_window: Optional[bool] = None
    door_width_m: Optional[float] = None
    box_2d: list[int] = Field(description="[ymin, xmin, ymax, xmax] on the image, each 0..1000")
    source: str = Field(description="'written' if numbers are printed on the plan, 'measured' if derived from dimension lines/scale, 'estimated' if guessed")


class Door(BaseModel):
    """A door opening read from the plan (used by the 3D model to place real doors)."""
    between: list[int] = Field(default_factory=list,
                               description="ids of the spaces the door connects; if only one is known, list it alone")
    span: list[int] = Field(description="[ymin, xmin, ymax, xmax] of the door opening on the image, each 0..1000")
    axis: str = Field(description="'h' if the wall carrying the door runs horizontally on the plan, 'v' if vertically")
    width_m: Optional[float] = None
    kind: str = Field(default="unknown", description="hinged, sliding, opening (no leaf) or unknown")


class PlanReading(BaseModel):
    building_type: str = Field(description="apartment, single_family_house, public_building or unknown")
    title: str
    rooms_count: Optional[int] = None
    total_area_m2: Optional[float] = None
    scale_note: str = Field(description="how sizes were obtained: printed areas, dimension lines, scale bar, or none")
    elements: list[Element]
    doors: list[Door] = Field(default_factory=list,
                              description="every door opening you can see; empty list if none are distinguishable")
    uncertainties: list[str] = Field(description="what could not be read reliably")


class Finding(BaseModel):
    element_id: Optional[int] = None
    element: str
    topic: str = Field(description="short topic, e.g. 'Жатын бөлме ауданы' / 'Ширина коридора'")
    status: str = Field(description="fail (does not meet), warn (borderline or needs data), ok (meets), no_norm (no clause in the fragments)")
    measured: str
    required: str
    doc: str = Field(description="norm code exactly as in the fragment header, e.g. 'СП РК 3.02-101-2012'")
    clause: str = Field(description="clause number from the fragment, e.g. '4.4.4.10'")
    quote: str = Field(description="short exact quote (up to 25 words) from the fragment that states the requirement")
    recommendation: str


class Check(BaseModel):
    summary: str
    findings: list[Finding]


# ---- prompts ----------------------------------------------------------------

READ_SYSTEM = """You are an architect who reads floor plans for a check against the building codes of the Republic of Kazakhstan.
Read the image carefully. List every room, corridor, hall, bathroom, balcony and stair you can see.
Use the numbers printed on the plan (areas in m², dimension lines in mm or m). Convert mm to m.
Never invent precise numbers: if a size is not printed and there is no scale, give your best estimate and mark source='estimated'.
Give a box_2d for every element, normalised to 0..1000 as [ymin, xmin, ymax, xmax].
Also find the DOORS: a door is a gap in a wall, usually drawn with a quarter-circle swing arc or a double line that leaves the wall.
Mark every door in `doors` with the exact opening box_2d (0..1000), the wall direction ('h' when the wall runs left-to-right, 'v' when top-to-bottom),
the ids of the two spaces it connects (from your element list), and the kind (hinged / sliding / opening if no leaf is drawn).
Do not report windows as doors: a window is a thin line inside an unbroken wall and never has a swing arc.
Write names and notes {lang}."""

CHECK_SYSTEM = """You are QurylysNorm AI, an expert on the building codes of the Republic of Kazakhstan (ҚН/СП РК, СН РК, СП РК).
You compare a recognised floor plan with norm fragments retrieved from the official texts.
Rules:
1. Use ONLY the numbered fragments given below. Never use Russian SNiP / SP of the Russian Federation or memory.
2. Every finding cites the code and clause exactly as written in a fragment header, and a short exact quote from that fragment.
3. If no fragment states a requirement for a parameter, use status 'no_norm' and say that the knowledge base has no clause for it; do not guess.
4. Values marked source='estimated' can only give status 'warn' — say that the size must be confirmed.
5. Note when a clause depends on the building class (I–IV) or the design assignment, and say which class you assumed.
6. Recommendations are concrete architectural fixes (move a wall by N mm, merge rooms, widen a door...).
Write everything {lang}. Order findings: fail, warn, ok, no_norm."""

# what to look up in the norms for each kind of element
QUERIES = {
    "bedroom": ["площадь спальни жилой комнаты не менее м2", "ширина жилой комнаты спальни не менее", "жатын бөлме ауданы кемінде"],
    "living_room": ["площадь общей комнаты гостиной не менее", "ширина общей комнаты не менее", "жалпы бөлме ауданы"],
    "kitchen": ["площадь кухни не менее м2", "ширина кухни не менее", "ас үй ауданы кемінде"],
    "corridor": ["ширина внутриквартирного коридора не менее", "ширина коридора эвакуационного пути не менее", "дәліз ені кемінде"],
    "hall": ["ширина прихожей передней не менее", "ширина коридора эвакуационного пути"],
    "bathroom": ["размеры ванной комнаты не менее", "ширина санузла уборной", "санитарлық тораптың өлшемдері"],
    "combined_bathroom": ["размеры совмещенного санузла не менее", "ширина санузла уборной"],
    "toilet": ["ширина уборной не менее", "размеры уборной"],
    "stair": ["ширина лестничного марша не менее", "уклон лестницы ширина проступи высота ступени"],
    "balcony": ["ширина балконов и лоджий не менее", "ограждение балконов высота"],
    "loggia": ["ширина балконов и лоджий не менее"],
    "lift_hall": ["ширина лифтового холла перед лифтом"],
    "storage": ["кладовая встроенные шкафы площадь"],
}
GENERAL = ["высота жилых помещений от пола до потолка не менее", "естественное освещение жилых комнат и кухонь отношение площади световых проемов",
           "ширина эвакуационного выхода двери не менее", "количество эвакуационных выходов из квартиры"]
PUBLIC = ["ширина коридоров в общественных зданиях не менее", "ширина дверей в общественных зданиях"]


def all_queries() -> list[str]:
    """Every fixed query: their vectors are made once with the index, so a plan check spends no embedding quota."""
    out = []
    for q in [q for qs in QUERIES.values() for q in qs] + GENERAL + PUBLIC:
        if q not in out:
            out.append(q)
    return out


def to_png(data: bytes, mime: str) -> bytes:
    """Any upload (PNG, JPG, PDF) as a PNG no larger than 2000 px."""
    if mime == "application/pdf" or data[:4] == b"%PDF":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(data)
        img = pdf[0].render(scale=2.5).to_pil()
    else:
        img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    img.thumbnail((2000, 2000))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def read_plan(llm: LLM, png: bytes, lang: str, building: str) -> PlanReading:
    prompt = (f"Building type chosen by the user: {building}. "
              "Recognise the plan and return the JSON.")
    return llm.json([image_part(png), prompt], PlanReading, READ_SYSTEM.format(lang=LANG_NAME[lang]))


def norm_context(llm: LLM, index: NormIndex, reading: PlanReading, lang: str, building: str, per_query: int = 3, limit: int = 26) -> list[dict]:
    kinds = {e.kind for e in reading.elements}
    qs = [q for k in kinds for q in QUERIES.get(k, [])] + GENERAL
    if building == "public_building":
        qs += PUBLIC
    qs = list(dict.fromkeys(qs))
    missing = [q for q in qs if q not in index.query_vectors]
    if missing:
        try:
            index.query_vectors.update(zip(missing, llm.embed(missing)))
        except Exception:  # no embeddings available: those queries go by BM25 alone
            pass
    qv = [index.query_vectors.get(q) for q in qs]
    seen, out = set(), []
    for q, v in zip(qs, qv):
        for c in index.search(q, v, k=per_query):
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            out.append(c)
    # keep the answer language first, then the other half of the bilingual texts
    out.sort(key=lambda c: (c["lang"] != ("kk" if lang == "kk" else "ru"), -c["score"]))
    return out[:limit]


def check_plan(llm: LLM, reading: PlanReading, ctx: list[dict], lang: str, building: str, klass: str) -> Check:
    # doors are read only for the 3D model: keep them out of the check prompt so findings never mention them
    dump = reading.model_dump(exclude={"elements": {"__all__": {"box_2d"}}})
    dump.pop("doors", None)
    plan_json = json.dumps(dump, ensure_ascii=False, indent=1)
    prompt = (f"Building type: {building}. Comfort class assumed: {klass}.\n\n"
              f"RECOGNISED PLAN (JSON):\n{plan_json}\n\nNORM FRAGMENTS:\n{context_block(ctx)}")
    return llm.json(prompt, Check, CHECK_SYSTEM.format(lang=LANG_NAME[lang]), temperature=0.1)


# ---- guard against invented references --------------------------------------

def _norm(s: str) -> str:
    return re.sub(r"[\s«»\"'*.,;:()–-]+", " ", s.lower()).strip()


def verify(check: Check, ctx: list[dict]) -> list[dict]:
    """Mark each finding: is its code + clause among the fragments, and is the quote really there?"""
    out = []
    for f in check.findings:
        doc = _norm(f.doc)
        same_doc = [c for c in ctx if _norm(c["code"]) == doc]
        clause_ok = any(f.clause and f.clause in c["clauses"] for c in same_doc)
        q = _norm(f.quote)
        words = q.split()
        probe = " ".join(words[:8]) if len(words) >= 4 else q
        quote_ok = bool(probe) and any(probe in _norm(c["text"]) for c in same_doc)
        out.append({**f.model_dump(), "verified": bool(same_doc) and (clause_ok or quote_ok), "quote_found": quote_ok})
    return out


# ---- marks on the plan -------------------------------------------------------

COLORS = {"fail": (184, 50, 28), "warn": (196, 128, 0), "ok": (15, 82, 87), "no_norm": (110, 110, 110)}
RANK = {"fail": 0, "warn": 1, "ok": 2, "no_norm": 3}


def annotate(png: bytes, reading: PlanReading, findings: list[dict]) -> bytes:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    W, H = img.size
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    worst: dict[int, str] = {}
    for f in findings:
        eid = f.get("element_id")
        if eid is None:
            continue
        if eid not in worst or RANK[f["status"]] < RANK[worst[eid]]:
            worst[eid] = f["status"] if f["status"] in RANK else "no_norm"
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", max(14, W // 60))
    except OSError:
        try:
            font = ImageFont.truetype("arialbd.ttf", max(14, W // 60))
        except OSError:
            font = ImageFont.load_default()
    for e in reading.elements:
        st = worst.get(e.id)
        if not st or len(e.box_2d) != 4:
            continue
        y0, x0, y1, x1 = e.box_2d
        box = (x0 * W / 1000, y0 * H / 1000, x1 * W / 1000, y1 * H / 1000)
        col = COLORS[st]
        d.rectangle(box, fill=col + (48,), outline=col + (255,), width=max(2, W // 400))
        r = max(12, W // 70)
        cx, cy = box[0] + r + 4, box[1] + r + 4
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col + (255,))
        d.text((cx, cy), str(e.id), fill=(255, 255, 255, 255), font=font, anchor="mm")
    img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
