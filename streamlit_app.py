"""QurylysNorm AI — checks a floor plan against the building codes of Kazakhstan (ҚН/СП).

Linked functions in one scenario:
  1. the plan is read by a Vision LLM (rooms, corridors, sizes);
  2. the clauses are found in the official norms (RAG: Gemini embeddings + FAISS + BM25) and compared;
  3. the result is a report «Problem — Norm — Recommendation» (DOCX) and a chat that knows the plan;
  4. the AI proposes changes for what failed, applies them to the plan and checks it again.
The login, the screen and the history of checks and questions survive a page reload (qn/store.py).
"""
from __future__ import annotations

import base64
import html
import io
import json
import secrets as pysecrets
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st
from PIL import Image
from streamlit.components.v1 import html as st_html, iframe as st_iframe

from qn import auth, store
from qn.ai import AI
from qn.i18n import BUILDINGS, KLASS, STATUS, t
from qn.improve import Improvement, apply as apply_changes, draw as draw_changes, improve_plan, scaled_box
from qn.llm import LLM
from qn.plan import Element, PlanReading, annotate, check_plan, norm_context, read_plan, to_png, verify
from qn.rag import NormIndex, context_block

# local labels: the animations switch must render even if an older cached qn.i18n is loaded on the server
ANIM_TXT = {
    "kk": {"label": "Анимациялар", "help": "Камера жүрісінсіз — бөлімдер бірден ауысады"},
    "ru": {"label": "Анимации", "help": "Без проездов камеры — разделы переключаются сразу"},
}
from qn.report import build_docx

ROOT = Path(__file__).parent
INDEX_DIR = ROOT / "data" / "index"
SAMPLES = {"flat": (ROOT / "assets" / "sample_plan.png", "apartment"),
           "house": (ROOT / "assets" / "sample_house.png", "single_family_house")}
VIEWS = ["check", "history", "chat", "base"]
VIEW_ROOMS = {"check": "study", "history": "bedroom", "chat": "living", "base": "dining"}
ORDER = {"fail": 0, "warn": 1, "ok": 2, "no_norm": 3}

st.set_page_config(page_title="QurylysNorm AI", page_icon=str(ROOT / "assets" / "icon.png"), layout="wide",
                   initial_sidebar_state="collapsed")   # the language panel stays out of the way by default

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,400;0,500;0,600;1,500&family=Manrope:wght@300;400;500;600;700&display=swap');

:root{
  --qn-bg:#0B0A09; --qn-surface:#141210; --qn-raise:#1B1815;
  --qn-line:rgba(242,238,232,.12); --qn-ink:#F2EEE8; --qn-body:#DCD5CA;
  --qn-muted:#A39C92; --qn-brass:#D9A45B; --qn-brass-hi:#E4B26C; --qn-on-brass:#191207;
  --qn-fail:#FF7A6E; --qn-warn:#F2B84B; --qn-ok:#7FCBA0; --qn-none:#B3ABA0;
}

html, body, .stApp, .stMarkdown, p, li, label, input, textarea, button{font-family:"Manrope","Source Sans",system-ui,sans-serif}
.stApp{
  color:var(--qn-ink);
  background-color:var(--qn-bg);
  background-image:
    radial-gradient(1100px 560px at 82% -12%, rgba(217,164,91,.12), transparent 62%),
    radial-gradient(900px 520px at 0% 108%, rgba(129,135,150,.10), transparent 60%),
    linear-gradient(rgba(242,238,232,.028) 1px, transparent 1px),
    linear-gradient(90deg, rgba(242,238,232,.028) 1px, transparent 1px);
  background-size:auto, auto, 72px 72px, 72px 72px;
  background-attachment:fixed;
}
::selection{background:rgba(217,164,91,.30)}
[data-testid="stHeader"]{background:transparent}
.block-container{padding-top:2rem;padding-bottom:3rem;max-width:1220px}

h1, h2, .qn-top h1{font-family:"Cormorant Garamond",Georgia,serif!important;font-weight:500!important;letter-spacing:-.01em;color:var(--qn-ink)}
h1{font-size:clamp(34px,4.4vw,46px);line-height:1.08;margin-bottom:.35em}
h2{font-size:27px}
h3{font-family:"Manrope","Source Sans",sans-serif!important;font-size:19px;font-weight:600;color:var(--qn-ink)}
p, .stMarkdown p{font-size:15.5px;line-height:1.65;color:var(--qn-body)}
a{color:var(--qn-brass)}
code{background:rgba(217,164,91,.10);color:#E9C98F;border-radius:6px}
[data-testid="stCaptionContainer"], .qn-meta{color:var(--qn-muted)!important;font-size:13px}

/* --- 3D hero on the login screen --- */
.stApp:has([data-testid="stForm"]) .block-container{max-width:100%;padding:0 0 2.5rem}
.stApp:has([data-testid="stForm"]) [data-testid="stElementContainer"]:has([data-testid="stIFrame"]){
  height:auto!important;flex:0 0 auto!important;margin-top:-16px}
.stApp:has([data-testid="stForm"]) [data-testid="stIFrame"]{
  display:block;width:100%;max-width:100%;height:clamp(400px,66vh,700px)!important;
  margin:0;border:0;background:#0B0A09;border-radius:18px}
@keyframes qnRise{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}

/* --- login card --- */
[data-testid="stForm"]{max-width:430px;margin:-150px auto 0;position:relative;z-index:5;
  background:rgba(16,14,12,.82);border:1px solid rgba(242,238,232,.14);
  border-radius:18px;padding:24px 24px 10px;
  -webkit-backdrop-filter:blur(18px) saturate(120%);backdrop-filter:blur(18px) saturate(120%);
  box-shadow:0 50px 110px -40px #000,0 0 0 1px rgba(217,164,91,.10) inset;
  animation:qnRise .85s .15s cubic-bezier(.2,.7,.2,1) both}
@media (prefers-reduced-motion: reduce){[data-testid="stForm"]{animation:none}}
@media (max-width:900px){
  .stApp:has([data-testid="stForm"]) [data-testid="stIFrame"]{height:clamp(360px,54vh,540px)!important}
  [data-testid="stForm"]{margin-top:-96px;width:calc(100% - 28px)}
}

/* --- header of the working page --- */
.qn-top{padding:4px 0 2px;animation:qnRise .6s cubic-bezier(.2,.7,.2,1) both}
.qn-kicker{font-size:11.5px;font-weight:700;letter-spacing:.2em;text-transform:uppercase;color:var(--qn-brass);margin-bottom:6px}
.qn-top h1{margin:0 0 .2em;font-size:clamp(36px,4.6vw,52px)}
.qn-top h1 em{font-style:italic;color:var(--qn-brass)}
.qn-lead{margin:0 0 12px!important;color:var(--qn-muted)!important;max-width:560px}
.qn-chips{display:flex;flex-wrap:wrap;gap:8px}
.qn-chip{display:inline-flex;align-items:center;gap:7px;padding:5px 12px;border-radius:999px;font-size:12.5px;font-weight:600;
  color:var(--qn-body);background:rgba(242,238,232,.04);border:1px solid var(--qn-line)}
.qn-live{width:7px;height:7px;border-radius:50%;background:var(--qn-ok);box-shadow:0 0 0 3px rgba(127,203,160,.18)}
.qn-saved{font-size:12px!important;line-height:1.45!important;color:var(--qn-muted)!important;margin:4px 0 0!important;text-align:right}
@media (prefers-reduced-motion: reduce){.qn-top{animation:none}}
@media (max-width:640px){.qn-saved{text-align:left}}

/* --- segmented navigation --- */
[data-testid="stButtonGroup"]{background:rgba(242,238,232,.035);border:1px solid var(--qn-line);border-radius:999px;padding:4px;
  display:inline-flex;width:auto}
[data-testid="stButtonGroup"] button{border:0!important;border-radius:999px!important;background:transparent!important;
  padding:6px 18px!important;min-height:36px;color:var(--qn-muted)!important;transition:background .18s ease,color .18s ease}
[data-testid="stButtonGroup"] button p{font-size:14px!important;font-weight:600!important;color:inherit!important}
[data-testid="stButtonGroup"] button[aria-checked="false"]:hover{color:var(--qn-ink)!important;background:rgba(242,238,232,.06)!important}
[data-testid="stButtonGroup"] button[aria-checked="true"]{background:var(--qn-brass)!important;color:var(--qn-on-brass)!important;
  box-shadow:0 8px 20px -12px rgba(217,164,91,.9)}
.qn-rule{height:1px;background:var(--qn-line);margin:6px 0 22px}

/* --- full-screen 3D scene behind the working page --- */
/* the scene iframe is fixed inside the app's own stacking context: scene (1) < veil (2) < interface (3) */
[data-testid="stElementContainer"]:has([data-testid="stIFrame"][src*="scene=live"]){
  position:fixed!important;left:0;top:0;width:100vw;height:100vh;z-index:1;margin:0!important;
  padding:0!important;flex:0 0 auto!important;pointer-events:none}
[data-testid="stIFrame"][src*="scene=live"]{
  width:100vw!important;height:100vh!important;max-width:none!important;
  border:0;border-radius:0;background:#0B0A09;pointer-events:none}

/* the room stays as a dim backdrop: a veil above the scene, the interface above the veil */
html:has([data-testid="stIFrame"][src*="scene=live"]) .stApp{background:transparent!important}
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stMain"]{position:relative}
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stMain"]::before{
  content:"";position:fixed;inset:0;z-index:2;pointer-events:none;
  background-color:rgba(11,10,9,.80);
  background-image:
    radial-gradient(1100px 560px at 82% -12%, rgba(217,164,91,.10), transparent 62%),
    radial-gradient(900px 520px at 0% 108%, rgba(129,135,150,.08), transparent 60%);
  -webkit-backdrop-filter:blur(2px) saturate(112%);backdrop-filter:blur(2px) saturate(112%);
  transition:opacity .45s ease}
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stElementContainer"]:not(:has([data-testid="stIFrame"][src*="scene=live"])){
  position:relative;z-index:3}
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stHeader"]{z-index:5}
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stSidebar"]{z-index:5}

/* a still of the room covers the load gap: no black frame while the 3D frame boots */
.qn-poster{position:fixed;inset:0;z-index:2;pointer-events:none;background-color:#0B0A09;
  background-position:center;background-size:cover;opacity:1;transition:opacity .45s ease}
[data-testid="stElementContainer"]:has(.qn-poster){position:relative!important;z-index:2!important;opacity:1!important;pointer-events:none!important}

/* the interface fades in when the camera has finished a walk (into the flat or between rooms) */
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stElementContainer"]{transition:opacity .6s ease}

/* the chat input sits in a sticky bottom bar with a solid dark background: it is not part of the
   content containers, so it has to step aside for the camera too (it showed as a black strip) */
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stBottom"]{
  transition:opacity .35s ease,transform .35s ease}
html.qn-cine [data-testid="stBottom"]{opacity:0!important;pointer-events:none!important;transform:translateY(16px)}
html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stBottom"] > div{
  background:rgba(11,10,9,.86)!important;-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}

/* the camera travels between rooms: every control steps aside, the flat fills the screen */
html.qn-cine [data-testid="stMain"]::before{opacity:0}
html.qn-cine [data-testid="stElementContainer"]:not(:has([data-testid="stIFrame"][src*="scene=live"])){
  opacity:0!important;pointer-events:none!important;transition:opacity .3s ease}
html.qn-cine [data-testid="stHeader"],html.qn-cine [data-testid="stSidebar"]{
  opacity:0!important;pointer-events:none!important}
@media (prefers-reduced-motion: reduce){
  html:has([data-testid="stIFrame"][src*="scene=live"]) [data-testid="stMain"]::before{transition:none}}

/* --- the entrance door screen, right after the password: the same model, full screen --- */
[data-testid="stElementContainer"]:has([data-testid="stIFrame"][src*="stage=door"]){
  position:fixed!important;left:0;top:0;width:100vw;height:100vh;z-index:60;margin:0!important;
  padding:0!important;flex:0 0 auto!important}
[data-testid="stIFrame"][src*="stage=door"]{
  width:100vw!important;height:100vh!important;max-width:none!important;
  border:0;border-radius:0;background:#070605}
html:has([data-testid="stIFrame"][src*="stage=door"]) .stApp{background:#070605!important}
html:has([data-testid="stIFrame"][src*="stage=door"]) [data-testid="stHeader"],
html:has([data-testid="stIFrame"][src*="stage=door"]) [data-testid="stSidebar"],
html:has([data-testid="stIFrame"][src*="stage=door"]) [data-testid="stToolbar"]{display:none!important}
.st-key-door_enter{display:none!important}

/* --- controls --- */
[data-testid="stBaseButton-primary"],[data-testid="stBaseButton-primaryFormSubmit"]{
  background:var(--qn-brass)!important;border:1px solid var(--qn-brass)!important;color:var(--qn-on-brass)!important;
  font-weight:700!important;border-radius:10px!important;box-shadow:0 10px 24px -14px rgba(217,164,91,.8);
  transition:background .18s ease,transform .18s ease,box-shadow .18s ease}
[data-testid="stBaseButton-primary"] p,[data-testid="stBaseButton-primaryFormSubmit"] p{color:var(--qn-on-brass)!important;font-weight:700!important}
[data-testid="stBaseButton-primary"]:hover,[data-testid="stBaseButton-primaryFormSubmit"]:hover{
  background:var(--qn-brass-hi)!important;border-color:var(--qn-brass-hi)!important;transform:translateY(-1px);
  box-shadow:0 14px 30px -14px rgba(217,164,91,.9)}
[data-testid="stBaseButton-secondary"],[data-testid="stPopoverButton"]{background:rgba(242,238,232,.04)!important;color:var(--qn-ink)!important;
  border:1px solid var(--qn-line)!important;border-radius:10px!important;transition:border-color .18s ease,background .18s ease}
[data-testid="stBaseButton-secondary"]:hover,[data-testid="stPopoverButton"]:hover{border-color:rgba(217,164,91,.55)!important;background:rgba(217,164,91,.08)!important}
[data-testid="stBaseButton-secondary"]:disabled{opacity:.35}

[data-baseweb="input"],[data-baseweb="select"]>div,[data-baseweb="textarea"]{
  background:#110F0D!important;border-color:rgba(242,238,232,.14)!important;border-radius:10px!important}
[data-baseweb="input"]:focus-within,[data-baseweb="select"]>div:focus-within{border-color:var(--qn-brass)!important;box-shadow:0 0 0 1px rgba(217,164,91,.55)!important}
[data-testid="stFileUploaderDropzone"]{background:rgba(217,164,91,.04);border:1px dashed rgba(217,164,91,.45);border-radius:14px}
[data-testid="stSidebar"]{background:#0D0B0A;border-right:1px solid var(--qn-line)}
[data-testid="stSidebar"] .block-container{padding-top:2rem}
[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .qn-card){
  border-color:var(--qn-line)!important;border-radius:16px!important;
  background:linear-gradient(180deg,rgba(27,24,21,.86),rgba(20,18,16,.86));transition:border-color .2s ease}
[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .qn-card):hover{border-color:rgba(217,164,91,.32)!important}
[data-testid="stChatMessage"]{background:rgba(242,238,232,.03);border:1px solid var(--qn-line);border-radius:14px}
/* Streamlit's default alerts are bright blue and break the palette */
[data-testid="stAlert"]{background:rgba(242,238,232,.04)!important;border:1px solid var(--qn-line)!important;
  border-left:3px solid var(--qn-brass)!important;border-radius:12px!important;box-shadow:none!important}
[data-testid="stAlert"] p,[data-testid="stAlert"] span,[data-testid="stAlert"] div{color:var(--qn-body)!important}
[data-testid="stAlert"] svg{color:var(--qn-brass)!important;fill:var(--qn-brass)!important}
[data-testid="stExpander"] details{background:rgba(242,238,232,.02);border:1px solid var(--qn-line);border-radius:12px}
[data-testid="stImage"] img{border-radius:12px}

/* --- section titles --- */
.qn-h{display:flex;align-items:baseline;gap:12px;margin:30px 0 12px}
.qn-h b{font-family:"Cormorant Garamond",Georgia,serif;font-weight:500;font-size:28px;color:var(--qn-ink)}
.qn-h span{font-size:12px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--qn-brass)}

/* --- KPI tiles --- */
.qn-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0 4px}
.qn-score{grid-column:1/-1;display:flex;align-items:center;gap:16px;--c:var(--rc)}
.qn-score .ring{flex:none;width:62px;height:62px;border-radius:50%;display:grid;place-items:center;
  background:conic-gradient(var(--rc) calc(var(--p) * 1%), rgba(242,238,232,.08) 0)}
.qn-score .ring span{width:48px;height:48px;border-radius:50%;display:grid;place-items:center;background:var(--qn-raise);
  font-family:"Cormorant Garamond",Georgia,serif;font-size:24px;font-weight:600;color:var(--qn-ink)}
.qn-score b.g{font-family:"Manrope",sans-serif;font-size:17px;font-weight:700;color:var(--rc);margin:2px 0}
.qn-score label{margin:0!important}
.qn-kpi{position:relative;padding:14px 16px 12px;border-radius:14px;background:var(--qn-raise);border:1px solid var(--qn-line);overflow:hidden}
.qn-kpi::before{content:"";position:absolute;left:0;right:0;top:0;height:2px;background:var(--c)}
.qn-kpi b{display:block;font-family:"Cormorant Garamond",Georgia,serif;font-weight:500;font-size:38px;line-height:1;color:var(--qn-ink)}
.qn-kpi b small{font-size:22px;color:var(--qn-muted)}
.qn-kpi b i{font-style:normal;color:var(--c)}
.qn-kpi label{display:block;margin-top:6px;font-size:12px;font-weight:600;color:var(--qn-muted)}
.qn-k-fail{--c:var(--qn-fail)}.qn-k-warn{--c:var(--qn-warn)}.qn-k-ok{--c:var(--qn-ok)}.qn-k-no_norm{--c:var(--qn-none)}
@media (max-width:640px){.qn-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}

/* --- empty state --- */
.qn-empty{border:1px solid var(--qn-line);border-radius:18px;padding:22px;
  background:radial-gradient(500px 220px at 100% 0%,rgba(217,164,91,.10),transparent 70%),linear-gradient(180deg,rgba(27,24,21,.7),rgba(16,14,12,.7))}
.qn-empty h3{font-family:"Cormorant Garamond",Georgia,serif!important;font-weight:500;font-size:30px;margin:0 0 14px}
.qn-steps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.qn-step{padding:16px;border-radius:14px;background:rgba(242,238,232,.03);border:1px solid var(--qn-line);transition:border-color .2s ease,transform .2s ease}
.qn-step:hover{border-color:rgba(217,164,91,.4);transform:translateY(-2px)}
.qn-step span{font-size:12px;font-weight:700;letter-spacing:.14em;color:var(--qn-brass)}
.qn-step b{display:block;margin:6px 0 4px;font-size:16px;color:var(--qn-ink)}
.qn-step p{margin:0!important;font-size:13.5px!important;color:var(--qn-muted)!important;line-height:1.5!important}
.qn-step.qn-new{border-color:rgba(217,164,91,.45);background:rgba(217,164,91,.07)}
@media (max-width:640px){.qn-steps{grid-template-columns:1fr}}

/* --- improvement --- */
.qn-cta{display:flex;gap:16px;align-items:center;padding:18px 20px;border-radius:16px;margin-bottom:10px;
  border:1px solid rgba(217,164,91,.4);background:linear-gradient(100deg,rgba(217,164,91,.13),rgba(217,164,91,.03))}
.qn-cta .qn-spark{font-size:26px}
.qn-cta p{margin:0!important}
.qn-change{padding:14px 16px;border-radius:14px;border:1px solid var(--qn-line);background:var(--qn-raise);margin-bottom:10px}
.qn-change .n{display:inline-grid;place-items:center;width:24px;height:24px;border-radius:50%;background:var(--qn-brass);
  color:var(--qn-on-brass);font-size:12px;font-weight:800;margin-right:8px}
.qn-change b{color:var(--qn-ink)}
.qn-change .act{margin:6px 0;color:var(--qn-body);font-size:14px;line-height:1.55}
.qn-delta{display:inline-block;margin:2px 6px 2px 0;padding:3px 10px;border-radius:999px;font-size:12.5px;font-weight:700;
  background:rgba(127,203,160,.10);color:var(--qn-ok);border:1px solid rgba(127,203,160,.3)}
.qn-change .fx{font-size:12.5px;color:var(--qn-muted)}

/* --- history --- */
.qn-hist b{font-size:16px;color:var(--qn-ink)}
[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .qn-card) [data-testid="stImage"] img{max-height:200px;object-fit:contain}
.qn-hist .qn-meta{display:block;margin:2px 0 8px}
.qn-hist .sum{font-size:13.5px;color:var(--qn-muted);margin-top:8px;line-height:1.5}
.qn-tag{display:inline-block;padding:3px 10px;border-radius:999px;font-size:11.5px;font-weight:700;margin:2px 4px 2px 0;
  background:rgba(217,164,91,.12);color:var(--qn-brass);border:1px solid rgba(217,164,91,.38)}

/* --- status --- */
.qn-badge{display:inline-block;padding:3px 11px;border-radius:999px;font-size:12px;font-weight:700;margin:2px 4px 2px 0;
  letter-spacing:.04em;text-transform:uppercase;border:1px solid transparent}
.qn-fail{background:rgba(255,122,110,.12);color:#FF7A6E;border-color:rgba(255,122,110,.38)}
.qn-warn{background:rgba(242,184,75,.12);color:#F2B84B;border-color:rgba(242,184,75,.38)}
.qn-ok{background:rgba(127,203,160,.12);color:#7FCBA0;border-color:rgba(127,203,160,.38)}
.qn-no_norm{background:rgba(179,171,160,.12);color:#B3ABA0;border-color:rgba(179,171,160,.34)}
.qn-quote{border-left:2px solid var(--qn-brass);padding:6px 12px;margin:8px 0;color:#DAD3C7;font-size:14px;
  background:rgba(217,164,91,.06);border-radius:0 8px 8px 0}
.qn-src{font-size:13px;color:var(--qn-muted);margin:2px 0}
.qn-card{display:none}
</style>
""", unsafe_allow_html=True)

# ---- motion: only right after a calculation (the markup gets .qn-a for one run) ------------
_CARD = '[data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .qn-card.qn-a'
st.markdown("<style>" + """
@property --n{syntax:"<integer>";inherits:false;initial-value:0}
@property --p{syntax:"<number>";inherits:true;initial-value:0}
.qn-num{--n:var(--to);counter-reset:n var(--n)}
.qn-num::after{content:counter(n)}
@keyframes qnUp{from{opacity:0;transform:translateY(18px) scale(.98)}to{opacity:1;transform:none}}
@keyframes qnCount{from{--n:0}}
@keyframes qnRing{from{--p:0}}
@keyframes qnPop{0%{opacity:0;transform:scale(.6)}60%{opacity:1;transform:scale(1.08)}100%{transform:none}}
@keyframes qnBlur{from{opacity:0;filter:blur(8px);transform:translateY(6px)}to{opacity:1;filter:none;transform:none}}
@keyframes qnLine{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@keyframes qnSlide{from{opacity:0;transform:translateX(26px)}to{opacity:1;transform:none}}
@keyframes qnWipe{from{clip-path:inset(0 0 100% 0)}to{clip-path:inset(0 0 0 0)}}
@keyframes qnScan{0%{top:0;opacity:0}8%{opacity:1}85%{opacity:1}100%{top:100%;opacity:0}}
@keyframes qnGlow{0%,100%{box-shadow:0 0 0 0 rgba(255,122,110,0)}40%{box-shadow:0 0 0 6px rgba(255,122,110,.22)}}
@keyframes qnSheen{from{background-position:-160% 0}to{background-position:260% 0}}

.qn-h b{position:relative}
@media (prefers-reduced-motion: no-preference){
  /* KPI tiles rise one after another, their numbers count up, the ring fills */
  .qn-kpis.qn-a .qn-kpi{animation:qnUp .6s cubic-bezier(.2,.7,.2,1) both;animation-delay:calc(var(--i) * 80ms + 250ms)}
  .qn-kpis.qn-a .qn-num{animation:qnCount 1.2s cubic-bezier(.16,.8,.3,1) both;animation-delay:calc(var(--i) * 80ms + 350ms)}
  .qn-kpis.qn-a .qn-score .ring{animation:qnRing 1.6s cubic-bezier(.16,.8,.3,1) both .3s}
  .qn-kpis.qn-a .qn-score .qn-num{animation-duration:1.6s;animation-delay:.3s}
  .qn-kpis.qn-a .qn-score b.g{animation:qnBlur .6s ease both 1.3s}
  .qn-kpis.qn-a .qn-kpi::after{content:"";position:absolute;inset:0;pointer-events:none;
    background:linear-gradient(105deg,transparent 35%,rgba(242,238,232,.10) 50%,transparent 65%) no-repeat;background-size:60% 100%;
    animation:qnSheen 1.1s ease both;animation-delay:calc(var(--i) * 80ms + 700ms)}
  /* the plan is scanned: a brass line runs down while the drawing appears behind it */
  [data-testid="stColumn"]:has(.qn-kpis.qn-a) [data-testid="stImage"]{position:relative}
  [data-testid="stColumn"]:has(.qn-kpis.qn-a) [data-testid="stImage"] img{animation:qnWipe 1.3s cubic-bezier(.6,.05,.3,1) both .35s}
  [data-testid="stColumn"]:has(.qn-kpis.qn-a) [data-testid="stImage"]::after{content:"";position:absolute;left:-2%;right:-2%;height:3px;
    background:linear-gradient(90deg,transparent,#E4B26C 20%,#fff3dc 50%,#E4B26C 80%,transparent);
    box-shadow:0 0 22px 6px rgba(217,164,91,.55);animation:qnScan 1.3s cubic-bezier(.6,.05,.3,1) both .35s;pointer-events:none}
  /* titles, summary */
  .qn-h.qn-a b{animation:qnBlur .6s ease both}
  .qn-h.qn-a span{animation:qnPop .5s ease both .25s}
  .qn-h.qn-a b::after{content:"";position:absolute;left:0;right:0;bottom:-4px;height:1px;background:var(--qn-brass);
    transform-origin:left;animation:qnLine .8s cubic-bezier(.2,.7,.2,1) both .2s}
  .qn-sum.qn-a{animation:qnBlur .8s ease both .35s}
  /* change cards slide in, their size chips pop */
  .qn-change.qn-a{animation:qnSlide .55s cubic-bezier(.2,.7,.2,1) both;animation-delay:calc(var(--i) * 110ms + 300ms)}
  .qn-change.qn-a .qn-delta{animation:qnPop .45s ease both;animation-delay:calc(var(--i) * 110ms + var(--j) * 90ms + 650ms)}
  .qn-change.qn-a .n{animation:qnPop .45s ease both;animation-delay:calc(var(--i) * 110ms + 450ms)}
  /* finding cards */
  """ + _CARD + """){animation:qnUp .55s cubic-bezier(.2,.7,.2,1) both}
  """ + _CARD + """) .qn-badge{animation:qnPop .45s ease both}
  """ + _CARD + """) .qn-fail{animation:qnPop .45s ease both,qnGlow 1.4s ease 2}
  """ + "\n".join(f'{_CARD}.qn-ci-{i}){{animation-delay:{0.45 + 0.08 * i:.2f}s}}'
                  f'{_CARD}.qn-ci-{i}) .qn-badge{{animation-delay:{0.7 + 0.08 * i:.2f}s,{0.9 + 0.08 * i:.2f}s}}'
                  for i in range(1, 15)) + """
}
</style>""", unsafe_allow_html=True)


# ---- settings and shared objects -------------------------------------------------

def secret(name: str, default=None):
    """A top-level secret; also found inside a [section] — a key pasted below [users] lands there in TOML."""
    try:
        if name in st.secrets:
            return st.secrets[name]
        for v in st.secrets.values():
            if hasattr(v, "get") and v.get(name) is not None:
                return v.get(name)
    except Exception:
        pass
    return default


@st.cache_resource(show_spinner=False)
def get_llm(key: str, chat_model: str | None, embed_model: str | None) -> LLM:
    return LLM(key, chat_model, embed_model)


@st.cache_resource(show_spinner=False)
def get_index() -> NormIndex | None:
    if not (INDEX_DIR / "vectors.npy").exists():
        return None
    return NormIndex(INDEX_DIR)


ss = st.session_state
ss.setdefault("lang", "kk")
ss.setdefault("user", None)
ss.setdefault("chat", [])
ss.setdefault("questions", [])
ss.setdefault("view", "check")
ss.setdefault("building", "apartment")
ss.setdefault("klass", 2)
ss.setdefault("pmode", "plan")
ss.setdefault("no_anim", False)          # the visitor can switch the cinematic camera off
index = get_index()


# ---- the open check and what survives a reload -------------------------------------

def counts_of(findings: list[dict]) -> dict:
    return {k: sum(1 for f in findings if f["status"] == k) for k in ORDER}


def make_docx(rec: dict, imgs: dict) -> bytes:
    lang = rec.get("lang", "kk")
    meta = {"file": rec.get("file_name", "—"), "building_label": BUILDINGS.get(rec["building"], {}).get(lang, rec["building"]),
            "klass": KLASS[lang][rec["klass"]], "summary": rec.get("summary"), "sources": index.sources if index else []}
    return build_docx(lang, meta, PlanReading.model_validate(rec["reading"]), rec["findings"], imgs.get("marked") or imgs["plan"])


def close_check() -> None:
    for k in ("cid", "rec", "imgs", "docx"):
        ss.pop(k, None)


def open_check(cid: str) -> bool:
    rec = store.load_check(ss.user, cid)
    if not rec or "plan" not in rec.get("images", {}):
        close_check()
        return False
    ss.imgs = rec.pop("images")
    ss.rec, ss.cid = rec, cid
    ss._fresh = ss._fresh_imp = True
    try:
        ss.docx = make_docx(rec, ss.imgs)
    except Exception:
        ss.docx = None
    return True


def restore(user: str, keep_lang: bool = False) -> None:
    state = store.load_state(user)
    lang = ss.lang
    for k in ("lang", "chat", "questions"):
        if state.get(k) is not None:
            ss[k] = state[k]
    if state.get("view") in VIEWS:
        ss.view = state["view"]
    if state.get("pmode") in ("plan", "3d"):
        ss.pmode = state["pmode"]
    if state.get("building") in BUILDINGS:
        ss.building = state["building"]
    if isinstance(state.get("klass"), int) and 0 <= state["klass"] < 4:
        ss.klass = state["klass"]
    if keep_lang:
        ss.lang = lang
    if state.get("cid"):
        open_check(state["cid"])


def start_session(user: str) -> None:
    ss.user = user
    ss.token = store.new_session(user)
    st.query_params["s"] = ss.token


def persist() -> None:
    """Writes the screen state when it changed: a reload comes back to the same place."""
    if not ss.user:
        return
    state = {"lang": ss.lang, "pmode": ss.pmode, "view": ss.view, "cid": ss.get("cid"),
             "building": ss.building, "klass": ss.klass, "chat": ss.chat[-40:], "questions": ss.questions[-100:]}
    key = json.dumps(state, ensure_ascii=False, sort_keys=True, default=str)
    if key != ss.get("_saved"):
        store.save_state(ss.user, state)
        ss._saved = key


def logout() -> None:
    store.drop_session(ss.get("token"))
    st.query_params.clear()
    lang = ss.lang
    for k in list(ss.keys()):
        del ss[k]
    ss.lang = lang


# ---- login ---------------------------------------------------------------------------

# logins are lower-case; UPPER_CASE names under [users] are settings pasted below the section by mistake
users = {k: v for k, v in dict(secret("users", {}) or {}).items() if not k.isupper()}

# login -> door -> app. The password opens the entrance screen; the door itself is the way in.
ss.setdefault("stage", "login")

if not ss.user:
    token = st.query_params.get("s")
    who = store.user_for(token)
    if who and (who in users or (not users and who.startswith("guest-"))):
        ss.user, ss.token = who, token
        ss.stage = "app"                    # a link that carries a session token goes straight to the work
        restore(who)
    elif not users:  # an open app: every browser link gets its own history
        start_session("guest-" + pysecrets.token_hex(4))
        ss.stage = "app"

if users and not ss.user:
    ss.stage = "login"
    with st.sidebar:
        ss.lang = st.radio(t(ss.lang, "lang"), ["kk", "ru"], index=["kk", "ru"].index(ss.lang),
                           format_func=lambda x: {"kk": "Қазақша", "ru": "Русский"}[x], horizontal=True)
        ss.no_anim = st.toggle(ANIM_TXT[ss.lang]["label"], value=ss.no_anim, help=ANIM_TXT[ss.lang]["help"], key="anim_login")
    L = ss.lang
    _noanim = "&anim=0" if ss.no_anim else ""
    st_iframe(f"app/static/hero3d.html?lang={L}{_noanim}", height=680, scrolling=False)
    with st.form("login", border=True):
        st.subheader(t(L, "login_title"))
        u = st.text_input(t(L, "login"), autocomplete="username")
        p = st.text_input(t(L, "password"), type="password", autocomplete="current-password")
        if st.form_submit_button(t(L, "login_btn"), type="primary", use_container_width=True):
            name = u.strip().lower()
            stored = users.get(name)
            if stored and auth.check(p, stored):
                start_session(name)
                restore(name, keep_lang=True)
                ss.stage = "door"                     # the entrance screen: the visitor has to open the door
                ss.boot = pysecrets.token_hex(4)      # a fresh token makes the camera walk in after the door
                st.rerun()
            st.error(t(L, "login_bad"))
    st.stop()

if ss.stage == "door":
    # the same spinning model as the login screen: the camera walks up to its entrance door
    st_iframe(f"app/static/hero3d.html?lang={ss.lang}&stage=door{'&anim=0' if ss.no_anim else ''}", height=1, scrolling=False)
    # the door scene presses this hidden button (same origin) when the visitor opens the door
    if st.button("door-enter", key="door_enter"):
        ss.stage = "app"
        ss.boot = pysecrets.token_hex(4)
        ss.enter_walk = True          # the camera walks in, the interface fades in after the walk
        st.rerun()
    st.stop()

if ss.stage == "login":   # a restored session that never asked for the door
    ss.stage = "app"

L = ss.lang

# the flat itself: one full-screen scene that stays behind the interface and is driven by the tabs
_tour_from = ss.get("tour_from")
_room_now = VIEW_ROOMS.get(ss.view, "study")
_enter = "&enter=1" if ss.get("enter_walk") else ""
# the toggle lives further down the page, so its new value is read from the widget state before the URL is built
if ss.get("anim_app") is not None:
    ss.no_anim = bool(ss.get("anim_app"))
_noanim = "&anim=0" if ss.no_anim else ""
st_iframe(f"app/static/tour3d.html?scene=live&lang={L}&boot={ss.get('boot', '')}{_enter}{_noanim}", height=1, scrolling=False)
ss.tour_from = None
ss.enter_walk = False

# a still of the room we are leaving covers the frame while the 3D loads; the scene drops it when it takes over
if not _enter:
    st.markdown(f"<div class='qn-poster' style=\"background-image:url('app/static/rooms/{_tour_from or _room_now}.jpg')\"></div>",
                unsafe_allow_html=True)

gemini_key = str(secret("GEMINI_API_KEY", "") or "").strip().strip("\"'").strip()  # a pasted key may carry spaces or quotes

if not gemini_key:
    st.error(t(L, "no_key"))
    st.stop()
if index is None:
    st.error(t(L, "no_index"))
    st.stop()

providers, errors = {}, []
if gemini_key:
    try:
        providers["Gemini"] = get_llm(gemini_key, secret("CHAT_MODEL"), secret("EMBED_MODEL") or index.meta.get("embed_model"))
    except Exception as e:  # bad key, no network
        errors.append(f"Gemini: {e.__class__.__name__}")
if not providers:
    st.error(f"{t(L, 'ai_error')} ({'; '.join(errors)})")
    st.stop()

ss.provider = "Gemini"
llm = AI(providers, ["Gemini"], embedder=providers["Gemini"])
chosen = providers["Gemini"]


# ---- header and navigation ---------------------------------------------------------------

def _on_lang():
    if ss.get("f_lang"):
        ss.lang = ss.f_lang


def _on_anim():
    """The toggle sits in a popover that closes on every rerun: take the value from the widget itself."""
    ss.no_anim = bool(ss.get("anim_app"))


def _on_nav():
    if ss.get("nav"):
        if ss.nav != ss.view:
            ss.tour_from = VIEW_ROOMS.get(ss.view)   # the camera starts in the room we are leaving
        ss.view = ss.nav


def _go(view: str):
    ss.view = view


top_l, top_r = st.columns([8, 4], vertical_alignment="bottom")
with top_l:
    who = "" if (ss.user or "").startswith("guest-") else f'<span class="qn-chip">👤 {html.escape(ss.user or "")}</span>'
    st.markdown(f"""<div class="qn-top">
      <div class="qn-kicker">{html.escape(t(L, "hero_kicker"))}</div>
      <h1>QurylysNorm <em>AI</em></h1>
      <p class="qn-lead">{html.escape(t(L, "app_sub"))}</p>
      <div class="qn-chips"><span class="qn-chip"><i class="qn-live"></i>{html.escape(ss.provider)} · {html.escape(chosen.chat_model)}</span>
      <span class="qn-chip">{len(index.chunks)} {t(L, "chunks")} · {len(index.sources)} ҚН/СП</span>{who}</div></div>""",
                unsafe_allow_html=True)
with top_r:
    ss.f_lang = ss.lang
    c_lang, c_set = st.columns([5, 4], vertical_alignment="center")
    c_lang.segmented_control(t(L, "lang"), ["kk", "ru"], format_func=lambda x: {"kk": "ҚАЗ", "ru": "РУС"}[x], key="f_lang",
                             on_change=_on_lang, required=True, label_visibility="collapsed")
    with c_set.popover("⚙ " + t(L, "settings"), use_container_width=True):
        st.toggle(f"⏯ {ANIM_TXT[L]['label']}", value=ss.no_anim, key="anim_app",
                  help=ANIM_TXT[L]["help"], on_change=_on_anim)
        st.caption(f"{t(L, 'model')}: Gemini · {chosen.chat_model} · {llm.embed_model}")
        for err in errors:
            st.caption(f"⚠ {err}")
        if users:
            st.button(t(L, "logout"), on_click=logout, use_container_width=True, key="logout_pop")
    st.markdown(f"<p class='qn-saved'>↻ {html.escape(t(L, 'saved_note'))}</p>", unsafe_allow_html=True)
    if users:
        # a visible way out of the account: the one inside the settings popover is easy to miss
        st.button("⎋  " + t(L, "logout"), on_click=logout, use_container_width=True, key="logout_top")

ss.nav = ss.view
NAV = {"check": "◰", "history": "◷", "chat": "✦", "base": "▤"}
st.segmented_control("nav", VIEWS, format_func=lambda v: f"{NAV[v]}  {t(L, 'nav_' + v)}", key="nav", on_change=_on_nav,
                     required=True, label_visibility="collapsed")

# the section control drives the camera: tour3d watches these four buttons and walks the flat itself
st.markdown("<div class='qn-rule'></div>", unsafe_allow_html=True)


# ---- shared pieces ----------------------------------------------------------------------

def badge(status: str, n: int | None = None) -> str:
    label = STATUS[L].get(status, status)
    return f'<span class="qn-badge qn-{status}">{"" if n is None else f"{n} · "}{html.escape(label)}</span>'


def num(v) -> str:
    return f"{v:g}".replace(".", ",") if isinstance(v, (int, float)) else "—"


def score_of(c: dict | None) -> int | None:
    """Compliance index 0–100: met = 1, needs checking = ½, failed = 0; clauses not found do not count."""
    c = c or {}
    n = c.get("fail", 0) + c.get("warn", 0) + c.get("ok", 0)
    return round(100 * (c.get("ok", 0) + 0.5 * c.get("warn", 0)) / n) if n else None


def count(n: int, a: bool) -> str:
    """A number; right after a calculation it counts up from zero (CSS @property, no script)."""
    return f"<span class='qn-num' style='--to:{int(n)}'></span>" if a else f"{n}"


def score_tile(before: dict, after: dict | None = None, a: bool = False) -> str:
    s0, s1 = score_of(before), score_of(after) if after else None
    sc = s1 if s1 is not None else s0
    if sc is None:
        return ""
    grade, color = next((g, c) for lim, g, c in ((90, "grade_a", "var(--qn-ok)"), (70, "grade_b", "var(--qn-brass)"),
                                                  (50, "grade_c", "var(--qn-warn)"), (-1, "grade_d", "var(--qn-fail)")) if sc >= lim)
    shown = f"{s0} → {s1}" if s1 is not None else f"{sc} / 100"
    return (f"<div class='qn-kpi qn-score' style='--p:{sc};--rc:{color};--i:0'><div class='ring'><span>{count(sc, a)}</span></div>"
            f"<div><label>{html.escape(t(L, 'score'))}</label><b class='g'>{html.escape(t(L, grade))}</b>"
            f"<label>{shown}</label></div></div>")


def kpis(before: dict, after: dict | None = None, a: bool = False) -> str:
    tiles = [score_tile(before, after, a)]
    for i, k in enumerate(ORDER, 1):
        if after is None:
            val = count(before.get(k, 0), a)
        else:
            val = f"<small>{before.get(k, 0)} → </small><i>{count(after.get(k, 0), a)}</i>"
        tiles.append(f"<div class='qn-kpi qn-k-{k}' style='--i:{i}'><b>{val}</b><label>{html.escape(STATUS[L][k])}</label></div>")
    return f"<div class='qn-kpis{' qn-a' if a else ''}'>{''.join(tiles)}</div>"


def img_size(png: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(png)).size


def worst_by_element(findings: list[dict]) -> dict:
    out = {}
    for f in findings or []:
        i = f.get("element_id")
        if i is not None and ORDER.get(f["status"], 9) < ORDER.get(out.get(i), 9):
            out[i] = f["status"]
    return out


def topics_by_element(findings: list[dict]) -> dict:
    out: dict[int, list[str]] = {}
    for f in sorted(findings or [], key=lambda f: ORDER.get(f["status"], 9)):
        i = f.get("element_id")
        if i is not None and len(out.setdefault(i, [])) < 3:
            out[i].append(f"{f['topic']}: {f['measured']} / {f['required']}"[:110])
    return out


def plan3d_src(rec: dict, imgs: dict, furn: bool = True) -> str:
    """The checked plan as a 3D model (static/plan3d.html); the rooms and their status travel in the URL hash."""
    w, h = img_size(imgs["plan"])
    reading = PlanReading.model_validate(rec["reading"])
    s1, tp1 = worst_by_element(rec["findings"]), topics_by_element(rec["findings"])
    imp = Improvement.model_validate(rec["improvement"]) if rec.get("improvement") else None
    s2, tp2 = worst_by_element(rec.get("improved_findings")), topics_by_element(rec.get("improved_findings"))
    changes = {c.element_id: c for c in (imp.changes if imp else [])}
    rooms = []
    for e in reading.elements:
        b = e.box_2d
        if len(b) != 4 or b[2] - b[0] < 8 or b[3] - b[1] < 8:
            continue
        r = {"i": e.id, "n": e.name, "a": e.area_m2, "b": b, "s": s1.get(e.id, "none"), "tp": tp1.get(e.id, [])}
        if imp:
            r.update(s2=s2.get(e.id, r["s"]), tp2=tp2.get(e.id, r["tp"]))
            c = changes.get(e.id)
            if c:
                r["b2"] = scaled_box(e, c, w, h)
                r["a2"] = c.new_area_m2 or (round(c.new_width_m * c.new_length_m, 1) if c.new_width_m and c.new_length_m else e.area_m2)
        rooms.append(r)
    texts = {**STATUS[L], "none": t(L, "p3d_none"), "before": t(L, "was"), "after": t(L, "now"),
             "hint": t(L, "p3d_hint"), "empty": t(L, "p3d_empty")}
    doors = []
    for d in (reading.doors or []):
        s = list(d.span or [])
        if len(s) != 4 or (s[2] - s[0]) < 3 or (s[3] - s[1]) < 3:
            continue                                  # a door is a thin opening, not a room-sized box
        doors.append({"b": s, "a": "v" if d.axis == "v" else "h"})
    data = json.dumps({"aspect": round(w / h, 3), "t": texts, "rooms": rooms, "doors": doors},
                      ensure_ascii=False, separators=(",", ":"))
    return "app/static/plan3d.html" + ("" if furn else "?furn=0") + "#" + quote(data, safe="")


def jpeg_b64(png: bytes, max_w: int = 1500) -> str:
    im = Image.open(io.BytesIO(png)).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def compare(before_png: bytes, after_png: bytes, height: int = 520) -> None:
    """A before / after slider: drag the line across the plan."""
    a, b = jpeg_b64(before_png), jpeg_b64(after_png)
    st_html(f"""<style>
html,body{{margin:0;height:100%;background:transparent;font-family:Manrope,system-ui,sans-serif}}
.cmp{{position:relative;height:100%;border-radius:14px;overflow:hidden;user-select:none;touch-action:none;cursor:ew-resize;background:#fff;outline:none}}
.cmp img{{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none}}
.cmp .top{{clip-path:inset(0 0 0 var(--x))}}
.line{{position:absolute;top:0;bottom:0;left:var(--x);width:2px;margin-left:-1px;background:#D9A45B;box-shadow:0 0 0 1px rgba(25,18,7,.25)}}
.knob{{position:absolute;top:50%;left:var(--x);width:42px;height:42px;margin:-21px 0 0 -21px;border-radius:50%;background:#D9A45B;color:#191207;
  display:grid;place-items:center;font-weight:800;font-size:15px;box-shadow:0 10px 24px -8px rgba(0,0,0,.55);transition:transform .15s}}
.cmp:active .knob,.cmp:focus-visible .knob{{transform:scale(1.08)}}
.tag{{position:absolute;top:10px;padding:5px 11px;border-radius:999px;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
  background:rgba(16,14,12,.84);color:#F2EEE8}}
.tag.l{{left:10px}}.tag.r{{right:10px;color:#E4B26C}}
</style>
<div class="cmp" id="c" style="--x:50%" role="slider" tabindex="0" aria-label="{html.escape(t(L, 'cmp_hint'))}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="50">
  <img src="data:image/jpeg;base64,{a}" alt="">
  <img class="top" src="data:image/jpeg;base64,{b}" alt="">
  <div class="line"></div><div class="knob">⟷</div>
  <span class="tag l">{html.escape(t(L, 'was'))}</span><span class="tag r">{html.escape(t(L, 'now'))}</span>
</div>
<script>
const c = document.getElementById("c");
let p = 50, on = false, touched = false;
function put(v) {{ p = Math.min(100, Math.max(0, v)); c.style.setProperty("--x", p + "%"); c.setAttribute("aria-valuenow", Math.round(p)); }}
function at(x) {{ const r = c.getBoundingClientRect(); put((x - r.left) / r.width * 100); }}
c.addEventListener("pointerdown", e => {{ on = touched = true; c.setPointerCapture(e.pointerId); at(e.clientX); }});
c.addEventListener("pointermove", e => {{ if (on) at(e.clientX); }});
c.addEventListener("pointerup", () => on = false);
c.addEventListener("keydown", e => {{ if (e.key === "ArrowLeft") put(p - 4); if (e.key === "ArrowRight") put(p + 4); touched = true; }});
if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {{   // a short hint of the gesture once
  const t0 = performance.now();
  (function go(now) {{ if (touched) return; const k = Math.min(1, (now - t0) / 1600);
    put(50 + 28 * Math.sin(k * Math.PI) * (1 - k * 0.3)); if (k < 1) requestAnimationFrame(go); else put(50); }})(t0);
}}
</script>""", height=height)


def section(title: str, kicker: str = "", a: bool = False) -> None:
    st.markdown(f"<div class='qn-h{' qn-a' if a else ''}'><b>{html.escape(title)}</b><span>{html.escape(kicker)}</span></div>",
                unsafe_allow_html=True)


def summary(text: str, a: bool = False) -> None:
    st.markdown(f"<p class='qn-sum{' qn-a' if a else ''}'>{html.escape(text)}</p>", unsafe_allow_html=True)


def when(ts) -> str:
    return time.strftime("%d.%m.%Y %H:%M", time.gmtime((ts or 0) + 5 * 3600))  # Kazakhstan, UTC+5


def finding_card(i: int, f: dict, a: bool = False) -> None:
    with st.container(border=True):
        st.markdown(f"<span class='qn-card{f' qn-a qn-ci-{min(i, 14)}' if a else ''}'></span>", unsafe_allow_html=True)
        head = f"**{i}. {html.escape(f['element'])}** — {html.escape(f['topic'])}"
        st.markdown(f"{badge(f['status'])} &nbsp; {head}", unsafe_allow_html=True)
        a, b, c = st.columns([4, 5, 5])
        a.markdown(f"**{t(L, 'col_measured')}:** {f['measured']}")
        b.markdown(f"**{t(L, 'col_required')}:** {f['required']}  \n"
                   f"<span class='qn-meta'>{html.escape(f['doc'])}, п. {html.escape(f['clause'])}</span>",
                   unsafe_allow_html=True)
        c.markdown(f"**{t(L, 'col_fix')}:** {f['recommendation']}")
        if f.get("quote"):
            mark = "✓ " + t(L, "verified") if f.get("quote_found") else ("" if f.get("verified") else "⚠ " + t(L, "unverified"))
            st.markdown(f"<div class='qn-quote'>«{html.escape(f['quote'])}»<br><span class='qn-meta'>{mark}</span></div>",
                        unsafe_allow_html=True)


# ---- 1. plan check --------------------------------------------------------------------

def run_check(reading: PlanReading, building: str, klass: int, file_name: str) -> None:
    with st.status(t(L, "step_search"), expanded=False) as s:
        ctx = norm_context(llm, index, reading, L, building)
        s.update(label=t(L, "step_check"))
        result = check_plan(llm, reading, ctx, L, building, KLASS[L][klass])
        findings = sorted(verify(result, ctx), key=lambda f: ORDER.get(f["status"], 4))
        ss.imgs["marked"] = annotate(ss.imgs["plan"], reading, findings)
        ss.imgs.pop("improved", None)
        ss.rec = {"id": ss.cid, "ts": time.time(), "file_name": file_name, "building": building, "klass": klass, "lang": L,
                  "counts": counts_of(findings), "model": llm.used_model, "summary": result.summary, "skipped": list(llm.failed),
                  "reading": reading.model_dump(), "findings": findings, "ctx": ctx,
                  "improvement": None, "improved_findings": None, "improved_counts": None, "improved_summary": None}
        ss.docx = make_docx(ss.rec, ss.imgs)
        store.save_check(ss.user, ss.cid, ss.rec, {"plan": ss.imgs["plan"], "marked": ss.imgs["marked"]})
        s.update(label=t(L, "done"), state="complete")
    ss._fresh = True
    st.toast(t(L, "done"), icon="✅")


def new_check(png: bytes, file_name: str, building: str, klass: int) -> None:
    with st.status(t(L, "step_read"), expanded=False) as s:
        reading = read_plan(llm, png, L, building)
        s.update(label=t(L, "done"), state="complete")
    ss.cid, ss.imgs = store.new_id(), {"plan": png}
    run_check(reading, building, klass, file_name)


def run_improve() -> None:
    rec = ss.rec
    reading = PlanReading.model_validate(rec["reading"])
    klass = KLASS[L][rec["klass"]]
    with st.status(t(L, "improve_run1"), expanded=False) as s:
        imp = improve_plan(llm, reading, rec["findings"], rec["ctx"], L, rec["building"], klass)
        s.update(label=t(L, "improve_run2"))
        result = check_plan(llm, apply_changes(reading, imp), rec["ctx"], L, rec["building"], klass)
        after = sorted(verify(result, rec["ctx"]), key=lambda f: ORDER.get(f["status"], 4))
        ss.imgs["improved"] = draw_changes(ss.imgs["plan"], reading, imp)
        rec.update(improvement=imp.model_dump(), improved_findings=after, improved_counts=counts_of(after),
                   improved_summary=result.summary, improved_model=llm.used_model)
        store.save_check(ss.user, ss.cid, rec, {"improved": ss.imgs["improved"]})
        s.update(label=t(L, "improve_done"), state="complete")
    ss._fresh_imp = True
    st.toast(t(L, "improve_done"), icon="✨")


def _sample(kind: str) -> None:
    ss.building = SAMPLES[kind][1]
    ss._run_sample = kind


def show_improvement(rec: dict, a: bool = False) -> None:
    imp = Improvement.model_validate(rec["improvement"])
    els = {e["id"]: e for e in rec["reading"]["elements"]}
    summary(imp.summary, a)
    st.markdown(f"<p class='qn-meta'>{t(L, 'before')} → {t(L, 'after')}</p>" + kpis(rec["counts"], rec["improved_counts"], a),
                unsafe_allow_html=True)
    col_plan, col_changes = st.columns([7, 5], gap="large")
    with col_plan:
        if ss.imgs.get("improved"):
            compare(ss.imgs.get("marked") or ss.imgs["plan"], ss.imgs["improved"], height=500)
            st.caption("⟷ " + t(L, "cmp_hint"))
            st.download_button(t(L, "improved_dl"), ss.imgs["improved"], file_name="QurylysNorm_improved.png",
                               mime="image/png", use_container_width=True)
    with col_changes:
        st.markdown(f"**{t(L, 'changes')}**")
        for i, c in enumerate(imp.changes, 1):
            e = els.get(c.element_id, {})
            deltas = []
            for field, new, unit in (("area_m2", c.new_area_m2, "м²"), ("width_m", c.new_width_m, "м"), ("length_m", c.new_length_m, "м")):
                if new is not None and new != e.get(field):
                    deltas.append(f"<span class='qn-delta' style='--j:{len(deltas)}'>{num(e.get(field))} → {num(new)} {unit}</span>")
            st.markdown(f"<div class='qn-change{' qn-a' if a else ''}' style='--i:{min(i, 10)}'><span class='n'>{i}</span><b>{html.escape(c.element)}</b>"
                        f"<div class='act'>{html.escape(c.action)}</div>{''.join(deltas)}"
                        f"<div class='fx'>{html.escape(c.fixes)}</div></div>", unsafe_allow_html=True)
        if imp.tradeoffs:
            st.markdown(f"**{t(L, 'tradeoffs')}**")
            st.markdown("\n".join(f"- {x}" for x in imp.tradeoffs))
    left = [f for f in rec.get("improved_findings") or [] if f["status"] in ("fail", "warn")]
    if left:
        with st.expander(f"{t(L, 'left_issues')} · {len(left)}"):
            for f in left:
                st.markdown(f"{badge(f['status'])} **{html.escape(f['element'])}** — {html.escape(f['topic'])}: "
                            f"{html.escape(str(f['measured']))} / {html.escape(str(f['required']))} "
                            f"<span class='qn-meta'>({html.escape(f['doc'])}, п. {html.escape(f['clause'])})</span>",
                            unsafe_allow_html=True)
    if rec.get("improved_model"):
        st.caption(f"{t(L, 'answered_by')}: {rec['improved_model']}")


if ss.view == "check":
    left, right = st.columns([5, 7], gap="large")
    with left:
        up = st.file_uploader(t(L, "upload"), type=["png", "jpg", "jpeg", "pdf"])
        ss.f_building, ss.f_klass = ss.building, ss.klass
        st.selectbox(t(L, "building"), list(BUILDINGS), format_func=lambda b: BUILDINGS[b][L], key="f_building",
                     on_change=lambda: ss.update(building=ss.f_building))
        st.selectbox(t(L, "klass"), range(4), format_func=lambda i: KLASS[L][i], key="f_klass",
                     on_change=lambda: ss.update(klass=ss.f_klass))
        go = st.button("◰  " + t(L, "run"), type="primary", use_container_width=True, disabled=up is None)
        st.caption(t(L, "samples"))
        s1, s2 = st.columns(2)
        s1.button(t(L, "sample_flat"), use_container_width=True, on_click=_sample, args=("flat",),
                  disabled=not SAMPLES["flat"][0].exists())
        s2.button("🏠 " + t(L, "sample_house"), use_container_width=True, on_click=_sample, args=("house",),
                  disabled=not SAMPLES["house"][0].exists())
        if SAMPLES["house"][0].exists():
            st.download_button("⤓ " + t(L, "sample_house_dl"), SAMPLES["house"][0].read_bytes(), file_name="test_house_plan.png",
                               mime="image/png", type="tertiary")

    sample = ss.pop("_run_sample", None)
    if go or sample:
        try:
            if sample:
                path, kind = SAMPLES[sample]
                new_check(path.read_bytes(), path.name, kind, ss.klass)
            else:
                new_check(to_png(up.getvalue(), up.type), up.name, ss.building, ss.klass)
        except Exception as e:
            st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__}: {str(e)[:200]})")

    rec = ss.get("rec")
    anim, anim_imp = ss.pop("_fresh", False), ss.pop("_fresh_imp", False)  # animate only what has just been calculated or opened
    if not rec:
        with right:
            steps = "".join(f"<div class='qn-step{' qn-new' if i == 4 else ''}'><span>0{i}</span><b>{html.escape(t(L, f'step{i}_t'))}</b>"
                            f"<p>{html.escape(t(L, f'step{i}_d'))}</p></div>" for i in range(1, 5))
            st.markdown(f"<div class='qn-empty'><h3>{html.escape(t(L, 'empty_title'))}</h3><div class='qn-steps'>{steps}</div></div>",
                        unsafe_allow_html=True)
    else:
        with right:
            ss.f_pmode = ss.pmode
            st.segmented_control("plan_mode", ["plan", "3d"], key="f_pmode", required=True, label_visibility="collapsed",
                                 format_func=lambda m: "◰  " + t(L, "view_plan") if m == "plan" else "⬢  " + t(L, "view_3d"),
                                 on_change=lambda: ss.update(pmode=ss.f_pmode))
            if ss.pmode == "3d":
                ss.p3d_furn = st.toggle(t(L, "p3d_furn"), value=ss.get("p3d_furn", True), key="p3d_furn_w",
                                        help=t(L, "p3d_furn_help"))
                st_iframe(plan3d_src(rec, ss.imgs, ss.p3d_furn), height=480, scrolling=False)
            else:
                st.image(ss.imgs.get("marked") or ss.imgs["plan"], use_container_width=True)
            st.markdown(kpis(rec["counts"], a=anim), unsafe_allow_html=True)
        with left:
            st.markdown(f"<p class='qn-meta'>{t(L, 'plan_tab')}: <b>{html.escape(rec.get('file_name') or '')}</b> · "
                        f"{when(rec.get('ts'))}</p>", unsafe_allow_html=True)
            if ss.get("docx"):
                st.download_button("⤓ " + t(L, "download"), ss.docx, file_name="QurylysNorm_report.docx",
                                   mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                   use_container_width=True)

        section(t(L, "results"), BUILDINGS.get(rec["building"], {}).get(L, ""), a=anim)
        if rec.get("model"):
            st.caption(f"{t(L, 'answered_by')}: {rec['model']}")
        for msg in rec.get("skipped") or []:
            st.caption(f"⚠ {msg}")
        if rec.get("summary"):
            summary(rec["summary"], a=anim)
        for i, f in enumerate(rec["findings"], 1):
            finding_card(i, f, a=anim)

        # ---- improvement ----
        section(t(L, "improve_title"), "✦ AI", a=anim)
        bad = [f for f in rec["findings"] if f["status"] in ("fail", "warn")]
        if not bad:
            st.success(t(L, "nothing_to_fix"))
        else:
            if not rec.get("improvement"):
                st.markdown(f"<div class='qn-cta'><span class='qn-spark'>✦</span><p>{html.escape(t(L, 'improve_hint'))}</p></div>",
                            unsafe_allow_html=True)
            label = t(L, "improve_again") if rec.get("improvement") else t(L, "improve_btn")
            if rec.get("improvement"):
                show_improvement(rec, a=anim_imp)
            if st.button("✦  " + label, type="secondary" if rec.get("improvement") else "primary"):
                try:
                    run_improve()
                    st.rerun()
                except Exception as e:
                    st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__}: {str(e)[:200]})")

        # ---- recognised values, editable ----
        section(t(L, "recognised"))
        st.caption(t(L, "edit_hint"))
        r = PlanReading.model_validate(rec["reading"])
        df = pd.DataFrame([{"id": e.id, "name": e.name, "kind": e.kind, "area_m2": e.area_m2, "width_m": e.width_m,
                            "length_m": e.length_m, "has_window": e.has_window, "source": e.source} for e in r.elements])
        edited = st.data_editor(df, hide_index=True, use_container_width=True, disabled=["id"], key=f"editor_{ss.cid}")
        if r.uncertainties:
            st.caption(f"{t(L, 'uncertain')}: " + "; ".join(r.uncertainties))
        if st.button(t(L, "recheck")):
            old = {e.id: e for e in r.elements}
            els = []
            for row in edited.to_dict("records"):
                clean = {k: (None if pd.isna(v) else v) for k, v in row.items()}
                o = old.get(clean["id"])
                changed = o is None or any(getattr(o, f) != clean[f] for f in ("area_m2", "width_m", "length_m"))
                extra = {k: getattr(o, k) for k in ("height_m", "door_width_m")} if o else {}
                els.append(Element(**{**extra, **clean, "box_2d": o.box_2d if o else [0, 0, 0, 0],
                                      "source": "written" if changed else clean["source"]}))
            try:
                run_check(r.model_copy(update={"elements": els}), rec["building"], rec["klass"], rec.get("file_name") or "")
                st.rerun()
            except Exception as e:
                st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__})")


# ---- 2. history ------------------------------------------------------------------------

def _open(cid: str) -> None:
    if open_check(cid):
        ss.view = "check"


def _delete(cid: str) -> None:
    store.delete_check(ss.user, cid)
    if ss.get("cid") == cid:
        close_check()


if ss.view == "history":
    checks = store.list_checks(ss.user)
    section(t(L, "hist_checks"), str(len(checks)))
    if not checks:
        st.info(t(L, "hist_empty"))
    for r in checks:
        with st.container(border=True):
            st.markdown("<span class='qn-card'></span>", unsafe_allow_html=True)
            c_img, c_info, c_act = st.columns([2, 7, 2], vertical_alignment="center")
            thumb = store.image(ss.user, r["id"], "marked")
            if thumb:
                c_img.image(thumb, use_container_width=True)
            cnt = r.get("counts") or {}
            badges = "".join(badge(k, cnt[k]) for k in ORDER if cnt.get(k))
            sc0, sc1 = score_of(cnt), score_of(r.get("improved_counts"))
            if sc0 is not None:
                badges = f"<span class='qn-tag'>◎ {t(L, 'score')}: {sc0}{f' → {sc1}' if sc1 is not None else ''}/100</span>" + badges
            imp = ""
            if r.get("improved_counts"):
                ic = r["improved_counts"]
                imp = f"<span class='qn-tag'>✦ {t(L, 'improved_tag')}: {cnt.get('fail', 0)} → {ic.get('fail', 0)} {STATUS[L]['fail'].lower()}</span>"
            summary = html.escape((r.get("summary") or "")[:220])
            c_info.markdown(f"<div class='qn-hist'><b>{html.escape(r.get('file_name') or '—')}</b>"
                            f"<span class='qn-meta'>{when(r.get('ts'))} · {html.escape(BUILDINGS.get(r.get('building'), {}).get(L, ''))}"
                            f" · {html.escape(r.get('model') or '')}</span>{badges}{imp}<div class='sum'>{summary}</div></div>",
                            unsafe_allow_html=True)
            current = ss.get("cid") == r["id"]
            c_act.button(t(L, "opened") if current else t(L, "open"), key=f"open_{r['id']}", on_click=_open, args=(r["id"],),
                         type="primary", use_container_width=True, disabled=current)
            c_act.button(t(L, "delete"), key=f"del_{r['id']}", on_click=_delete, args=(r["id"],), use_container_width=True)

    section(t(L, "hist_questions"), str(len(ss.questions)))
    if not ss.questions:
        st.caption(t(L, "hist_q_empty"))
    for q in reversed(ss.questions[-30:]):
        with st.expander(f"{when(q.get('ts'))} · {q['q'][:90]}"):
            st.markdown(q.get("a") or "")
            if q.get("model"):
                st.caption(f"{t(L, 'answered_by')}: {q['model']}")
    if ss.questions:
        st.button("✦  " + t(L, "nav_chat"), on_click=_go, args=("chat",))


# ---- 3. chat on the norms -------------------------------------------------------------

CHAT_SYSTEM = """You are QurylysNorm AI, an assistant on the building codes of the Republic of Kazakhstan.
Answer {lang}. Use ONLY the numbered fragments of official norms below; cite them as [n] and name the code and clause
(e.g. «СП РК 3.02-101-2012, п. 4.4.4.10»). If the fragments do not answer the question, say so plainly and suggest
which document to check; never use Russian SNiP / SP RF or memory for numbers. When a requirement depends on the
building class or design assignment, say so. If a checked plan is given, relate the answer to that plan.
Be concise: a direct answer first, then details."""


def show_sources(found: list[dict]) -> None:
    with st.expander(t(L, "sources")):
        for i, c in enumerate(found, 1):
            st.markdown(f"<p class='qn-src'><b>[{i}] {html.escape(c['code'])}, п. {html.escape(c['clause'])}</b></p>",
                        unsafe_allow_html=True)
            st.caption(c["text"][:900])


if ss.view == "chat":
    rec = ss.get("rec")
    use_plan = st.toggle(t(L, "chat_plan_on"), value=rec is not None, disabled=rec is None)
    if ss.chat and st.button(t(L, "clear")):
        ss.chat = []
        st.rerun()
    for m in ss.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("sources"):
                show_sources(m["sources"])
    q = st.chat_input(t(L, "chat_hint"))
    if q:
        ss.chat.append({"role": "user", "content": q})
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            try:
                qv = llm.embed_one(q)
                found = index.search(q, qv, k=8)
                # make sure the answer language is represented
                same = [c for c in found if c["lang"] == L]
                if len(same) < 3:
                    found = index.search(q, qv, k=4, lang=L) + [c for c in found if c["lang"] != L][:4]
                plan = ""
                if use_plan and rec:
                    r = PlanReading.model_validate(rec["reading"])
                    # the checked plan goes into the chat without door boxes: they exist only for the 3D model
                    _dump = r.model_dump(exclude={"elements": {"__all__": {"box_2d"}}})
                    _dump.pop("doors", None)
                    plan = "\n\nCHECKED PLAN:\n" + json.dumps(_dump, ensure_ascii=False, indent=1) + \
                           "\nFINDINGS:\n" + "\n".join(f"- {f['element']}: {f['topic']} — {f['status']} ({f['doc']} п.{f['clause']})"
                                                     for f in rec["findings"])
                history = "\n".join(f"{m['role']}: {m['content']}" for m in ss.chat[-7:-1])
                prompt = f"FRAGMENTS:\n{context_block(found)}{plan}\n\nCONVERSATION SO FAR:\n{history}\n\nQUESTION: {q}"
                lang_name = "қазақ тілінде" if L == "kk" else "на русском языке"
                answer = st.write_stream(llm.stream(prompt, CHAT_SYSTEM.format(lang=lang_name)))
                st.caption(f"{t(L, 'answered_by')}: {llm.used_model}")
                for msg in llm.failed:
                    st.caption(f"⚠ {msg}")
                show_sources(found)
                slim = [{"code": c["code"], "clause": c["clause"], "lang": c.get("lang"), "text": c["text"][:900]} for c in found]
                ss.chat.append({"role": "assistant", "content": answer, "sources": slim})
                ss.questions.append({"ts": time.time(), "q": q, "a": answer, "model": llm.used_model})
            except Exception as e:
                st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__})")


# ---- 4. the knowledge base --------------------------------------------------------------

if ss.view == "base":
    st.write(t(L, "base_intro"))
    counts = pd.Series([c["code"] for c in index.chunks]).value_counts()
    st.dataframe(pd.DataFrame([{"Код": s["code"], "Атауы / Название": s["title"], "Бет / Стр.": s["pages"],
                                t(L, "chunks"): int(counts.get(s["code"], 0)), "URL": s["url"]} for s in index.sources]),
                 hide_index=True, use_container_width=True,
                 column_config={"URL": st.column_config.LinkColumn("PDF")})
    sq = st.text_input(t(L, "base_search"), placeholder=t(L, "chat_hint"))
    if sq:
        try:
            for c in index.search(sq, llm.embed_one(sq), k=6):
                with st.container(border=True):
                    st.markdown(f"**{c['code']}, п. {c['clause']}** · {c['lang']} · score {c['score']}")
                    st.caption(c["text"][:1200])
        except Exception as e:
            st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__})")

persist()
