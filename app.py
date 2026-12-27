from base64 import b64encode
from datetime import date, datetime
from html import escape
from pathlib import Path

import streamlit as st

from nyc311.data import api
from nyc311.analytics import analysis311 as analysis
from nyc311.ui import insights_ui
from nyc311.analytics import civic
from nyc311.ui import civic_ui
from nyc311.ui import handling_ui
from nyc311.analytics import multi
from nyc311.ui import multi_ui
from nyc311.analytics import changes
from nyc311.ui import explore_charts
from nyc311.ui import case_ui
from nyc311.ui import pagination
from nyc311.ai import nyc311_qwen as ai
import re

st.set_page_config(page_title="NYC 311 Service Analytics", page_icon="🏙️", layout="wide")
st.html((Path(__file__).parent / "assets" / "style.css"))


@st.cache_data(ttl=300, max_entries=128, show_spinner=False)
def summary(start, end, borough):
    return api.category_counts(start, end, borough), datetime.now(api.NY)


@st.cache_data(ttl=300, max_entries=512, show_spinner=False)
def records(start, end, borough, category, page, missing):
    return (api.details(start, end, borough, category, page, missing_category=missing),
            datetime.now(api.NY))


state = st.session_state


def change_page(number=1):
    pagination.select("page",number)


SIX_MONTHS = "Last 6 complete months"
LAST_30 = "Last 30 days"


def preset_dates():
    if state.preset == LAST_30:
        state.start, state.end = api.default_dates()
    elif state.preset == SIX_MONTHS:
        state.start, state.end = analysis.periods("last 6 months", datetime.now(api.NY).date())[0]


def custom_dates():
    state.preset = "Custom"


def apply_filters(reset=False):
    if reset:
        state.area = "Citywide"
        state.preset = LAST_30
        state.start, state.end = api.default_dates()
    state.invalid = not state.start or not state.end or state.start > state.end
    if not state.invalid:
        state.applied = (state.start, state.end, None if state.area == "Citywide" else state.area)
        state.category = "__all__"
        change_page()


def filters():
    if "applied" not in state:
        apply_filters(True)
    with st.container(key="topfilters"):
        area, preset, start, end, apply, reset = st.columns([1.55,2.25,1.65,1.65,1.3,0.85], vertical_alignment="bottom")
        area.selectbox("Borough", ["Citywide", *api.BOROUGHS], key="area")
        preset.selectbox("Date range", [LAST_30,SIX_MONTHS,"Custom"],key="preset",on_change=preset_dates)
        bounds = dict(min_value=date(2020, 1, 1), max_value=date(2100, 12, 31),on_change=custom_dates)
        start.date_input("Start date", key="start", value=None, **bounds)
        end.date_input("End date", key="end", value=None, **bounds)
        apply.button("Apply filters", type="primary", width="stretch", on_click=apply_filters)
        reset.button("Reset", width="stretch", on_click=apply_filters, args=(True,))
    if state.invalid:
        st.warning("Choose both dates. Start date must be on or before end date.")


def metrics(counts, total):
    name = next(iter(counts), None)
    share = f"{counts[name] / total:.1%}" if total else "—"
    st.html(f"""<div class="metrics">
    <div>Total requests<b>{total:,}</b></div>
    <div>Top request category<b>{escape(name or 'Unspecified') if total else '—'}</b></div>
    <div>Top category share<b>{share}</b></div></div>""")


def bars(counts, total, limit):
    peak = max(counts.values())
    rows = []
    for i, (name, count) in enumerate(list(counts.items())[:limit], 1):
        rows.append(f"""<li><span>{i}</span><strong>{escape(name or 'Unspecified')}</strong>
        <b>{count:,} <small>{count / total:.1%}</small></b>
        <div><i style="width:{count / peak:.5%}"></i></div></li>""")
    st.html('<ol class="ranking">' + ''.join(rows) + '</ol>')


def ranking(counts, total):
    st.html("<h2>Top request categories</h2>")
    bars(counts, total, 10 if state.get("expanded") else 5)
    if len(counts) > 5:
        st.button("Show top 5" if state.get("expanded") else "Show top 10",
                  icon=":material/expand_less:" if state.get("expanded") else ":material/expand_more:",
                  on_click=toggle_rank, width="stretch")


def toggle_rank():
    state.expanded = not state.get("expanded")


def render_table(rows):
    body = []
    for row in rows:
        key, created, name, area, agency, status = [escape(row.get(k) or "—") for k in api.FIELDS]
        color = {"closed": "closed", "in progress": "progress"}.get(status.strip().casefold(), "")
        day, _, time = created.partition("T")
        body.append(f"""<tr><td>{key}</td><td>{day}<br><span>{time.removesuffix('.000')}</span></td>
        <td>{name}</td><td>{area.title()}</td><td>{agency}</td>
        <td><span class="pill {color}">{status}</span></td></tr>""")
    st.html(f"""<div class="records" tabindex="0" role="region" aria-label="Service requests">
    <table><thead><tr><th>Request ID</th><th>Created (New York)</th><th>Request category</th>
    <th>Borough</th><th>Agency</th><th>Status</th></tr></thead>
    <tbody>{''.join(body)}</tbody></table></div>""")


def details(counts, total):
    st.html("<h2>Request details</h2>")
    # Use category names as keys so changes in rank cannot change the selection.
    options = ["__all__", *[name for name in counts if name is not None]]
    if None in counts:
        options.append("__missing__")
    choice = st.selectbox("Request category", options, key="category", on_change=change_page,
                          format_func=lambda v: "All categories" if v == "__all__" else
                          "Unspecified" if v == "__missing__" else v)
    missing = choice == "__missing__"
    category = None if missing or choice == "__all__" else choice
    n = total if choice == "__all__" else counts[category]
    pages = (n + api.PAGE_SIZE - 1) // api.PAGE_SIZE
    page = min(state.page, pages)
    with st.spinner("Loading request details…"):
        data, fetched = records(*state.applied, category, page, missing)
    remember(fetched)
    if data:
        render_table(data)
    else:
        st.info("No records on this page. Try another page or category.")
    pagination.render("page",page,n,len(data))


def remember(when):
    state.last = max(when, state.get("last", when))


def results():
    with st.spinner("Loading request totals and categories…"):
        counts, fetched = summary(*state.applied)
    remember(fetched)
    total = sum(counts.values())
    metrics(counts, total)
    if not total:
        st.info("No service requests found. Try another date range or borough.")
    else:
        with st.container(key="panels"):
            left, right = st.columns([38, 62])
            with left.container(key="ranks"):
                ranking(counts, total)
            with right.container(key="details"):
                try:
                    details(counts, total)
                except api.APIError as exc:
                    st.error(str(exc))
                    st.button("Retry details")


logo = b64encode((Path(__file__).parent / "assets" / "logo.svg").read_bytes()).decode()
st.html(f"""<div class="mast">
<img alt="" width="68" height="44" src="data:image/svg+xml;base64,{logo}">
<h1>NYC 311 Service Analytics</h1>
<a href="https://data.cityofnewyork.us/d/erm2-nwe9" target="_blank" rel="noopener">NYC Open Data</a></div>""")

def submit(question=None):
    if question:
        state.question = question
    state.pending = state.question.strip()
    state.pop("clarify", None)
    state.pop("chosen_category", None)
    state.pop("answer", None)
    state.pop("problem", None)


def answer_view(question, query):
    zh = bool(re.search("[一-鿿]", question))
    area = query.borough or "Citywide"
    inherited = ("（沿用 Overview）" if zh else " (from Overview)") if query.inherited else ""
    scope = f"{area}{inherited} · {query.start} – {query.end}"
    note = ("按纽约当地创建时间统计，包含起止当天" if zh else
            "Counted by creation time in New York, including both dates")
    st.html(f'<div class="scope"><strong>{scope}</strong><br>{note} · '
            '<a href="https://data.cityofnewyork.us/d/erm2-nwe9" target="_blank">NYC Open Data</a></div>')
    try:
        with st.spinner("Checking NYC Open Data…"):
            counts, fetched = summary(query.start, query.end, query.borough)
    except api.APIError:
        st.error("NYC Open Data could not be reached. 官方数据查询失败，请稍后重试。")
        st.button("Retry data", key="retry_ai")
        return
    total = sum(counts.values())
    if total == 0:
        st.info("此范围内没有服务请求，请调整日期或地区。" if zh else
                "No requests found. Try a different date range or borough.")
    else:
        if query.kind == "total":
            message = f"{area} 的 311 服务请求总数" if zh else f"311 requests created in {area}"
            number = f"{total:,}"
        else:
            name = next(iter(counts)) or "Unspecified"
            k = min(query.limit, len(counts))
            message = (f"共 {total:,} 条请求，以下是排名前 {k} 的类别。" if zh else
                       f"Top {k} categories across {total:,} requests")
            number = f"{name} 排名第一" if zh else f"{name} ranked first"
        st.html(f'<div class="response">{escape(message)}<strong>{escape(number)}</strong></div>')
        if query.kind == "ranking":
            bars(counts, total, query.limit)
    st.html(f'<div class="query-note">{escape(question)} · {fetched:%Y-%m-%d %H:%M:%S %Z}</div>')


def clarify():
    state.pending = state.clarify
    state.chosen_category = state.category_choice
    state.pop("problem",None)
    state.pop("clarify",None)


def clear_answer():
    state.pop("clarify",None)
    state.pop("answer", None)
    state.pop("problem", None)


@st.fragment
def ask_page():
    with st.container(key="askbox"):
        st.html('<h2>Ask about NYC 311 requests</h2>')
        st.caption(f"Ask in English or Chinese. If you omit the borough, we’ll use {state.applied[2] or 'Citywide'} from Overview.")
        with st.form("askform", border=False):
            field, action = st.columns([6, 1], vertical_alignment="bottom")
            field.text_input("Your question", key="question", max_chars=400,
                             placeholder="Ask about open requests, review priorities, briefs or trends…", label_visibility="collapsed")
            with action:
                st.form_submit_button("Ask", type="primary", on_click=submit, width="stretch")
        with st.container(key="v3example"):
            for col,title,example in zip(st.columns(2),handling_ui.h.CARDS,handling_ui.h.ENGLISH):
                col.button(f"**{title}**  \n{example}", on_click=submit, args=(example,), width="stretch")
            for col,title,example in zip(st.columns(3),civic.TITLES.values(),civic.ENGLISH):
                col.button(f"**{title}**  \n{example}", on_click=submit, args=(example,), width="stretch")
        with st.expander("Chinese examples · 中文示例"):
            for example in (*handling_ui.h.CARDS.values(),*civic.EXAMPLES):
                st.button(example, on_click=submit, args=(example,), width="stretch")
        state.setdefault("use_model", True)
        use_model = st.toggle("Use local AI · Ollama / Qwen", key="use_model", on_change=clear_answer,
                              help="Run Start.bat to set up Qwen. Turn this off for simple pattern matching.")
        if use_model:
            st.caption("Local v3.1 · Qwen2.5 3B · Runs locally via Ollama. No API key required.")
        else:
            st.caption("Free mode · Built-in English and Chinese question patterns. No API key required.")
    if "pending" in state:
        text = state.pop("pending")
        state.pop("change_snapshot",None)
        for key in (*multi_ui.KEYS,"handling_clock","handling_cells","civic_now","civic_data","review_choice","review_detail","handout","civic_fallback"):
            state.pop(key,None)
        try:
            if not text:
                raise ai.QueryError("Enter a question or choose an example. 请输入问题或选择示例。")
            with st.spinner("Reading your question…"):
                today = datetime.now(api.NY).date()
                selected = state.pop("chosen_category",None)
                query = None if selected or civic.intent(text.lower())=="brief" else handling_ui.resolve(text,today,use_model)
                if query is None and not selected:
                    query = civic_ui.resolve(text,today,state.applied[2],use_model)
                if query is None and not selected:
                    query = multi.parse(text,today,state.applied[2])
                if query is None:
                    query = changes.parse(text,today,state.applied[2],selected)
                if query is None and (selected or analysis.advanced(text)):
                    query = analysis.plan(text,today,state.applied[2],use_model,selected)
                elif query is None:
                    raw = ai.extract(text) if use_model else ai.parse_local(text)
                    query = ai.validate(raw,today,state.applied[2])
            state.answer = text, query
        except ai.QueryError as exc:
            state.problem = str(exc)
            if str(exc)==analysis.CLARIFY:
                state.clarify = text
    if "problem" in state:
        st.warning(state.problem)
    if "clarify" in state:
        st.selectbox("Request category", [analysis.GROUP, *analysis.CATALOG, analysis.ALL], key="category_choice")
        st.button("Apply category", on_click=clarify)
    if "answer" in state:
        with st.container(key="answerbox"):
            if isinstance(state.answer[1],handling_ui.h.Plan):
                handling_ui.display(state.answer[1])
            elif isinstance(state.answer[1],civic.Task):
                civic_ui.display(state.answer[1],use_model,summary)
            elif isinstance(state.answer[1],multi.Request):
                multi_ui.display(*state.answer,use_model)
            elif isinstance(state.answer[1],analysis.Plan):
                insights_ui.display(*state.answer,use_model)
            else:
                answer_view(*state.answer)


explore, comparisons, handling, ask = st.tabs(
    ["Overview", "Trends & Comparisons", "Service Performance", "Ask AI"], key="views", on_change="rerun"
)

# Streamlit drops widget keys when a tab is not rendered. Keep inactive filters
# in this session without fetching the other pages' data.
for tab, keys in (
    (explore, ("area", "start", "end", "preset", "category")),
    (comparisons, explore_charts.FILTER_KEYS),
    (handling, case_ui.FILTER_KEYS),
    (ask, ("question", "use_model", "category_choice", "review_choice", *multi_ui.KEYS)),
):
    if not tab.open:
        for key in keys:
            if key in state:
                state[key] = state[key]


if explore.open:
    with explore:
        filters()
        try:
            results()
        except api.APIError as error:
            st.error(f"{error} Please try again in a moment.")
            st.button("Retry")
    
        start, end, borough = state.applied
        last = state.last.strftime("%Y-%m-%d %H:%M:%S %Z") if "last" in state else "—"
        st.html(f"""<div class="foot"><span>{borough or 'Citywide'} · {start} – {end} · New York time, both dates inclusive</span>
        <span>Last successful fetch: {last}</span></div>""")
elif comparisons.open:
    with comparisons:
        explore_charts.page()
elif handling.open:
    with handling:
        case_ui.page()
elif ask.open:
    with ask:
        ask_page()
