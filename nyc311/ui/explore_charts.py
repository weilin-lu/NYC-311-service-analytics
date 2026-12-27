"""Explore charts. Inputs here never write to the applied filter or detail state."""
from datetime import date, datetime, timedelta
from calendar import monthrange
from html import escape

import altair as alt
import streamlit as st

from nyc311.analytics import analysis311 as analysis
from nyc311.data import api
from nyc311.ui.insights_ui import stats

COLORS = ["#1E4663","#C25C4D","#21847D","#8963A9","#B77C19"]
ALL = "All categories"


def trend_plan(start, end, areas, category, grain):
    kind = "compare_areas" if len(areas)>1 else "trend"
    return analysis.Plan(kind,tuple(areas),((start,end),),() if category==ALL else (category,),grain=grain)


def line_chart(series, periods, grain):
    rows = []
    for area, counts in series.items():
        for key, start, end in periods:
            rows.append({"Time":start.isoformat(),"Period":str(start) if start==end else f"{start} – {end}",
                         "Borough":area,"Requests":counts[key]})
    source = alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("Time:O",title=None,sort="ascending",axis=alt.Axis(
            labelExpr="slice(datum.label,0,7)" if grain=="Monthly" else "slice(datum.label,5)",
            labelAngle=0,labelOverlap=True,labelPadding=10,grid=False)),
        y=alt.Y("Requests:Q",title="Requests",scale=alt.Scale(zero=True),
                axis=alt.Axis(format=",d",tickCount=5,tickMinStep=1)),
        color=alt.Color("Borough:N",scale=alt.Scale(domain=list(series),range=COLORS[:len(series)]),
                        legend=None),
        tooltip=[alt.Tooltip("Period:N"),alt.Tooltip("Borough:N"),alt.Tooltip("Requests:Q",format=",d")])
    line = source.mark_line(strokeWidth=3,point=alt.OverlayMarkDef(size=62,filled=True))
    # Larger transparent targets make it easier to inspect each point.
    plot = (line + source.mark_point(size=400,opacity=0)).properties(height=212)
    return (plot.configure_view(stroke=None).configure_axis(domain=False,ticks=False,
            gridColor="#E2EBF0",labelColor="#536F83",titleColor="#1E4663",titlePadding=14))


FILTER_KEYS = ("chart_range", "chart_start", "chart_end", "chart_area", "compare",
               "compare_areas", "grain", "trend_category", "heat_mode")
SIX_MONTHS = "Last 6 complete months"


CUSTOM = "Custom dates"
WEEK = "Full week"


def today_ny():
    return datetime.now(api.NY).date()


def latest_week(today):
    monday = today - timedelta(days=today.weekday()+7)
    return monday, monday + timedelta(days=6)


def reset_interval():
    s = st.session_state
    today = today_ny()
    if s.grain == "Weekly":
        s.chart_range = WEEK
        s.trend_dates = latest_week(today)
    else:
        s.chart_range = SIX_MONTHS
        s.trend_dates = analysis.periods("last 6 months", today)[0]
    s.chart_invalid = False


def select_range():
    s = st.session_state
    if s.chart_range == CUSTOM:
        s.chart_start, s.chart_end = s.trend_dates
    else:
        reset_interval()


def apply_dates():
    s = st.session_state
    s.chart_invalid = not s.chart_start or not s.chart_end or s.chart_start > s.chart_end
    if not s.chart_invalid:
        s.trend_dates = s.chart_start, s.chart_end


def move_week(step):
    s = st.session_state
    start = min(s.trend_dates[0] + timedelta(weeks=step), latest_week(today_ny())[0])
    s.trend_dates = start, start + timedelta(days=6)


def page():
    s = st.session_state
    st.html('<h2 class="chart-title">Trends &amp; Comparisons</h2>')
    if "trend_dates" not in s:
        s.grain = "Monthly"
        reset_interval()
    with st.container(key="trends"):
        st.html("<h2>Request trends</h2>")
        interval, preset = st.columns([1,2])
        interval.radio("Interval", ["Weekly","Monthly"], horizontal=True, key="grain",
                       on_change=reset_interval)
        weekly = s.grain == "Weekly"
        preset.selectbox("Date range", [WEEK if weekly else SIX_MONTHS, CUSTOM],
                         key="chart_range", on_change=select_range)
        if s.chart_range == CUSTOM:
            first,last,apply = st.columns([1,1,.55],vertical_alignment="bottom")
            bounds = dict(value=None, min_value=date(2020,1,1), max_value=date(2100,12,31))
            first.date_input("Start date", key="chart_start", **bounds)
            last.date_input("End date", key="chart_end", **bounds)
            apply.button("Apply", key="apply_dates", type="primary", width="stretch", on_click=apply_dates)
            if s.chart_invalid:
                st.warning("Choose both dates in order. The previous date range is still shown.")
        elif weekly:
            start, end = s.trend_dates
            with st.container(key="weeknav"):
                prev, label, nxt = st.columns([1,2.4,1],vertical_alignment="center")
                prev.button("Previous",key="prev_week",on_click=move_week,args=(-1,),width="stretch")
                label.html(f'<div class="weekdates">{start} – {end}</div>')
                nxt.button("Next",key="next_week",on_click=move_week,args=(1,),width="stretch",
                           disabled=end>=latest_week(today_ny())[1])
        trends(*s.trend_dates)
    heatmap(*s.trend_dates)


@st.fragment
def trends(start, end):
    grain = st.session_state.grain
    category_box, area_box, compare_box = st.columns(
        [1.75, 1.1, 1], vertical_alignment="bottom")
    category = category_box.selectbox("Request category", [ALL,*sorted(analysis.CATALOG)],
                                      key="trend_category")
    compare = compare_box.checkbox("Compare boroughs", key="compare")
    borough = area_box.selectbox("Borough", ["Citywide", *api.BOROUGHS],
                                 key="chart_area", disabled=compare)
    areas = [None if borough=="Citywide" else borough]
    if compare:
        st.session_state.setdefault("compare_areas", ["Brooklyn","Queens"])
        areas = st.multiselect("Boroughs to compare", api.BOROUGHS, key="compare_areas")
    elif "compare_areas" in st.session_state:
        st.session_state.compare_areas = st.session_state.compare_areas
    if not areas:
        st.info("Select one or more boroughs to display the trend.")
        return
    bucket = "Daily" if grain=="Weekly" else "Monthly"
    periods = list(analysis.intervals(start,end,bucket))
    note = "Daily counts · Monday to Sunday" if grain=="Weekly" else "Calendar months"
    partial = []
    for _, first, last in analysis.intervals(start,end,grain):
        full_days = 7 if grain=="Weekly" else monthrange(first.year,first.month)[1]
        if (last-first).days+1 < full_days:
            partial.append(f"{first} – {last}")
    if partial:
        note += " · Partial periods: " + ", ".join(partial)
    st.caption(f"{category} · {start} – {end} · {note}")
    try:
        with st.spinner("Loading request trends…"):
            series, fetched = stats(trend_plan(start,end,areas,category,bucket))
    except api.APIError:
        st.error("Request trends could not be loaded. Check the connection and retry.")
        st.button("Retry trends",key="trends_retry")
        return
    legend = "".join(f'<span><i style="background:{color}"></i>{escape(area)} <b>{sum(values.values()):,}</b></span>'
                     for color,(area,values) in zip(COLORS,series.items()))
    st.html(f'<div class="series-key">{legend}</div>')
    if not any(sum(row.values()) for row in series.values()):
        st.info("No matching requests. All displayed periods have zero requests.")
    st.altair_chart(line_chart(series,periods,grain),width="stretch",theme=None)
    with st.expander("Period dates and exact counts"):
        st.table([{"Dates":str(first) if first==last else f"{first} – {last}",**{k:f"{v[key]:,}" for k,v in series.items()}}
                  for key,first,last in periods])
    return fetched


@st.cache_data(ttl=300,max_entries=64,show_spinner=False)
def heat_data(start,end):
    return analysis.heat_matrix(api.borough_categories(start,end)), datetime.now(api.NY)


def heat_html(matrix, mode):
    share = mode == "Share of borough requests"
    maximum = max((cell[int(share)] or 0 for row in matrix.values() for cell in row.values()),default=0)
    rows = []
    for name,row in matrix.items():
        cells = []
        for area,(n,ratio) in row.items():
            pct = f"{ratio:.2%}" if ratio is not None else "N/A"
            value = ratio if share else n
            fraction = value/maximum if value and maximum else 0
            bg = "rgb(" + ",".join(str(round(lo+(hi-lo)*fraction))
                                  for lo,hi in zip((237,244,248),(30,70,99))) + ")"
            if value is None:
                bg = "#f2f2ef"
            color = "white" if fraction>=.62 else "#102f49"
            caption = f"{area} · {escape(name)}"
            label = pct if share else f"{n:,}"
            cells.append(f'<td tabindex="0" style="background:{bg};color:{color}">{label}'
                         f'<span role="tooltip">{caption}<br>{n:,} requests · {pct}</span></td>')
        rows.append(f'<tr><th scope="row">{escape(name)}</th>{"".join(cells)}</tr>')
    headers = "".join(f'<th scope="col">{area}</th>' for area in api.BOROUGHS)
    top = f"{maximum:.2%}" if share else f"{maximum:,}"
    return f"""<div class="matrix"><table aria-label="Requests by borough and category">
    <thead><tr><th scope="col">Request category</th>{headers}</tr></thead>
    <tbody>{''.join(rows)}</tbody></table></div>
    <div class="heat-key">{mode} <span>{'0%' if share else '0'}</span><i></i>{top}</div>"""


@st.fragment
def heatmap(start,end):
    with st.container(key="heatmap"):
        st.html("<h2>Requests by borough and category</h2>")
        st.caption(f"All five boroughs · Citywide top 10 categories · {start} – {end}. Uses all requests across boroughs regardless of the line chart filters.")
        mode = st.radio("Display",["Request count","Share of borough requests"],
                        key="heat_mode",horizontal=True,label_visibility="collapsed")
        try:
            with st.spinner("Loading borough comparison…"):
                matrix,fetched = heat_data(start,end)
        except api.APIError:
            st.error("The borough comparison could not be loaded. Please retry.")
            st.button("Retry comparison",key="heat_retry")
            return
        if not matrix:
            st.info("No requests found citywide for this date range.")
        else:
            st.html(heat_html(matrix,mode))
            st.caption("Share uses all requests in each borough, including categories outside the top 10. N/A means the borough had no requests.")
        return fetched
