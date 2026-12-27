"""Independent views and short-lived caches for Service Performance."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import escape

import streamlit as st

from nyc311.data import api
from nyc311.analytics import cases
from nyc311.data import case_times
from nyc311.ui import pagination
from nyc311.analytics.analysis311 import CATALOG

ALL = "All categories"

FILTER_KEYS = ("case_area", "case_category", "case_start", "case_end", "flag_type", "threshold")


@st.cache_data(ttl=300, max_entries=80, show_spinner=False)
def overview(scope,names):
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = pool.submit(cases.status_counts,*scope,names)
        duration = pool.submit(api.close_stats,*scope,names,closed_only=True)
        return statuses.result(), duration.result()


agency_rows = st.cache_data(ttl=300,max_entries=80,show_spinner=False)(cases.agencies)
count_flags = st.cache_data(ttl=300,max_entries=128,show_spinner=False)(cases.flag_count)
flag_page = st.cache_data(ttl=300,max_entries=256,show_spinner=False)(cases.flagged)


def now():
    return datetime.now(api.NY).replace(tzinfo=None,microsecond=0)


def reset_flags():
    pagination.select("case_page")
    st.session_state.case_time = now()


def apply(reset=False):
    s = st.session_state
    if reset:
        s.case_area = "Citywide"
        s.case_category = ALL
        s.case_start,s.case_end = cases.default_range(datetime.now(api.NY))
        s.flag_type = cases.FLAGS[0]
        s.threshold = 30
    s.case_invalid = not s.case_start or not s.case_end or s.case_start > s.case_end
    if not s.case_invalid:
        s.case_scope = s.case_start,s.case_end,None if s.case_area=="Citywide" else s.case_area
        s.case_names = () if s.case_category==ALL else (s.case_category,)
        reset_flags()


def filters():
    s = st.session_state
    if "case_scope" not in s:
        apply(True)
    with st.container(key="casefilters"):
        region,category,start,end,commit,reset = st.columns([1.25,2,1.45,1.45,1.14,.7],vertical_alignment="bottom")
        region.selectbox("Borough",["Citywide",*api.BOROUGHS],key="case_area")
        category.selectbox("Request category",[ALL,*sorted(set(CATALOG).union(s.get("case_catalog",())))],key="case_category")
        bounds = dict(value=None,min_value=date(2020,1,1),max_value=date(2100,12,31))
        start.date_input("Start date",key="case_start",**bounds)
        end.date_input("End date",key="case_end",**bounds)
        commit.button("Apply filters",on_click=apply,type="primary",width="stretch")
        reset.button("Reset",on_click=apply,args=(True,),width="stretch")
    if s.case_invalid:
        st.warning("Choose both dates. Start date must be on or before end date. Previous filters still apply.")


def metrics(statuses,duration):
    closed,active,unknown = statuses
    n,hours = duration
    avg = f"{hours:,.2f} hours" if n else "N/A"
    st.html(f"""<div class="metrics case-metrics">
    <div>Closed requests<b>{closed:,}</b><small>Current status is Closed</small></div>
    <div>Not closed<b>{active:,}</b><small>Unknown or missing status excluded: {unknown:,}</small></div>
    <div>Avg. time to close<b>{avg}</b><small>{n:,} closed requests with valid timestamps</small></div></div>""")


def agency_table(rows, scope):
    start,end,area = scope
    st.html("<h2>Requests by agency</h2>")
    st.caption(f"{area or 'Citywide'} · {start} – {end} · All categories. The category filter only affects metrics and flagged requests.")
    body = []
    for name,total,categories in rows:
        names = "".join(f"<li>{escape(c)}</li>" for c in categories)
        layout = "two-cols" if len(categories)>3 else ""
        body.append(f"<tr><td><b>{escape(name)}</b></td><td>{total:,}</td><td><ol class='{layout}'>{names}</ol></td></tr>")
    st.html(f"""<div class="records agency-list" tabindex="0"><table><thead><tr>
    <th>Agency</th><th>Requests</th><th>Request categories</th></tr></thead>
    <tbody>{''.join(body)}</tbody></table></div>""")


def local_time(value):
    if not value:
        return "—"
    try:
        stamp = case_times.parse(value)
    except (ValueError, OverflowError):
        return escape(str(value))
    return f'<time>{stamp:%Y-%m-%d}<br><span>{stamp:%H:%M:%S}</span></time>'


def flag_table(rows,days,as_of):
    body = []
    for row in rows:
        age,labels = cases.classify(row,days,as_of)
        fields = [escape(row.get(k) or "—") for k in ("unique_key","complaint_type","borough","status")]
        ident,category,area,status = fields
        color = {"closed":"closed","in progress":"progress"}.get(status.casefold(),"")
        open_age = f"{age:,} d" if age is not None else "—"
        if not labels:
            continue
        tags = "".join(f'<span class="pill {"aged" if label.startswith("Open") else "issue"}">{label}</span>'
                       for label in labels)
        body.append(f"""<tr><td>{ident}</td><td>{category}</td><td>{area.title()}</td>
            <td>{local_time(row.get('created_date'))}</td><td>{local_time(row.get('closed_date'))}</td>
            <td><span class="pill {color}">{status}</span></td><td>{open_age}</td><td>{tags}</td></tr>""")
    st.html(f"""<div class="records flagged" tabindex="0"><table><thead><tr>
    <th>Request ID</th><th>Request category</th><th>Borough</th><th>Created (NY)</th><th>Closed (NY)</th>
    <th>Status</th><th>Open age</th><th>Flag</th></tr></thead><tbody>{''.join(body)}</tbody></table></div>""")


@st.fragment
def flags(scope,names):
    s = st.session_state
    st.html("<h2>Flagged requests</h2>")
    kind,age = st.columns([1.35,1])
    kind.selectbox("Flag type",cases.FLAGS,key="flag_type",on_change=reset_flags)
    age.selectbox("Open age threshold",cases.THRESHOLDS,key="threshold",
                  format_func=lambda d:f"{d} days",on_change=reset_flags)
    if now()-s.case_time >= timedelta(minutes=5):
        s.case_time = now()
    st.caption(f"Open age as of {s.case_time:%Y-%m-%d %H:%M:%S} New York time · Oldest first")
    clause = cases.flag_filter(*scope,s.flag_type,s.threshold,s.case_time,names)
    try:
        with st.spinner("Loading flagged requests…"):
            total = count_flags(clause)
            if not total:
                st.info("No requests match these flags.")
                return
            pages = (total+api.PAGE_SIZE-1)//api.PAGE_SIZE
            number = min(s.case_page,pages)
            rows = flag_page(clause,number)
            flag_table(rows,s.threshold,s.case_time)
    except api.APIError as exc:
        st.error(str(exc))
        st.button("Retry flags")
        return
    pagination.render("case_page",number,total,len(rows))


def page():
    st.html('<h2 class="chart-title">Service Performance</h2>')
    filters()
    scope = st.session_state.case_scope
    start,end,area = scope
    names = st.session_state.case_names
    st.caption(f"{area or 'Citywide'} · {names[0] if names else ALL} · Current status of requests created {start} – {end} · New York time, both dates included")
    try:
        with st.spinner("Loading status, time to close and agency totals…"):
            rows = agency_rows(*scope)
            st.session_state.case_catalog = set(st.session_state.get("case_catalog",())).union(
                name for _,_,categories in rows for name in categories)
            statuses,duration = overview(scope,names)
    except api.APIError as exc:
        st.error(str(exc))
        st.button("Retry case statistics")
        return
    metrics(statuses,duration)
    if not rows and not sum(statuses):
        st.info("No requests were created in this date range and borough.")
        return
    with st.container(key="cases"):
        left,right = st.columns([60,40])
        with left.container(key="flagcard"):
            flags(scope,names)
        with right.container(key="agencycard"):
            agency_table(rows,scope)
    st.caption("Closed requests with missing or earlier closed dates count as closed but are excluded from time to close. Open age displays full days. A request must exceed the threshold to be flagged.")
