"""Session-bound multi-series trends and optional evidence."""
from dataclasses import replace
from html import escape
import re

import altair as alt
import streamlit as st

from nyc311.analytics import analysis311 as a
from nyc311.data import api
from nyc311.analytics import changes as c
from nyc311.ui import change_ui as ui
from nyc311.analytics import multi as m

KEYS=("matrix_view","matrix_base","matrix_new")
cached=st.cache_data(ttl=300,max_entries=64,show_spinner=False)(m.fetch)


def month(d):
    return d.strftime("%Y-%m")


def plot(series,dates):
    rows=[dict(month=month(d),series=name,requests=n) for (d,name),n in series.items()]
    hover=alt.selection_point(fields=["month"],nearest=True,on="pointerover",empty=False,clear="pointerout")
    base=alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("month:O",sort=[month(d) for d in dates],axis=alt.Axis(labelAngle=0,labelOverlap=True,labelPadding=9),title=None),
        y=alt.Y("requests:Q",axis=alt.Axis(format=",d"),title="Requests"),
        color=alt.Color("series:N",scale=alt.Scale(range=["#1E4663","#14837E","#CC6557","#9683bd","#b77d19",
            "#4789bd","#943d62","#66912b","#645495","#647d88","#b35220","#336741"]),
            legend=alt.Legend(title=None,orient="top",direction="horizontal",symbolStrokeWidth=3,labelLimit=260)))
    tip=[alt.Tooltip("month:O",title="Month"),alt.Tooltip("series:N",title="Series"),
         alt.Tooltip("requests:Q",title="Requests",format=",d")]
    lines=base.mark_line(strokeWidth=2.8,point=alt.OverlayMarkDef(filled=True,size=52)).encode(tooltip=tip)
    points=base.mark_point(size=115).encode(tooltip=tip,opacity=alt.condition(hover,alt.value(1),alt.value(0))).add_params(hover)
    chart=(lines+points).properties(height=275).configure_view(stroke=None).configure_axis(
        gridColor="#E5EEF3",domain=False,ticks=False,labelColor="#526E82",titleColor="#1E4663")
    st.altair_chart(chart,width="stretch",theme=None)


def display(text,q,model):
    zh=bool(re.search("[一-鿿]",text))
    state=st.session_state
    snapshot=state.setdefault("change_snapshot",{})
    st.html(f'<div class="scope"><strong>{escape(" · ".join(q.areas))}</strong>　{q.months[0]} – {m.period(q.months[-1])[1]}</div>')
    st.caption("  ·  ".join(q.names))
    st.caption(("按纽约当地创建时间统计，含起止日期" if zh else "Created in New York time, both dates included")+f" · [NYC Open Data]({ui.SOURCE})")
    if "cells" not in snapshot:
        try:
            with st.spinner("正在汇总各月请求…" if zh else "Loading monthly requests…"):
                snapshot["cells"]=cached(replace(q,pair=()))
        except api.APIError:
            st.error("月度查询未完成，未将缺失数据计为零。 Monthly query incomplete. No missing results were counted as zero.")
            st.button("Retry monthly query")
            return
    cells=snapshot["cells"]
    by_area,by_name,total=m.aggregate(cells)
    if not sum(total.values()):
        st.info("此范围没有请求。 No matching requests.")
    view=st.radio("Group trends by",["By borough","By category"],horizontal=True,key="matrix_view",label_visibility="collapsed")
    plot(by_area if view=="By borough" else by_name,q.months)
    with st.expander(f"Monthly breakdown · {len(cells)}"):
        st.dataframe([{"Month":month(d),"Borough":b,"Request category":k,"Requests":v}
                      for (d,b,k),v in cells.items()],hide_index=True,width="stretch")
    peak=m.largest(total)
    initial=q.pair or peak
    left,right=st.columns(2)
    for col,key,label,default in zip((left,right),KEYS[1:3],("Baseline month","Comparison month"),initial):
        state.setdefault(key,month(default))
        col.selectbox(label,list(map(month,q.months)),key=key)
    dates={month(d):d for d in q.months}
    x,y=dates[state.matrix_base],dates[state.matrix_new]
    if x==y:
        st.info("请选择不同月份。 Choose two different months.")
        return
    periods=m.period(x),m.period(y)
    stats=c.measures(periods,(total[x],total[y]))
    delta=stats["delta"]
    pct="N/A" if stats["pct"] is None else f'{stats["pct"]:+.2f}%'
    label=("最大相邻月变化" if zh else "Largest adjacent change") if (x,y)==peak and delta else ("所选月份" if zh else "Selected months")
    direction=("增加" if delta>0 else "减少" if delta<0 else "持平") if zh else ("up" if delta>0 else "down" if delta<0 else "unchanged")
    phrase=f"{label} · {month(x)} → {month(y)}　{direction} {abs(delta):,} ({pct})"
    st.html(f'<div class="insights"><div>{month(x)}<strong>{total[x]:,}</strong></div><div>{month(y)}<strong>{total[y]:,}</strong></div><div>Net change<strong>{delta:+,}</strong></div></div><div class="recap">{phrase}</div>')
    if stats["days"][0]!=stats["days"][1]:
        st.caption(("日均请求量" if zh else "Daily average")+f' · {stats["daily"][0]:,.2f} → {stats["daily"][1]:,.2f}')
    rows=m.breakdown(cells,x,y)
    lines=[]
    for sign in (1,-1):
        row=next((r for r in rows if r[-1]*sign>0),None)
        if row:
            b,k,v,w,d=row
            lines.append(f"{b} · {k}　{v:,} → {w:,} ({d:+,})")
    ui.block("Largest increases & decreases",lines or ["各组合均无变化。" if zh else "No combination changed."])
    with st.expander(f"Borough × category · {len(rows)}"):
        st.dataframe([dict(zip(["Borough","Request category",month(x),month(y),"Net change"],r)) for r in rows],
                     hide_index=True,width="stretch")
