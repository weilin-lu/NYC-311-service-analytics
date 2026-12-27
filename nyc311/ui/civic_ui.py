"""Ask AI list, review and meeting handout views."""
from html import escape
import streamlit as st
from nyc311.data import api
from nyc311.ui import case_ui
from nyc311.analytics import civic as c
from nyc311.ai import meeting

cached_follow=st.cache_data(ttl=300,max_entries=80,show_spinner=False)(c.follow)
cached_open=st.cache_data(ttl=300,max_entries=80,show_spinner=False)(c.long_counts)
cached_parse=st.cache_data(ttl=300,max_entries=80,show_spinner=False)(c.extract)


def resolve(text,today,area,model):
    q=c.parse(text,today,area)
    if q and q.kind=="brief":
        count=meeting.requested_questions(text)
        if count is not None and not 1<=count<=10:
            raise c.a.QueryError("请指定 1 至 10 个会议问题。 Please request 1–10 meeting questions.")
    if q and model and q.kind!="brief":
        try:
            return cached_parse(text,q)
        except c.a.QueryError:
            st.session_state.civic_fallback=True
    return q


def table(headers,rows):
    head="".join(f"<th>{h}</th>" for h in headers)
    body="".join("<tr>"+"".join(f"<td>{cell}</td>" for cell in row)+"</tr>" for row in rows)
    st.html(f'<div class="records civic-table" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def scope(q,now):
    zh=q.zh
    title=c.TITLES[q.kind]
    area=q.area or "Citywide"
    op=">" if q.strict else "≥"
    st.html(f'<h2>{title}</h2>')
    labels=[area]
    if q.baseline:
        labels.append(("基期 " if zh else "Baseline ")+c.span(q.baseline))
    labels.append(("创建日期 " if zh else "Created ")+c.span(q.current))
    st.html('<div class="recap">'+escape("　·　".join(labels))+'</div>')
    conditions=[f"Open age {op} {q.days} d",f"{now:%Y-%m-%d %H:%M:%S} New York",f"[NYC Open Data]({c.SOURCE})"]
    if q.kind=="follow":
        conditions[:0]=[" + ".join(q.names) or "All categories",f"Oldest {q.limit}"]
    st.caption(" · ".join(conditions))


def recent(q):
    st.info("所选日期内的请求均未达到时长阈值。请选择更早的日期或调低阈值。" if q.zh else
            "No requests from this period are old enough. Choose earlier dates or a lower threshold.")


def follow(q,now):
    if c.too_recent(q,now):
        recent(q)
        return
    with st.spinner("Loading open requests…"):
        records=cached_follow(q,now)
    if not records:
        st.info("没有符合条件的未结案请求。可降低天数阈值或扩大创建日期范围。" if q.zh else
                "No matching open requests. Try a lower threshold or a wider creation window.")
        return
    rows=[]
    for r in records:
        ident,name,b,agency,status=[escape(r.get(k) or "—") for k in ("unique_key","complaint_type","borough","agency","status")]
        color="progress" if status.lower()=="in progress" else ""
        rows.append([ident,name,b.title(),case_ui.local_time(r["created_date"]),agency,
                     f'<span class="pill {color}">{status}</span>',f'<b>{r["age"]} d</b>'])
    table(["Request ID","Request category","Borough","Created (NY)","Agency","Status","Open age"],rows)


def review(q,now,base,current,aged):
    zh=q.zh
    st.caption("长期未结案数仅统计对比期创建、截至本次查询仍未结案且达到时长阈值的请求。先按该数量，再按净增量降序排列。" if zh else
               "Long-open counts cover only requests created in the comparison period and still open at query time. Sorted by long-open count, then net increase.")
    rows=c.priorities(base,current,aged)
    if not rows:
        st.info("没有同时满足数量增长和长期未结案条件的类别。" if zh else "No category meets both criteria.")
        return
    labels=["Request category","Baseline","Comparison","Net change","Long-open","Selection reason"]
    table(labels,[[escape(k),f"{x:,}",f"{y:,}",f"+{d:,}",f"<b>{n:,}</b>",
                   f"净增 {d:,} 条，{n:,} 条长期未结案" if zh else f"Up {d:,} with {n:,} long-open"] for k,x,y,d,n in rows])
    left,right=st.columns([2,1],vertical_alignment="bottom")
    selected=left.selectbox("Request category",[r[0] for r in rows],key="review_choice")
    if right.button("View follow-up list",type="primary",width="stretch"):
        st.session_state.review_detail=selected
    if st.session_state.get("review_detail")==selected:
        st.divider()
        detail=c.drill(q,selected)
        scope(detail,now)
        follow(detail,now)


def brief(q,now,base,current,aged,model):
    zh=q.zh
    state=st.session_state
    if "handout" not in state:
        with st.spinner("正在整理简报…" if zh else "Preparing the meeting brief…"):
            state.handout=meeting.build(q,now,base,current,aged,state.answer[0],model)
    versions,failed=state.handout
    if not versions:
        st.info("两期均无请求，暂时无法生成简报。" if zh else "Neither period has reports to summarize.")
        return
    if failed:
        st.warning("无法生成会议发言稿，已保留数据和模板简报。" if zh else "Meeting script unavailable. Showing the verified template brief.")
        st.button("Retry brief",on_click=state.pop,args=("handout",None))
    for title,summary,blocks,source in versions:
        st.html(f"<h2>{escape(title)}</h2><div class='recap'>{escape(summary)}</div>")
        for heading,items in blocks:
            body=("<ol>"+"".join("<li>"+escape(item)+"</li>" for item in items)+"</ol>" if len(items)>1 else escape(items[0]))
            st.html('<section class="why-block"><h3>'+escape(heading)+'</h3>'+body+'</section>')
        st.caption(source.replace(c.SOURCE,"").replace("NYC Open Data · ","[NYC Open Data]("+c.SOURCE+")"))
    text=meeting.export(versions)
    with st.expander("复制简报" if zh else "Copy brief"):
        st.code(text,language=None,wrap_lines=True)
    st.download_button("下载简报" if zh else "Download brief",text,"community-brief.txt","text/plain",on_click="ignore")


def display(q,model,summary):
    s=st.session_state
    now=s.setdefault("civic_now",case_ui.now())
    if q.kind!="brief":
        scope(q,now)
    if s.get("civic_fallback"):
        st.caption("模型解析不可用，使用已识别的筛选条件。" if q.zh else "Using the built-in parser. Check the filters above.")
    try:
        if q.kind=="follow":
            return follow(q,now)
        if c.too_recent(q,now):
            recent(q)
            if q.kind=="review":
                return
        if "civic_data" not in s:
            with st.spinner("Checking category counts and current status…"):
                base=summary(*q.baseline,q.area)[0]
                current=summary(*q.current,q.area)[0]
                aged=cached_open(q,now)
                s.civic_data=(base,current,aged)
        if q.kind=="review":
            review(q,now,*s.civic_data)
        else:
            brief(q,now,*s.civic_data,model)
    except api.APIError:
        st.error("官方查询未完成，请重试。 NYC Open Data query failed. Please retry.")
        st.button("Retry query")
