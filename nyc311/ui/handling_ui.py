"""Ask AI result panels. Changing tabs reuses the same observation time."""
from datetime import datetime
from html import escape
import streamlit as st
from nyc311.data import api
from nyc311.ui import case_ui
from nyc311.analytics import handling_analysis as h
from nyc311.ui import civic_ui

extract=st.cache_data(ttl=300,max_entries=80,show_spinner=False)(h.plan)
load=st.cache_data(ttl=300,max_entries=64,show_spinner=False)(h.fetch)
write=st.cache_data(ttl=300,max_entries=80,show_spinner=False)(h.message)


def resolve(text,today,enabled):
    if not h.matches(text):
        return None
    if not enabled:
        raise h.a.QueryError("这两项分析需要本地 Qwen，请打开 Use local AI。其他免费查询仍可使用。 Enable local AI for these analyses. Free queries remain available.")
    try:
        return extract(text,today)
    except h.a.QueryError as exc:
        if "Local Qwen unavailable" in str(exc):
            raise h.a.QueryError("请启动 Ollama 并确认已安装 qwen2.5:3b。其他免费功能仍可使用。 Start Ollama and check qwen2.5:3b. Other free tools are available.") from exc
        raise


def sentence(text):
    st.html('<div class="recap">'+escape(text)+'</div>')


def finish(q,records):
    try:
        with st.spinner("Qwen 正在整理结果…" if q.zh else "Preparing a response with Qwen…"):
            selected=h.priorities(records,q.questions) if q.kind=="pace" else tuple(records[:1])
            line=write(q,selected)
    except h.a.QueryError:
        st.warning("本地模型暂不可用，已保留统计结果。 Local model unavailable. Results are preserved.")
        st.button("Retry summary")
        return
    if q.kind=="pace":
        heading="向处理部门追问" if q.zh else "Questions for the agency"
        if len(selected)<q.questions:
            st.caption(f"要求 {q.questions} 条，仅有 {len(selected)} 组可比较数据。" if q.zh else
                       f"Only {len(selected)} comparable pairs for {q.questions} requested questions.")
    else:
        heading="重点" if q.zh else "Highlight"
    lines=[line] if isinstance(line,str) else line
    body="".join(f"<p>{i}. {escape(value)}</p>" for i,value in enumerate(lines,1)) if len(lines)>1 else escape(lines[0])
    st.html(f'<section class="why-block"><h3>{heading}</h3>{body}</section>')


def borough_summaries(q,rows):
    """Compare the same highlighted month pair in every selected borough."""
    focus=rows[0]
    for area in q.areas:
        group=[x for x in rows if x.area==area and
               (x.first,x.second)==(focus.first,focus.second)]
        if not any(x.before.total or x.after.total for x in group):
            yield area+(" · 两期均无请求。" if q.zh else " · No requests in either period.")
            continue

        def change(n):
            if q.zh:
                return f"增加 {n:,} 条" if n>0 else f"未增加，减少 {-n:,} 条" if n else "未增加，数量持平"
            return f"up by {n:,}" if n>0 else f"down by {-n:,}" if n else "unchanged"

        delta=sum(x.delta for x in group)
        parts=[area+(" · 所选类别合计" if q.zh else " · Selected requests ")+change(delta)]
        for x in group[:2]:
            if not x.mature:
                rate="观察期未满" if q.zh else "pending"
            elif x.pp is None:
                rate="有效样本不足" if q.zh else "insufficient sample"
            elif not x.pp:
                rate="持平" if q.zh else "unchanged"
            elif q.zh:
                rate=("下降" if x.pp<0 else "上升")+f" {h.points(abs(x.pp)).lstrip('+')} 个百分点"
            else:
                rate=f"{h.points(x.pp)} pp"
            label=x.name+(" "+change(x.delta) if len(group)>1 else "")
            parts.append(label+(f"，{q.days} 天内结案率{rate}" if q.zh else f", {q.days}-day closure rate {rate}"))
        if len(group)>2:
            parts.append("仅列两个重点类别，详见全部组合" if q.zh else "Two highlights shown. See all comparisons")
        yield ("。".join(parts)+"。" if q.zh else ". ".join(parts)+".")


def pace(q,cells,now):
    zh=q.zh
    rows=h.compare(q,cells,now)
    if not rows or not any(v.total for v in cells.values()):
        st.info("没有匹配请求。" if zh else "No matching requests.")
        return
    pending=sorted({r.second for r in rows if not r.mature})
    if pending:
        text=", ".join(f"{d:%Y-%m}" for d in pending)
        st.info((f"{text} 尚未成熟，已满 {q.days} 天的记录仅展示样本数，暂不判断该月进度。" if zh else
                 f"{text} is not mature. Eligible counts are shown, but no comparison is made yet."))
    r=rows[0]
    st.caption((f"各区对比 · {r.first:%Y-%m} → {r.second:%Y-%m} · 优先选取请求增加且结案率降幅最大的月份组合，各区使用相同月份。"
                if zh else f"Borough comparison · {r.first:%Y-%m} → {r.second:%Y-%m} · Same months for all boroughs, prioritizing the largest closure rate drop during growth."))
    for summary in borough_summaries(q,rows):
        sentence(summary)
    st.caption((f"结案率仅比较观察期完整的月份。分母为已满 {q.days} 天、可判断是否按期结案的请求。"
                if zh else f"Rates use mature months only. Eligible requests are at least {q.days} days old with a known outcome."))
    def line(b,k,d,v):
        end=dict(q.periods)[d]
        mature=end<(now-h.DAY*q.days).date()
        return [escape(b),escape(k),f"{d:%Y-%m}",f"{v.total:,}",f"{v.sample:,}",f"{v.excluded:,}",
                f"{v.hits:,}",h.pct(v.rate) if mature else ("未成熟" if zh else "Pending")]
    headers=(["行政区","请求类别","月份","总量","有效样本","排除","按期结案","结案率"] if zh else
             ["Borough","Category","Month","Total","Eligible","Excluded","On time","Rate"])
    # Keep one agency question, without limiting the evidence to its winner.
    pairs=list(dict.fromkeys((v.area,v.name) for v in rows))
    if len(pairs)>8:
        pairs=[next(pair for pair in pairs if pair[0]==b) for b in q.areas
               if any(pair[0]==b for pair in pairs)]
        st.caption("每区展示一个重点类别，其他类别见下方全部组合。" if zh else
                   "One highlight per borough. See all comparisons below for other categories.")
    else:
        st.caption("下表列出各区各类别的月度数据，追问按数据优先级排列。" if zh else
                   "Monthly results for each borough and category, followed by prioritized agency questions.")
    focus=[line(b,k,d,cells.get((b,k,d),h.Counts())) for b in q.areas
           for area,k in pairs if area==b for d,_ in q.periods]
    civic_ui.table(headers,focus)
    with st.expander("全部组合 · All comparisons"):
        st.dataframe([{"Borough":v.area,"Category":v.name,"Baseline":str(v.first)[:7],"Comparison":str(v.second)[:7],
                       "Change":v.delta,"Rate Δ (pp)":h.points(v.pp),
                       "Status":("Pending" if not v.mature else "N/A" if v.pp is None else "Mature"),
                       "Eligible (base → new)":f"{v.before.sample:,} → {v.after.sample:,}",
                       "Excluded (base → new)":f"{v.before.excluded:,} → {v.after.excluded:,}"} for v in rows],
                     hide_index=True,width="stretch")
        st.dataframe([dict(zip(headers,line(b,k,d,v))) for (b,k,d),v in cells.items()],hide_index=True,width="stretch")
    if r.pp is not None:
        finish(q,rows)


def waits(q,cells):
    zh=q.zh
    rows,sizes=h.rank(q,cells)
    sentence((f"各区分别筛选 ≥ {q.minimum} 个有效样本的类别，按总量取较低一半（向下取整），再按长期未结案比例降序取前 {q.limit} 类。" if zh else
              f"Per borough, keep categories with ≥ {q.minimum} eligible requests, take the lower half by total volume (rounded down), then rank the top {q.limit} by open share."))
    st.caption((f"按查询时的当前状态 · 分子为满 {q.days} 天且仍未结案数，分母为满 {q.days} 天且状态明确的请求数。跨月合计后计算比例，排除零未结案类别。" if zh else
                f"Current status at query time · Open requests aged ≥ {q.days} days divided by all known-status requests of that age. Counts are pooled across months. Zero-open categories are omitted."))
    st.caption(("达标类别 → 低量候选　" if zh else "Eligible → lower volume　")+"　·　".join(f"{b} {n} → {k}" for b,(n,k) in sizes.items()))
    if not rows:
        st.info("没有符合条件的类别。可扩大候选范围或降低最小样本量。" if zh else "No qualifying categories. Broaden the selection or reduce the minimum sample size.")
        return
    for b in q.areas:
        n=sum(area==b for area,_,_ in rows)
        if n<q.limit:
            st.caption(f"{b} 仅有 {n} 个类别符合条件，目标为 {q.limit} 个。" if zh else
                       f"{b} has {n} qualifying categories out of {q.limit} requested.")
    headers=["行政区","请求类别","请求总量","有效样本","长期未结案","未结案比例"] if zh else ["Borough","Request category","Requests","Eligible","Long-open","Open share"]
    civic_ui.table(headers,[[escape(b),escape(k),f"{v.total:,}",f"{v.sample:,}",f"{v.hits:,}",f"<b>{h.pct(v.rate)}</b>"] for b,k,v in rows])
    finish(q,rows)


def display(q):
    now=st.session_state.setdefault("handling_clock",case_ui.now())
    title=list(h.CARDS)[q.kind=="wait"]
    st.html(f"<h2>{title}</h2>")
    ranges=q.periods if len(q.periods)==2 else [(q.periods[0][0],q.periods[-1][1])]
    st.markdown("**"+" · ".join(q.areas)+"**　"+" / ".join(f"{s} – {e}" for s,e in ranges))
    st.caption(("按纽约创建时间 · 查询时点 " if q.zh else "New York creation dates · Checked ")+f"{now} NY · [NYC Open Data](https://data.cityofnewyork.us/d/erm2-nwe9)")
    try:
        if "handling_cells" not in st.session_state:
            with st.spinner("按行政区、类别和月份汇总…" if q.zh else "Grouping monthly cohorts…"):
                st.session_state.handling_cells=load(q,now)
        cells=st.session_state.handling_cells
    except api.APIError:
        st.error("官方数据查询不完整，未将失败月份计为零。 Incomplete API response. Failed months were not counted as zero.")
        st.button("Retry analysis")
        return
    actual=sorted({k for b,k,d in cells})
    if q.names:
        st.caption(" · ".join(q.names))
    with st.expander(f"Matched categories · {len(actual)}"):
        st.text(" · ".join(actual) or "—")
    if q.kind=="pace":
        pace(q,cells,now)
    else:
        waits(q,cells)
