"""Improve the plan: the AI proposes concrete changes for the failed findings, the program applies them
to the recognised plan, checks it again against the same norms and draws the proposal on the plan."""
from __future__ import annotations

import io
from typing import Optional

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

from .plan import LANG_NAME, PlanReading
from .rag import context_block


class Change(BaseModel):
    element_id: int = Field(description="id of the element that changes")
    element: str = Field(description="its name as on the plan")
    action: str = Field(description="the concrete architectural action, e.g. 'move the wall to the bathroom by 300 mm'")
    new_width_m: Optional[float] = Field(None, description="clear width after the change, m")
    new_length_m: Optional[float] = Field(None, description="length after the change, m")
    new_area_m2: Optional[float] = Field(None, description="area after the change, m2")
    fixes: str = Field(description="which finding(s) this solves, with the norm clause")


class Improvement(BaseModel):
    summary: str = Field(description="2-3 sentences: what changes and why the plan now meets the norms")
    changes: list[Change]
    tradeoffs: list[str] = Field(description="what gets smaller or what must be confirmed")


IMPROVE_SYSTEM = """You are an architect who corrects a floor plan so that it meets the building codes of the Republic of Kazakhstan.
You get the recognised plan (rooms with sizes), the findings of the check and the norm fragments.
Rules:
1. Fix every finding with status 'fail' (and 'warn' when a size change solves it). Use the required values from the
   findings and fragments only; reach them with a small margin (about 0.05–0.1 m or 0.2–0.5 m²).
2. Keep the outer walls and the total area when possible: take space from a neighbouring room, corridor or hall, and
   change that room too (give its new sizes) — it must still meet its own norms.
3. Width × length must give the area (±3%). Give width = the smaller side.
4. Each change is a concrete action with numbers (move a partition by N mm, merge, widen a door...).
5. Do not invent clauses: cite only codes and clauses from the findings or fragments.
Write {lang}."""


def improve_plan(llm, reading: PlanReading, findings: list[dict], ctx: list[dict], lang: str, building: str, klass: str) -> Improvement:
    plan_json = reading.model_dump_json(indent=1, exclude={"elements": {"__all__": {"box_2d"}}})
    issues = "\n".join(f"- [{f['status']}] id={f.get('element_id')} {f['element']}: {f['topic']} — on plan {f['measured']}, "
                       f"required {f['required']} ({f['doc']} п.{f['clause']})" for f in findings if f["status"] in ("fail", "warn"))
    prompt = (f"Building type: {building}. Comfort class: {klass}.\n\nRECOGNISED PLAN (JSON):\n{plan_json}\n\n"
              f"FINDINGS TO FIX:\n{issues}\n\nNORM FRAGMENTS:\n{context_block(ctx)}")
    return llm.json(prompt, Improvement, IMPROVE_SYSTEM.format(lang=LANG_NAME[lang]), temperature=0.2)


def apply(reading: PlanReading, imp: Improvement) -> PlanReading:
    """The plan with the proposed sizes; the changed values count as written (they are the design now)."""
    by_id = {c.element_id: c for c in imp.changes}
    els = []
    for e in reading.elements:
        c = by_id.get(e.id)
        if c is None:
            els.append(e)
            continue
        w = c.new_width_m if c.new_width_m is not None else e.width_m
        l = c.new_length_m if c.new_length_m is not None else e.length_m
        a = c.new_area_m2 if c.new_area_m2 is not None else (round(w * l, 1) if w and l else e.area_m2)
        els.append(e.model_copy(update={"width_m": w, "length_m": l, "area_m2": a, "source": "written"}))
    return reading.model_copy(update={"elements": els})


def _font(size: int):
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def scale_factors(e, c: Change, bw: float, bh: float) -> tuple[float, float]:
    """How much the room's box on the image grows along x and y; bw, bh: its size in pixels.
    With widths and lengths: each side by its own ratio (the shorter side on the image is the width);
    with areas only: both sides by the square root of the area ratio."""
    old = (e.width_m or 0, e.length_m or 0)
    new = (c.new_width_m or old[0], c.new_length_m or old[1])
    kx = ky = 1.0
    if all(old) and all(new):
        short_x = bw <= bh
        kx = (new[0] / old[0]) if short_x else (new[1] / old[1])
        ky = (new[1] / old[1]) if short_x else (new[0] / old[0])
    elif c.new_area_m2 and e.area_m2:
        kx = ky = (c.new_area_m2 / e.area_m2) ** 0.5
    return min(1.8, max(0.5, kx)), min(1.8, max(0.5, ky))


def scaled_box(e, c: Change, img_w: int, img_h: int) -> list[int]:
    """The room's box_2d (0..1000) after the change, grown around its centre."""
    y0, x0, y1, x1 = e.box_2d
    kx, ky = scale_factors(e, c, (x1 - x0) * img_w, (y1 - y0) * img_h)
    cx, cy, hw, hh = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * kx / 2, (y1 - y0) * ky / 2
    return [round(max(0, cy - hh)), round(max(0, cx - hw)), round(min(1000, cy + hh)), round(min(1000, cx + hw))]


def draw(png: bytes, reading: PlanReading, imp: Improvement) -> bytes:
    """The proposal on the plan: the changed rooms get a dashed brass outline grown or shrunk to the new size and a label old → new."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    W, H = img.size
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    font = _font(max(13, W // 62))
    brass = (201, 138, 52)
    els = {e.id: e for e in reading.elements}
    for i, c in enumerate(imp.changes, 1):
        e = els.get(c.element_id)
        if e is None or len(e.box_2d) != 4:
            continue
        y0, x0, y1, x1 = [v / 1000 for v in e.box_2d]
        bw, bh = (x1 - x0) * W, (y1 - y0) * H
        # the plan's longer side on the image matches the room's length
        old = (e.width_m or 0, e.length_m or 0)
        new = (c.new_width_m or old[0], c.new_length_m or old[1])
        kx, ky = scale_factors(e, c, bw, bh)
        cx, cy = (x0 * W + x1 * W) / 2, (y0 * H + y1 * H) / 2
        nb = (cx - bw * kx / 2, cy - bh * ky / 2, cx + bw * kx / 2, cy + bh * ky / 2)
        d.rectangle(nb, fill=brass + (40,))
        step, dash = 14, 8
        for x in range(int(nb[0]), int(nb[2]), step):
            d.line([(x, nb[1]), (min(x + dash, nb[2]), nb[1])], fill=brass + (255,), width=4)
            d.line([(x, nb[3]), (min(x + dash, nb[2]), nb[3])], fill=brass + (255,), width=4)
        for y in range(int(nb[1]), int(nb[3]), step):
            d.line([(nb[0], y), (nb[0], min(y + dash, nb[3]))], fill=brass + (255,), width=4)
            d.line([(nb[2], y), (nb[2], min(y + dash, nb[3]))], fill=brass + (255,), width=4)
        a_old = e.area_m2
        a_new = c.new_area_m2 or (round(new[0] * new[1], 1) if all(new) else None)
        label = f"{i}. " + (f"{a_old:g} → {a_new:g} м²" if a_old and a_new else f"{old[0]:g} → {new[0]:g} м")
        tb = d.textbbox((0, 0), label, font=font)
        tx, ty = nb[0] + 6, nb[3] - (tb[3] - tb[1]) - 12
        d.rounded_rectangle((tx - 5, ty - 4, tx + tb[2] - tb[0] + 5, ty + tb[3] - tb[1] + 6), radius=6, fill=(20, 16, 12, 225))
        d.text((tx, ty), label, fill=(240, 200, 140, 255), font=font)
    img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
