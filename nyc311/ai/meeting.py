"""One verified meeting plan, rendered in one or both languages."""
import json
import re
from dataclasses import replace
from nyc311.analytics import civic as c

def preferences(text):
    t=text.lower()
    both=bool(re.search(r"双语|中英|英中|bilingual|chinese\s*(?:and|&|/|\+)\s*english|english\s*(?:and|&|/|\+)\s*chinese",t))
    seconds=30
    duration=re.search(r"(\d+(?:\.\d+)?|一|两|二|三|one|two|three)\s*[- ]?(秒|分钟|seconds?|secs?|minutes?|mins?\b)",t)
    if duration:
        n,unit=duration.groups()
        number={"一":1,"二":2,"两":2,"三":3,"one":1,"two":2,"three":3}.get(n)
        seconds=(number or float(n))*(60 if unit.startswith(("分","m")) else 1)
    elif re.search("简短|短一点|更短|shorter|short opening|quick opening",t):
        seconds=15
    elif re.search("详细|长一点|更长|longer|extended",t):
        seconds=60
    return both,seconds

def requested_questions(text):
    """Match the number modifying questions, never a date or findings count."""
    match=re.search(
        r"(\d+|[一二两三四五六七八九十]+)\s*(?:个|条|句|项|道)?\s*"
        r"(?:值得|需要|可以|会上|在会上|直接|最|重点|继续|进一步|向部门|跟进|问|提|讨论|的|提出|追问|\s)*问题"
        r"|\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
        r"(?:(?:follow[- ]?up|key|important|priority|meeting|actionable|specific)\s+)*questions?\b",
        text.lower())
    if not match:
        return None
    token=match[1] or match[2]
    words=dict(zip("one two three four five six seven eight nine ten".split(),range(1,11)))
    words.update(zip("一二三四五六七八九十",range(1,11)))
    words["两"]=2
    return int(token) if token.isdigit() else words.get(token,11)


def additional_questions(zh):
    return [pair[0 if zh else 1] for pair in [
        ("哪些类别对两期请求量的差异影响最大？","Which categories contributed most to the difference in request volume between the two periods?"),
        ("哪些街区的请求最集中？","Which neighborhoods accounted for the most requests?"),
        ("这批请求的结案耗时中位数是多少？","What was the median time to close for completed cases in this group?"),
        ("哪些类别的重复上报最多？","Which categories had the most repeat reports?"),
        ("哪些请求需要多个部门共同处理？","Which requests require coordination across agencies?"),
        ("本期有多少请求在结案后重新打开？","How many requests from this period were reopened after closure?"),
        ("哪些案件仍在等待现场核查？","Which cases are still awaiting a site inspection?"),
        ("居民可以通过什么渠道核实处理进度？","Where can residents check the status of their requests?"),
        ("下次会议将用什么指标衡量处理进展？","Which measure will we use to track progress at the next meeting?"),
    ]]


def plan(q,now,base,current,aged,request,facts,seconds):
    t=request.lower()
    def options(pairs,default):
        return next(([key] for key,pattern in pairs if re.search(pattern,t)),default)
    focus=options([("open","未结|未办|积压|long.open|backlog|unresolved|still open"),
                   ("category","主要类别|最多的类别|top categor|leading categor"),
                   ("volume","总量|请求量变化|volume|total requests")],list(facts))
    requested=focus[0] if len(focus)==1 else None
    breakdown=options([("agency","部门|机构|agenc|department"),("location","街区|邮编|neighborhood|zip code"),
                       ("category","按类别|分类型|by category|by type"),("timing","耗时|处理时间|time to close")],
                      ["category","agency","location"])
    audience=options([("staff","部门代表|工作人员|面向部门|agency staff|agency representatives|department heads"),
                      ("board","社区委员会|议员|委员|理事会|board|council"),
                      ("residents","居民|街坊|residents|neighbors")],["community","staff","board","residents"])
    fields={"lead":c.a.choose(focus if set(focus)<=facts.keys() else list(facts)),
            "audience":c.a.choose(audience),"breakdown":c.a.choose(breakdown),
            "opening":c.a.choose(["welcome","purpose"]),"action":c.a.choose(["update","owner"])}
    top=max((k for k in current if k),key=current.get,default=None)
    data=dict(request=request,borough=q.area or "Citywide",created=list(map(str,q.current)),baseline=list(map(str,q.baseline)),
              checked_ny=str(now),age_days=q.days,strict=q.strict,opening_seconds=seconds,questions=requested_questions(request) or 1,
              top_category=top,top_count=current.get(top,0),total=sum(current.values()),previous=sum(base.values()),
              long_open=sum(aged.values()) if "open" in facts else None)
    raw=c.a.ai.structured(
        "Plan the requested meeting brief. Choose a lead, audience (default community), opening, "
        "breakdown to ask for and action (owner or update date).",
        json.dumps(data,ensure_ascii=False,separators=(",",":")),c.a.schema(fields))
    if not isinstance(raw,dict) or any(raw.get(k) not in v["enum"] for k,v in fields.items()):
        raise c.a.QueryError("Invalid meeting plan")
    return dict(raw,missing=requested=="open" and "open" not in facts)

def spoken(q,now,base,current,aged,p,seconds,count):
    zh=q.zh
    def tr(cn,en):
        return cn if zh else en
    area=q.area or tr("全市","New York City")
    start,end=q.current
    whole=start.day==1 and end==c.multi.period(start)[1]
    when=tr(f"{start.year} 年 {start.month} 月",start.strftime("%B %Y")) if whole else c.span(q.current)
    total,prior=sum(current.values()),sum(base.values())
    n=sum((aged or {}).values())
    age=tr("超过","more than") if q.strict else tr("至少","at least")
    top=max((k for k in current if k),key=current.get,default="")
    top_count=current.get(top,0)
    audience={"community":("各位好","everyone"),"staff":("各位部门同事好","colleagues"),
              "board":("各位委员好","board members"),"residents":("各位街坊好","neighbors")}[p["audience"]]
    greet=tr(audience[0]+"，感谢大家来参加今天的会议。","Thank you for joining us, "+audience[1]+".") if p["opening"]=="welcome" else tr(audience[0]+"，今天我们来看看社区的服务请求。","Welcome, "+audience[1]+". Let’s look at what our community has reported.")
    volume=tr(f"{when}，{area} 共收到 {total:,} 条 311 请求。",f"In {when}, {area} received {total:,} requests through 311.")
    change=tr(f"对比期为 {prior:,} 条。",f"That compares with {prior:,} in the earlier period.")
    detail=tr(f"其中，{top} 最多，共有 {top_count:,} 条。",f"The most common category was {top}, with {top_count:,} reports.")
    opened=tr(f"截至查询时，其中有 {n:,} 条仍未结案，已开放{age} {q.days} 天。",f"At the time of our check, {n:,} of those requests were still open after {age} {q.days} days.")
    if p["missing"]:
        lead=tr("这批请求目前还不能按所选天数评估。","We cannot yet assess long-open cases for this period.")
        aim=tr("今天先确定何时复查。","Let’s agree on when to check again.")
        priority=tr("先安排复查日期，避免把观察时间不足当作没有积压。","Set a review date so that a short observation window is not mistaken for an empty backlog.")
    elif p["lead"]=="open" and n:
        lead=opened
        aim=tr("今天想请大家确定，谁来跟进这些请求，居民什么时候能收到下一次进度更新。","Today, let’s agree on who will follow up on these cases and when residents can expect an update.")
        priority=tr(f"先核对这 {n:,} 条仍未结案的请求。它们都已达到观察期限，值得逐项确认下一步行动。",f"Review the {n:,} outstanding requests first. Each has reached the age threshold and needs a clear next step.")
    elif p["lead"]=="category":
        lead=detail
        aim=tr("今天请大家讨论，这类请求应该优先跟进哪些地方。","Let’s decide where follow-up on this category would be most useful.")
        priority=tr(f"优先核查 {top}，因为它在本期的上报量最高。",f"Start with {top}. It accounted for more reports than any other category in this period.")
    else:
        lead=opened if p["lead"]=="open" else change
        aim=tr("今天请大家确定下一步需要查看哪些明细。","Today, let’s agree on which details to examine before deciding where to focus our follow-up.")
        priority=tr("目前没有达到期限的未结案请求，建议约定下一次复查时间。","No open requests meet the age threshold yet. Set a date to check again.") if p["lead"]=="open" else tr(f"先核对两期的请求量。两期相差 {abs(total-prior):,} 条，需要结合明细判断哪些类别发生了变化。",f"Review the difference of {abs(total-prior):,} requests between periods. A breakdown would show which categories changed.")
    parts=[greet,volume,lead,aim]
    if seconds<=20:
        parts=[volume,lead]
    elif seconds>=40:
        extra=[x for x in [change,detail if top else ""] if x and x!=lead]
        extra.append(tr("这些数字反映的是居民上报的请求，单靠它们还无法判断问题发生的原因。","These figures describe what people reported. They cannot tell us on their own why conditions changed."))
        if seconds>=55:
            extra.append(tr("请大家回想一下，哪些来电已经得到回复，哪些居民还在等待消息。会后我们需要一个明确的联系人。","As we go through the figures, think about the residents who have heard back and those who may still be waiting for news. We need a clear point of contact after this meeting."))
        parts[2:2]=extra
    by={"agency":("按负责部门","by responsible agency"),"category":("按请求类别","by request category"),
        "location":("按街区","by neighborhood"),"timing":("按处理时长","by handling time")}[p["breakdown"]]
    subject=tr(f"这 {n:,} 条未结案请求",f"the {n:,} open requests") if p["lead"]=="open" and n else tr("本期请求","this period’s requests")
    action=tr("并说明下次何时更新进度","and tell us when to expect the next update") if p["action"]=="update" else tr("并明确由谁负责后续更新","and identify who will report back")
    question=tr(f"能否提供{subject}{by[0]}汇总的清单，{action}？",f"Could you provide a breakdown of {subject} {by[1]} {action}?")
    if p["missing"] or (p["lead"]=="open" and not n):
        question=tr(f"何时能按创建后 {q.days} 天的标准复查这批请求，并提供{by[0]}的未结案清单？",f"When can we recheck this group against the {q.days}-day threshold and receive a list of open cases {by[1]}?")
    questions=[question]
    if count>1:
        if not p["missing"] and (p["lead"]!="open" or n):
            questions[0]=tr(f"能否提供{subject}{by[0]}汇总的清单？",f"Could you provide a breakdown of {subject} {by[1]}?")
        questions.append(tr("哪个部门将负责跟进，居民何时能收到下一次进度更新？",
                            "Which agency will follow up, and when can residents expect the next progress update?"))
        questions.extend(additional_questions(zh)[:count-2])
    heading="Question to ask at the meeting" if count==1 else "Questions to ask at the meeting"
    return [(tr("开场白","Opening"),["".join(parts) if zh else " ".join(parts)]),
            (tr("优先讨论事项","Priority for discussion"),[priority]),
            (tr("会上可以直接问",heading),questions)]

def build(q,now,base,current,aged,request,model):
    both,seconds=preferences(request)
    count=requested_questions(request)
    facts=c.findings(q,base,current,aged,now)
    if not facts:
        return [],False
    decision=None
    if model:
        try:
            decision=plan(q,now,base,current,aged,request,facts,seconds)
        except (c.a.QueryError,TimeoutError):
            pass
    versions=[]
    for zh in ([q.zh,not q.zh] if both else [q.zh]):
        task=replace(q,zh=zh)
        local=c.findings(task,base,current,aged,now)
        lines,checks=c.organize(local,zh,False)
        blocks=[]
        if decision:
            blocks=spoken(task,now,base,current,aged,decision,seconds,count or 1)
            keys=list(dict.fromkeys([decision["lead"],*local]))
            lines=[local[k] for k in keys]
        blocks.append(("主要发现" if zh else "Key findings",lines))
        if not decision:
            if count:
                checks=(checks+additional_questions(zh))[:count]
            blocks.append(("跟进问题" if zh else "Questions for follow-up",checks))
        area=q.area or ("全市" if zh else "Citywide")
        title=area+(" 社区会议简报" if zh else " · Community meeting brief")
        age=(">" if q.strict else "≥")+f" {q.days}"
        scope=(f"请求创建日期 {c.span(q.current)} · 基期 {c.span(q.baseline)} · 未结案时长 {age} 天" if zh else
               f"Created {c.span(q.current)} · Baseline {c.span(q.baseline)} · Open age {age} days")
        source=("纽约查询时间 " if zh else "Checked in New York ")+str(now)+" · NYC Open Data · "+c.SOURCE
        versions.append((title,scope,blocks,source))
    return versions,model and not decision

def export(versions):
    pages=[]
    for title,scope,blocks,source in versions:
        text=[title,scope]
        for heading,items in blocks:
            text.extend(["",heading,*[f"{i}. {v}" if len(items)>1 else v for i,v in enumerate(items,1)]])
        pages.append("\n".join([*text,"",source]))
    return "\n\n".join(pages)
