"""QurylysNorm AI — checks a floor plan against the building codes of Kazakhstan (ҚН/СП).

Three linked functions in one scenario:
  1. the plan is read by a Vision LLM (rooms, corridors, sizes);
  2. the clauses are found in the official norms (RAG: Gemini embeddings + FAISS + BM25) and compared;
  3. the result is a report «Problem — Norm — Recommendation» (DOCX) and a chat that knows the plan.
"""
from __future__ import annotations

import html
from pathlib import Path

import pandas as pd
import streamlit as st

from qn import auth
from qn.ai import AI
from qn.grok import GrokLLM
from qn.i18n import BUILDINGS, KLASS, STATUS, t
from qn.llm import LLM
from qn.plan import Element, PlanReading, annotate, check_plan, norm_context, read_plan, to_png, verify
from qn.rag import NormIndex, context_block
from qn.report import build_docx

ROOT = Path(__file__).parent
INDEX_DIR = ROOT / "data" / "index"
SAMPLE = ROOT / "assets" / "sample_plan.png"

st.set_page_config(page_title="QurylysNorm AI", page_icon=str(ROOT / "assets" / "icon.png"), layout="wide")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;500;600&family=Manrope:wght@300;400;500;600;700&display=swap');

:root{
  --qn-bg:#0B0A09; --qn-surface:#141210; --qn-raise:#1B1815;
  --qn-line:rgba(242,238,232,.12); --qn-ink:#F2EEE8; --qn-body:#DCD5CA;
  --qn-muted:#A39C92; --qn-brass:#D9A45B; --qn-brass-hi:#E4B26C; --qn-on-brass:#191207;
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
.block-container{padding-top:2.4rem;padding-bottom:3rem;max-width:1180px}

h1, h2, .qn-hero h1{font-family:"Cormorant Garamond",Georgia,serif!important;font-weight:500!important;letter-spacing:-.01em;color:var(--qn-ink)}
h1{font-size:clamp(34px,4.4vw,46px);line-height:1.08;margin-bottom:.35em}
h2{font-size:27px}
h3{font-family:"Manrope","Source Sans",sans-serif!important;font-size:19px;font-weight:600;color:var(--qn-ink)}
p, .stMarkdown p{font-size:15.5px;line-height:1.65;color:var(--qn-body)}
a{color:var(--qn-brass)}
code{background:rgba(217,164,91,.10);color:#E9C98F;border-radius:6px}
[data-testid="stCaptionContainer"], .qn-meta{color:var(--qn-muted)!important;font-size:13px}

/* --- hero --- */
.qn-hero{position:relative;padding:54px 0 30px;animation:qnRise .7s cubic-bezier(.2,.7,.2,1) both}
.qn-hero-plan{position:absolute;right:-5%;top:-36px;width:64%;height:132%;pointer-events:none;
  background:url("app/static/plan.png") right center/contain no-repeat;opacity:.15;
  filter:invert(1) grayscale(1) contrast(1.15);mix-blend-mode:screen;
  -webkit-mask-image:linear-gradient(90deg,transparent 0%,#000 58%);
  mask-image:linear-gradient(90deg,transparent 0%,#000 58%)}
.qn-kicker{position:relative;font-size:11px;font-weight:600;letter-spacing:.24em;text-transform:uppercase;color:var(--qn-brass);margin-bottom:20px}
.qn-hero h1{position:relative;margin:0 0 18px;max-width:760px;font-size:clamp(42px,6.4vw,78px);line-height:1.0;text-wrap:balance}
.qn-rule{position:relative;width:64px;height:1px;background:var(--qn-brass);margin:0 0 22px;opacity:.9}
.qn-hero p{position:relative;max-width:600px;margin:0;font-size:16px;line-height:1.6;color:var(--qn-muted)}
@keyframes qnRise{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion: reduce){.qn-hero{animation:none}}

/* --- login card --- */
[data-testid="stForm"]{max-width:430px;background:rgba(20,18,16,.72);border:1px solid var(--qn-line);
  border-radius:16px;padding:22px 22px 8px;backdrop-filter:blur(10px);
  box-shadow:0 40px 90px -50px #000;animation:qnRise .8s .1s cubic-bezier(.2,.7,.2,1) both}

/* --- controls --- */
[data-testid="stBaseButton-primary"],[data-testid="stBaseButton-primaryFormSubmit"]{
  background:var(--qn-brass)!important;border:1px solid var(--qn-brass)!important;color:var(--qn-on-brass)!important;
  font-weight:700!important;border-radius:10px!important;box-shadow:0 10px 24px -14px rgba(217,164,91,.8);
  transition:background .18s ease,transform .18s ease,box-shadow .18s ease}
[data-testid="stBaseButton-primary"]:hover,[data-testid="stBaseButton-primaryFormSubmit"]:hover{
  background:var(--qn-brass-hi)!important;border-color:var(--qn-brass-hi)!important;transform:translateY(-1px);
  box-shadow:0 14px 30px -14px rgba(217,164,91,.9)}
[data-testid="stBaseButton-secondary"]{background:rgba(242,238,232,.04)!important;color:var(--qn-ink)!important;
  border:1px solid var(--qn-line)!important;border-radius:10px!important;transition:border-color .18s ease,background .18s ease}
[data-testid="stBaseButton-secondary"]:hover{border-color:rgba(217,164,91,.55)!important;background:rgba(217,164,91,.08)!important}
[data-testid="stBaseButton-secondary"]:disabled{opacity:.35}

[data-baseweb="input"],[data-baseweb="select"]>div,[data-baseweb="textarea"]{
  background:#110F0D!important;border-color:rgba(242,238,232,.14)!important;border-radius:10px!important}
[data-baseweb="input"]:focus-within,[data-baseweb="select"]>div:focus-within{border-color:var(--qn-brass)!important;box-shadow:0 0 0 1px rgba(217,164,91,.55)!important}
[role="tablist"]{gap:30px!important;border-bottom:1px solid var(--qn-line)}
[data-testid="stTab"]{background:transparent!important;padding:10px 2px}
[data-testid="stTab"] p{font-size:14px!important;font-weight:600!important;color:var(--qn-muted)!important}
[data-testid="stTab"][aria-selected="true"] p{color:var(--qn-ink)!important}
[class*="SelectionIndicator"]{background:var(--qn-brass)!important;height:2px!important}
[data-testid="stSidebar"]{background:#0D0B0A;border-right:1px solid var(--qn-line)}
[data-testid="stSidebar"] .block-container{padding-top:2rem}
[data-testid="stVerticalBlock"]:has(.qn-badge)[data-test-wrap="false"]{
  border-color:var(--qn-line)!important;border-radius:14px!important;padding:18px 20px!important;
  background:linear-gradient(180deg,rgba(27,24,21,.86),rgba(20,18,16,.86));transition:border-color .2s ease}
[data-testid="stVerticalBlock"]:has(.qn-badge)[data-test-wrap="false"]:hover{border-color:rgba(217,164,91,.32)!important}
[data-testid="stChatMessage"]{background:rgba(242,238,232,.03);border:1px solid var(--qn-line);border-radius:14px}
[data-testid="stExpander"] details{background:rgba(242,238,232,.02);border:1px solid var(--qn-line);border-radius:12px}
[data-testid="stMetricValue"]{font-family:"Cormorant Garamond",Georgia,serif;color:var(--qn-ink)}

/* --- status --- */
.qn-badge{display:inline-block;padding:3px 11px;border-radius:999px;font-size:12px;font-weight:700;
  letter-spacing:.04em;text-transform:uppercase;border:1px solid transparent}
.qn-fail{background:rgba(255,122,110,.12);color:#FF7A6E;border-color:rgba(255,122,110,.38)}
.qn-warn{background:rgba(242,184,75,.12);color:#F2B84B;border-color:rgba(242,184,75,.38)}
.qn-ok{background:rgba(127,203,160,.12);color:#7FCBA0;border-color:rgba(127,203,160,.38)}
.qn-no_norm{background:rgba(179,171,160,.12);color:#B3ABA0;border-color:rgba(179,171,160,.34)}
.qn-quote{border-left:2px solid var(--qn-brass);padding:6px 12px;margin:8px 0;color:#DAD3C7;font-size:14px;
  background:rgba(217,164,91,.06);border-radius:0 8px 8px 0}
.qn-src{font-size:13px;color:var(--qn-muted);margin:2px 0}

@media (max-width:900px){.qn-hero-plan{display:none}.qn-hero{padding-top:34px}}
</style>
""", unsafe_allow_html=True)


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
def get_grok(key: str, model: str | None) -> GrokLLM:
    return GrokLLM(key, model)


@st.cache_resource(show_spinner=False)
def get_index() -> NormIndex | None:
    if not (INDEX_DIR / "vectors.npy").exists():
        return None
    return NormIndex(INDEX_DIR)


ss = st.session_state
ss.setdefault("lang", "kk")
ss.setdefault("user", None)
ss.setdefault("chat", [])

with st.sidebar:
    ss.lang = st.radio(t(ss.lang, "lang"), ["kk", "ru"], index=["kk", "ru"].index(ss.lang),
                       format_func=lambda x: {"kk": "Қазақша", "ru": "Русский"}[x], horizontal=True)
L = ss.lang

# ---- login ---------------------------------------------------------------------------

# logins are lower-case; UPPER_CASE names under [users] are settings pasted below the section by mistake
users = {k: v for k, v in dict(secret("users", {}) or {}).items() if not k.isupper()}
if users and not ss.user:
    st.markdown(f"""
    <div class="qn-hero">
      <div class="qn-hero-plan"></div>
      <div class="qn-kicker">{t(L, 'hero_kicker')}</div>
      <h1>{t(L, 'hero_title')}</h1>
      <div class="qn-rule"></div>
      <p>{t(L, 'hero_sub')}</p>
    </div>
    """, unsafe_allow_html=True)
    with st.form("login", border=True):
        st.subheader(t(L, "login_title"))
        u = st.text_input(t(L, "login"), autocomplete="username")
        p = st.text_input(t(L, "password"), type="password", autocomplete="current-password")
        if st.form_submit_button(t(L, "login_btn"), type="primary", use_container_width=True):
            stored = users.get(u.strip().lower())
            if stored and auth.check(p, stored):
                ss.user = u.strip().lower()
                st.rerun()
            st.error(t(L, "login_bad"))
    st.stop()

gemini_key = secret("GEMINI_API_KEY", "")
xai_key = secret("XAI_API_KEY", "")
index = get_index()
with st.sidebar:
    st.markdown("### QurylysNorm AI")
    st.caption(t(L, "app_sub"))
    if ss.user:
        st.caption(f"👤 {ss.user}")
        if st.button(t(L, "logout")):
            ss.user = None
            st.rerun()

if not (gemini_key or xai_key):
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
if xai_key:
    try:
        providers["Grok"] = get_grok(xai_key, secret("GROK_MODEL"))
    except Exception as e:
        errors.append(f"Grok: {e.__class__.__name__}")
if not providers:
    st.error(f"{t(L, 'ai_error')} ({'; '.join(errors)})")
    st.stop()

names = list(providers)
ss.setdefault("provider", secret("DEFAULT_AI") if secret("DEFAULT_AI") in names else names[0])
with st.sidebar:
    if len(names) > 1:
        ss.provider = st.radio(t(L, "ai"), names, index=names.index(ss.provider) if ss.provider in names else 0,
                               horizontal=True, help=t(L, "ai_spare"))
    else:
        ss.provider = names[0]
    llm = AI(providers, [ss.provider] + [n for n in names if n != ss.provider], embedder=providers.get("Gemini"))
    chosen = providers[ss.provider]
    st.caption(f"{t(L, 'model')}: {ss.provider} · {chosen.chat_model} · {llm.embed_model}")
    if "Gemini" not in providers:
        st.caption(t(L, "bm25_only"))
    for err in errors:
        st.caption(f"⚠ {err}")
    st.caption(f"{len(index.chunks)} {t(L, 'chunks')} · {len(index.sources)} ҚН/СП")

st.title("QurylysNorm AI")
st.caption(t(L, "app_sub"))
tab_check, tab_chat, tab_base = st.tabs([t(L, "tab_check"), t(L, "tab_chat"), t(L, "tab_base")])


# ---- 1. plan check --------------------------------------------------------------------

def badge(status: str) -> str:
    return f'<span class="qn-badge qn-{status}">{html.escape(STATUS[L].get(status, status))}</span>'


def run_check(reading: PlanReading, building: str, klass: str) -> None:
    with st.status(t(L, "step_search"), expanded=False) as s:
        ctx = norm_context(llm, index, reading, L, building)
        s.update(label=t(L, "step_check"))
        result = check_plan(llm, reading, ctx, L, building, klass)
        findings = verify(result, ctx)
        order = {"fail": 0, "warn": 1, "ok": 2, "no_norm": 3}
        findings.sort(key=lambda f: order.get(f["status"], 4))
        marked = annotate(ss.png, reading, findings)
        meta = {"file": ss.file_name, "building_label": BUILDINGS[building][L], "klass": klass,
                "summary": result.summary, "sources": index.sources}
        ss.update(reading=reading, ctx=ctx, findings=findings, summary=result.summary, marked=marked,
                  docx=build_docx(L, meta, reading, findings, marked), checked_lang=L, check_model=llm.used_model)
        s.update(label=t(L, "done"), state="complete")


with tab_check:
    left, right = st.columns([5, 7], gap="large")
    with left:
        up = st.file_uploader(t(L, "upload"), type=["png", "jpg", "jpeg", "pdf"])
        building = st.selectbox(t(L, "building"), list(BUILDINGS), format_func=lambda b: BUILDINGS[b][L])
        klass = st.selectbox(t(L, "klass"), KLASS[L], index=2)
        c1, c2 = st.columns(2)
        go = c1.button(t(L, "run"), type="primary", use_container_width=True, disabled=up is None)
        demo = c2.button(t(L, "sample"), use_container_width=True, disabled=not SAMPLE.exists())

    if go or demo:
        if demo:
            ss.png, ss.file_name = SAMPLE.read_bytes(), "sample_plan.png"
        else:
            ss.png, ss.file_name = to_png(up.getvalue(), up.type), up.name
        try:
            with st.status(t(L, "step_read"), expanded=False) as s:
                reading = read_plan(llm, ss.png, L, building)
                s.update(label=t(L, "done"), state="complete")
            run_check(reading, building, klass)
            ss.building, ss.klass = building, klass
        except Exception as e:
            st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__}: {str(e)[:200]})")

    if "findings" in ss and ss.get("png"):
        with right:
            st.image(ss.marked, use_container_width=True)
            counts = {k: sum(1 for f in ss.findings if f["status"] == k) for k in STATUS[L]}
            cols = st.columns(4)
            for c, (k, v) in zip(cols, counts.items()):
                c.metric(STATUS[L][k], v)
        with left:
            st.download_button(t(L, "download"), ss.docx, file_name="QurylysNorm_report.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               use_container_width=True)

        st.subheader(t(L, "results"))
        if ss.get("check_model"):
            st.caption(f"{t(L, 'answered_by')}: {ss.check_model}")
        if ss.get("summary"):
            st.write(ss.summary)
        for i, f in enumerate(ss.findings, 1):
            with st.container(border=True):
                head = f"**{i}. {html.escape(f['element'])}** — {html.escape(f['topic'])}"
                st.markdown(f"{badge(f['status'])} &nbsp; {head}", unsafe_allow_html=True)
                a, b, c = st.columns([4, 5, 5])
                a.markdown(f"**{t(L, 'col_measured')}:** {f['measured']}")
                b.markdown(f"**{t(L, 'col_required')}:** {f['required']}  \n"
                           f"<span class='qn-meta'>{html.escape(f['doc'])}, п. {html.escape(f['clause'])}</span>",
                           unsafe_allow_html=True)
                c.markdown(f"**{t(L, 'col_fix')}:** {f['recommendation']}")
                if f["quote"]:
                    mark = "✓ " + t(L, "verified") if f["quote_found"] else ("" if f["verified"] else "⚠ " + t(L, "unverified"))
                    st.markdown(f"<div class='qn-quote'>«{html.escape(f['quote'])}»<br><span class='qn-meta'>{mark}</span></div>",
                                unsafe_allow_html=True)

        st.subheader(t(L, "recognised"))
        st.caption(t(L, "edit_hint"))
        r: PlanReading = ss.reading
        df = pd.DataFrame([{"id": e.id, "name": e.name, "kind": e.kind, "area_m2": e.area_m2, "width_m": e.width_m,
                            "length_m": e.length_m, "has_window": e.has_window, "source": e.source} for e in r.elements])
        edited = st.data_editor(df, hide_index=True, use_container_width=True, disabled=["id"], key="editor")
        if r.uncertainties:
            st.caption(f"{t(L, 'uncertain')}: " + "; ".join(r.uncertainties))
        if st.button(t(L, "recheck")):
            old = {e.id: e for e in r.elements}
            els = []
            for row in edited.to_dict("records"):
                clean = {k: (None if pd.isna(v) else v) for k, v in row.items()}
                o = old.get(clean["id"])
                changed = o is None or any(getattr(o, f) != clean[f] for f in ("area_m2", "width_m", "length_m"))
                els.append(Element(**{**clean, "box_2d": o.box_2d if o else [0, 0, 0, 0],
                                      "source": "written" if changed else clean["source"]}))
            try:
                run_check(r.model_copy(update={"elements": els}), ss.building, ss.klass)
                st.rerun()
            except Exception as e:
                st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__})")


# ---- 2. chat on the norms -------------------------------------------------------------

CHAT_SYSTEM = """You are QurylysNorm AI, an assistant on the building codes of the Republic of Kazakhstan.
Answer {lang}. Use ONLY the numbered fragments of official norms below; cite them as [n] and name the code and clause
(e.g. «СП РК 3.02-101-2012, п. 4.4.4.10»). If the fragments do not answer the question, say so plainly and suggest
which document to check; never use Russian SNiP / SP RF or memory for numbers. When a requirement depends on the
building class or design assignment, say so. If a checked plan is given, relate the answer to that plan.
Be concise: a direct answer first, then details."""

with tab_chat:
    has_plan = "findings" in ss
    use_plan = st.toggle(t(L, "chat_plan_on"), value=has_plan, disabled=not has_plan)
    if st.button(t(L, "clear")):
        ss.chat = []
    for m in ss.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("sources"):
                with st.expander(t(L, "sources")):
                    for i, c in enumerate(m["sources"], 1):
                        st.markdown(f"<p class='qn-src'><b>[{i}] {html.escape(c['code'])}, п. {html.escape(c['clause'])}</b></p>",
                                    unsafe_allow_html=True)
                        st.caption(c["text"][:900])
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
                if use_plan and has_plan:
                    plan = "\n\nCHECKED PLAN:\n" + ss.reading.model_dump_json(exclude={"elements": {"__all__": {"box_2d"}}}) + \
                           "\nFINDINGS:\n" + "\n".join(f"- {f['element']}: {f['topic']} — {f['status']} ({f['doc']} п.{f['clause']})"
                                                     for f in ss.findings)
                history = "\n".join(f"{m['role']}: {m['content']}" for m in ss.chat[-7:-1])
                prompt = f"FRAGMENTS:\n{context_block(found)}{plan}\n\nCONVERSATION SO FAR:\n{history}\n\nQUESTION: {q}"
                lang_name = "қазақ тілінде" if L == "kk" else "на русском языке"
                answer = st.write_stream(llm.stream(prompt, CHAT_SYSTEM.format(lang=lang_name)))
                st.caption(f"{t(L, 'answered_by')}: {llm.used_model}")
                with st.expander(t(L, "sources")):
                    for i, c in enumerate(found, 1):
                        st.markdown(f"<p class='qn-src'><b>[{i}] {html.escape(c['code'])}, п. {html.escape(c['clause'])}</b></p>",
                                    unsafe_allow_html=True)
                        st.caption(c["text"][:900])
                ss.chat.append({"role": "assistant", "content": answer, "sources": found})
            except Exception as e:
                st.error(f"{t(L, 'ai_error')} ({e.__class__.__name__})")


# ---- 3. the knowledge base --------------------------------------------------------------

with tab_base:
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
