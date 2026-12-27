"""Presentation and short-lived caching for the advanced Ask AI results."""
from datetime import datetime
from html import escape
import re

import altair as alt
import streamlit as st

from nyc311.analytics import analysis311 as a
from nyc311.analytics import changes
from nyc311.ui import change_ui
from nyc311.data import api


@st.cache_data(ttl=300, max_entries=128, show_spinner=False)
def stats(query):
    return a.compute(query), datetime.now(api.NY)


@st.cache_data(ttl=300, max_entries=64, show_spinner=False)
def recap(series, zh, model):
    return a.narrative(series,zh,model)


def chart(series, zh):
    rows = [{"Month":m,"Borough":key,"Requests":n}
            for key,values in series.items() for m,n in values.items()]
    source = alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("Month:O",title="月份" if zh else "Month",axis=alt.Axis(labelAngle=0,labelOverlap=True)),
        y=alt.Y("Requests:Q",title="请求数" if zh else "Requests",axis=alt.Axis(format=",d",tickCount=5),
                scale=alt.Scale(zero=True)),
        color=alt.Color("Borough:N",scale=alt.Scale(domain=list(series),range=["#1E4663","#C25C4D"][:len(series)]),
                        legend=alt.Legend(title=None,orient="top",direction="horizontal")),
        tooltip=["Month:O","Borough:N",alt.Tooltip("Requests:Q",format=",d")])
    plot = source.mark_line(strokeWidth=3,point=alt.OverlayMarkDef(size=72,filled=True))
    plot = (plot.properties(height=235).configure_view(stroke=None)
            .configure_axis(gridColor="#E5EDF2",domain=False,tickColor="#D6E2E9",
                            labelColor="#526E82",titleColor="#1E4663",titlePadding=12)
            .configure_legend(labelFontSize=13,labelColor="#1E4663"))
    st.altair_chart(plot,width="stretch",theme=None)


def cards(pairs):
    cells = "".join(f"<div>{escape(k)}<strong>{escape(str(v))}</strong></div>" for k,v in pairs)
    st.html(f'<div class="insights">{cells}</div>')


def display(question, query, model):
    zh = bool(re.search("[一-鿿]", question))
    scope = " · ".join(x or a.ai.CITY for x in query.areas)
    if query.inherited:
        scope += "（沿用 Overview）" if zh else " (from Overview)"
    if len(query.periods)==1:
        start,end = query.periods[0]
        scope += f" · {start} – {end}"
    category = ("噪音类" if zh else "Noise complaints") if query.names==a.NOISE else (
        " + ".join(query.names) if query.names else "所有类别" if zh else a.ALL)
    st.html(f'<div class="scope"><strong>{escape(category)} · {scope}</strong></div>')
    eligible = changes.supported(query,datetime.now(api.NY).date())
    snapshot = st.session_state.setdefault("change_snapshot",{}) if eligible else {}
    try:
        if "result" not in snapshot:
            with st.spinner("Checking NYC Open Data…"):
                snapshot["result"] = stats(query)
        result, fetched = snapshot["result"]
    except api.APIError:
        st.error("NYC Open Data query failed. No counts inferred. 官方查询失败，请稍后重试。")
        st.button("Retry data",key="retry_v3")
        return
    if query.kind=="close":
        n,hours = result
        cards([("Time to close / 结案耗时",f"{hours:,.2f} h" if n else "—"),
               ("有效结案记录" if zh else "Valid closures", f"{n:,}")])
        if not n:
            st.info("没有有效结案记录。" if zh else "No valid closing times found.")
        st.caption("按创建至结案的平均时长计算，排除时间缺失和负时长，与首次响应时间不同。" if zh else
                   "Mean from creation to closure, excluding missing or negative intervals. This measures closure, not first response.")
    else:
        totals = {k:sum(row.values()) for k,row in result.items()}
        pairs = [(k,f"{n:,}") for k,n in totals.items()]
        if len(result)==2:
            _,winner,gap = a.comparison(result)
            label = ("数量相同" if zh else "Tie") if not winner else (
                ("差值" if zh else "Difference") if query.kind=="compare_dates" else
                (f"{winner} 多出" if zh else f"{winner} leads by"))
            pairs.append((label,f"{gap:,}"))
        if eligible:
            m = changes.measures(query.periods,tuple(totals.values()))
            pairs = [(str(p[0])[:7], f"{v:,}") for p,v in zip(query.periods,totals.values())]
            pairs.append(("净变化" if zh else "Net change",f"{m['delta']:+,}" if m["delta"] else "0"))
        cards(pairs)
        if eligible:
            change_ui.comparison(query,m,zh)
            if not any(totals.values()):
                st.info("两个月均无匹配请求。" if zh else "No matching requests in either month.")
        elif not any(totals.values()):
            st.info("此范围内没有匹配的请求。" if zh else "No matching requests in this range.")
        elif query.kind=="compare_dates":
            if winner:
                st.write(f"{winner} 多 {gap:,} 条。" if zh else f"{winner} had {gap:,} more requests.")
        elif query.kind in ("compare_areas","trend"):
            chart(result,zh)
            if query.kind=="compare_areas":
                with st.spinner("Preparing summary…"):
                    try:
                        text = recap(result,zh,model)
                        title = ("AI 总结" if zh else "AI summary") if model else ("摘要" if zh else "Summary")
                    except a.QueryError:
                        title = "AI 总结不可用 · 统计摘要" if zh else "AI unavailable · Calculated summary"
                        text = a.narrative(result,zh,False)
                st.html(f'<div class="recap"><b>{title}</b> {escape(text)}</div>')
            with st.expander("每月数量" if zh else "Monthly counts"):
                st.table([{"Month":m,**{k:f"{v[m]:,}" for k,v in result.items()}}
                          for m in next(iter(result.values()))])
    if query.names and not eligible:
        st.caption(("包含的官方类别 · " if zh else "Included categories · ")+" · ".join(query.names))
    note = "按纽约当地创建时间统计，包含起止当天" if zh else "Created in New York time, both dates included"
    st.html(f'<div class="query-note">{note} · <a target="_blank" href="https://data.cityofnewyork.us/d/erm2-nwe9">NYC Open Data</a> · {fetched:%Y-%m-%d %H:%M:%S %Z}</div>')
