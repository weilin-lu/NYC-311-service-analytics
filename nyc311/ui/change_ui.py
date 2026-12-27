"""Monthly comparisons and compact summary cards."""
from html import escape
import altair as alt
import streamlit as st

SOURCE="https://data.cityofnewyork.us/d/erm2-nwe9"


def comparison(query,m,zh):
    labels=[str(start)[:7] for start,_ in query.periods]
    rows=[dict(month=label,requests=m[k]) for label,k in zip(labels,("base","new"))]
    chart=alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("month:N",sort=labels,axis=alt.Axis(title=None,labelPadding=10)),
        x=alt.X("requests:Q",axis=None,scale=alt.Scale(domain=[0,max(1,m["base"],m["new"])*1.18])),
        tooltip=[alt.Tooltip("month:N",title="Month"),alt.Tooltip("requests:Q",format=",d",title="Requests")])
    bars=chart.mark_bar(size=20,cornerRadiusEnd=4).encode(color=alt.Color("month:N",legend=None,
             scale=alt.Scale(domain=labels,range=["#82a9c4","#1e4663"])))
    text=chart.mark_text(align="left",dx=6,color="#1e4663",fontSize=13).encode(text=alt.Text("requests:Q",format=",d"))
    st.altair_chart((bars+text).properties(height=84).configure_axis(domain=False,ticks=False,labelColor="#1e4663")
                     .configure_view(stroke=None),width="stretch",theme=None)
    st.caption(" · ".join(f"{first} – {last}" for first,last in query.periods))
    x,y=labels
    d=m["delta"]
    pct="N/A" if m["pct"] is None else f'{m["pct"]:+.2f}%'
    if zh:
        direction="增加" if d>0 else "减少"
        message=f"{y} 比 {x} {direction} {abs(d):,} 条" if d else f"{y} 与 {x} 请求数相同，净变化 0 条"
        message+=f"（相对基期 {pct}）。"
    else:
        direction="more" if d>0 else "fewer"
        message=(f"{y} had {abs(d):,} {direction} requests than {x}" if d else f"No change from {x} to {y} (0 requests difference)")
        message+=f" ({pct} relative to {x})."
    st.html(f'<div class="recap">{message}</div>')
    if m["days"][0]!=m["days"][1]:
        st.caption(("日均请求数" if zh else "Daily average")+" · "+"  →  ".join(
            f"{label} ({days} {'天' if zh else 'days'})  {value:,.2f}" for label,days,value in zip(labels,m["days"],m["daily"])))


def block(title,lines):
    items="".join(f"<li>{escape(line)}</li>" for line in lines)
    st.html(f'<section class="why-block"><h3>{title}</h3><ul>{items}</ul></section>')


