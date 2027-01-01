"""Only the dated section of Huawei's visible daily cards, retained on this computer."""
from datetime import datetime
import re
import time
from library import js,write_record,TZ
from syncplan import OPTIONAL_SIGNALS
from device import center, DAY, MONTH, labels, require, Paused, calendar_cell

PAGES={"心率":"心脏健康","心率变异性":"心脏健康","压力":"情绪健康","情绪":"情绪健康","血氧饱和度":"血氧饱和度"}
TABS={"心率":"心率","心率变异性":"心率变异性 (HRV)","压力":"压力","情绪":"情绪"}
END={"洞察","血氧小知识","数据解读","健康研究","推荐内容","更多服务","情绪小知识","压力小知识",
     "心脏小知识","情绪健康小知识","心电图","脉搏波心律失常分析","查看更多血氧数据","查看全部心率数据","查看全部 HRV 数据"}


ERROR=re.compile(r"加载失败|读取失败|连接失败|获取失败|同步失败|加载超时|网络(?:错误|异常|不可用|连接失败)|请重试|重试加载|无法加载|服务异常")
LOADING=re.compile(r"正在加载|加载中|正在同步|同步中|请稍候")
BLANK=re.compile(r"(?:--+|—+|–+)(?:[,，]?\s*(?:毫秒|ms|%|次/分钟))?",re.I)
EMPTY_TEXT=re.compile(
    r"(?:(?:今日|当天|当日|该日|本日|当前|所选日期|此日期|该日期|本时段|当天还)?"
    r"(?:暂无|尚无|没有|还没有|无|暂时没有)(?:任何|相关|有效|可用|测量|监测|检测|的)*"
    r"(?:心率变异性|HRV|心率|情绪健康|情绪|压力|血氧饱和度|血氧|步数)?(?:测量|监测)?(?:数据|记录)"
    r"|(?:今日|当日|当天|尚|暂|还)?未(?:进行)?(?:测量|监测|检测)(?:情绪|HRV|心率变异性)?"
    r"|(?:当前|本|该|此)?(?:设备|手表)(?:暂)?不支持(?:该功能|此功能|该项测量|此项测量|情绪监测|心率变异性监测|HRV监测)?)"
    r"[。！!]?",re.I)


SIGNAL_NAME=re.compile(r"心率变异性|HRV|心率|情绪健康|情绪|压力|血氧饱和度|血氧|步数",re.I)


def empty_text(text,key=None,*,named=False):
    text=re.sub(r"\s+","",text)
    if not EMPTY_TEXT.fullmatch(text):return False
    name=SIGNAL_NAME.search(text)
    if not name:return not named
    field=name[0].upper()
    field={"HRV":"心率变异性","情绪健康":"情绪","血氧":"血氧饱和度"}.get(field,field)
    return key is None or field==key


def section(view,title):
    i=next((i for i,(b,s) in enumerate(view) if s==title and 110<center(b)[1]<300),None)
    if i is None:
        raise Paused("没有找到"+title+"的日视图。")
    part=view[i:]
    require(part,"日","周","月","半年","年")
    return part


def header(part):
    return [(b,m) for b,t in part if 500<center(b)[1]<670 and (m:=DAY.fullmatch(t))]


def matches(part,day):
    stamps=header(part)
    return bool(stamps) and all((int(m[1] or day.year),int(m[2]),int(m[3]),m[4].replace("天","日"))==
                    (day.year,day.month,day.day,"一二三四五六日"[day.weekday()]) for b,m in stamps)


def parse(view,day,key):
    part=section(view,PAGES[key])
    if not matches(part,day):raise Paused(key+"页日期未核实，未写入。")
    items=[]
    visible=[]
    for bounds,text in part:
        if text in END:break
        if key=="情绪" and text=="数据分析" and "愉悦" in items:
            # A pressure section sometimes remains below the emotion tab.
            if any("压力范围" in s for b,s in part):break
        if bounds=="[0,0][0,0]" or not text.strip() or len(text)>=200 or "双击并按住" in text:
            continue
        text=text.replace("\u200b","").strip()
        visible.append((center(bounds)[1],text))
        items.append(text)
    head=[s for y,s in visible if 630<y<980]
    chart=[s for y,s in visible if 630<y<1850]
    error=any(ERROR.search(t) for t in chart)
    loading=any(LOADING.search(t) for t in chart)
    empty=any(BLANK.fullmatch(t) for t in head)
    missing=any(empty_text(t,key) for t in chart)
    # Both tabs share the header. Never use pressure readings to infer an empty emotion chart.
    named_empty=any(empty_text(t,key,named=True) for t in chart)
    def get(pattern,lines=items):
        return next((m for t in lines if (m:=re.fullmatch(pattern,t))),None)
    fields={}
    if key=="心率":
        if not ("次/分钟" in items or "查看全部心率数据" in labels(part) or named_empty):raise Paused("心率图尚未就绪。")
        if m:=get(r"(\d+)[-–~至](\d+),?\s*次/分钟",head):
            fields.update(最低心率=int(m[1]),最高心率=int(m[2]))
        if m:=get(r"静息心率\s*(\d+)\s*次/分钟"):
            fields["静息心率"]=int(m[1])
        if m:=get(r"(\d+),\s*次/分钟",head):fields["页面心率"]=int(m[1])
    elif key=="心率变异性":
        if not (any("毫秒" in t for t in chart) or "查看全部 HRV 数据" in labels(part) or named_empty):
            raise Paused("HRV 图尚未就绪。")
        if m:=get(r"(\d+(?:\.\d+)?),?\s*毫秒",head):fields["HRV_毫秒"]=float(m[1])
        if m:=get(r"(\d+(?:\.\d+)?)[-–~至](\d+(?:\.\d+)?),?\s*毫秒",head):
            fields.update(最低HRV=float(m[1]),最高HRV=float(m[2]))
    elif key=="血氧饱和度":
        if m:=get(r"(\d+)[-–~至](\d+),?\s*%",head):
            if not 0<=int(m[1])<=int(m[2])<=100:raise Paused("血氧范围无法确认。")
            fields.update(最低血氧=int(m[1]),最高血氧=int(m[2]))
        if "平均血氧" in items:
            i=items.index("平均血氧")
            if m:=get(r"(\d+(?:\.\d+)?)\s*%",items[i+1:i+2]):
                if float(m[1])<=100:fields["平均血氧"]=float(m[1])
        if m:=get(r"(\d+),\s*%",head):
            if int(m[1])<=100:fields["页面血氧"]=int(m[1])
    elif key=="压力":
        if "愉悦" in items or any(empty_text(t,"情绪",named=True) for t in chart):raise Paused("压力图尚未就绪。")
        if m:=get(r"(\d+)[-–~至](\d+),?\s*压力范围"):
            fields.update(最低压力=int(m[1]),最高压力=int(m[2]))
        scores=list(dict.fromkeys(t for t in head if re.fullmatch(r"\d+,\s*(放松|正常|中等|偏高|较高)",t)))
        if scores:fields["页面压力"]=scores
        for level in ("放松","正常","中等","偏高"):
            for i,t in enumerate(items[:-1]):
                if t.startswith(level+" ") and re.fullmatch(r"\d+%",items[i+1]):
                    fields[level+"占比"]=items[i+1]
    elif key=="情绪":
        legend={"愉悦","平静","不愉悦"}
        if not legend<=set(items) and not named_empty and not any("情绪" in t for t in head):
            raise Paused("情绪图尚未就绪。")
        # The three chart legend labels by themselves are never measurements.
        readings=[t for t in head if t not in legend] if legend<=set(head) else head
        emotions=list(dict.fromkeys(t for t in readings if not empty_text(t) and
                    not ERROR.search(t) and not LOADING.search(t) and
                    re.search(r"愉悦|平静",t)))
        if emotions:fields["页面情绪"]=emotions
        for i,t in enumerate(items[:-1]):
            if t in ("愉悦","平静","不愉悦") and re.fullmatch(r"\d+%",items[i+1]):
                fields[t+"占比"]=items[i+1]
    if error or (not fields and not missing and any(empty_text(t) for t in chart)):
        state,reason="读取失败","页面报错" if error else "其他项目的空值提示"
        fields={}
    elif fields:
        state,reason="有记录","读取到指标"
    elif loading:
        state="空值待确认" if empty and key in OPTIONAL_SIGNALS else "读取失败"
        reason="空值同时显示加载中" if empty else "页面仍在加载"
    elif missing:
        state,reason="确认无数据","页面明确提示无数据"
    elif empty:
        state,reason="空值待确认","仅显示占位符"
    else:
        state,reason="读取失败","未识别到指标或无数据提示"
    record={"日期":str(day),"项目":key,"来源":"华为运动健康 · "+PAGES[key]+"日视图",
            "读取状态":state,"判定依据":reason,"指标":fields,"页面文本":items}
    return record


def read_signal(d,view,day,key):
    """Do not close a date on a single placeholder or a loading/error screen."""
    last=None
    for attempt in range(3):
        try:
            result=parse(view,day,key)
        except Paused:
            if attempt==2:raise
            last=None
        else:
            state=result["读取状态"]
            if state in ("有记录","确认无数据"):return view,result
            if state=="空值待确认" and result["判定依据"]=="仅显示占位符":
                if last=="仅显示占位符":
                    result.update(读取状态="确认无数据",判定依据="日期及分项一致，页面连续两次稳定显示空值")
                    return view,result
            if attempt==2:
                if state=="空值待确认" and last!=result["判定依据"]:
                    result.update(读取状态="读取失败",判定依据="页面状态尚未稳定")
                return view,result
            last=result["判定依据"]
        time.sleep(.75)
        view=d.view(True)


def directory(root,day,key):
    return root/str(day.year)/"日常记录"/"健康监测"/key


def latest(root,day,key):
    folder=directory(root,day,key)
    if folder.is_symlink():raise ValueError("健康监测路径无效")
    path=max(folder.glob(f"{day}*.json"),key=lambda p:p.stat().st_mtime_ns,default=None)
    if path is None:return None
    if path.is_symlink():raise ValueError("健康监测原件路径无效")
    obj=js(path)
    if obj.get("日期")!=str(day) or obj.get("项目")!=key:raise ValueError("健康监测日期或项目不符")
    return obj


def persist(root,day,key,obj):
    old=latest(root,day,key)
    if old and old.get("指标") and not obj.get("指标"):return
    if old and all(old.get(k)==v for k,v in obj.items()):return
    payload={**obj,"读取时间":datetime.now(TZ).isoformat(timespec="seconds")}
    write_record(root,(directory(root,day,key)/f"{day}.json").relative_to(root),payload)


def choose(d,view,title,day):
    page=section(view,title)
    if matches(page,day):return view
    controls=header(page)
    if not controls:raise Paused(title+"未找到日期控件。")
    calendar=d.input("click",*center(controls[0][0]))
    for _ in range(5+(d.today-day).days//14):
        require(calendar,title,"半年")
        cell=calendar_cell(calendar,day)
        if cell:
            return d.input("click",*cell,delay=1.1,full=True)
        months=[(int(m[1]),int(m[2])) for b,s in calendar if (m:=MONTH.fullmatch(s))]
        if not months:raise Paused(title+"日历加载失败。")
        start,stop=(935,1840) if months[0]>=(day.year,day.month) else (1840,935)
        calendar=d.input("swipe",600,start,600,stop,1150)
    raise Paused(title+"找不到所选日期。")


def open_card(d,home,title):
    for _ in range(6):
        d.check_today(home)
        if title=="步数":
            buttons=[(b,s) for b,s in home if re.fullmatch(r"[\d,]+\s*/\s*[\d,]+ 步",s)
                     and 250<center(b)[1]<1040]
        else:
            buttons=[(b,s) for b,s in home if s==title and 330<center(b)[1]<2380]
        if len(buttons)==1:
            view=d.input("click",*center(buttons[0][0]),delay=1.2,full=True)
            section(view,title)
            return view
        if title=="步数":break
        home=d.input("swipe",600,2170,600,1100,1260)
    raise Paused("未找到"+title+"卡片，已保留进度。")


def collect(d,home,root,days):
    """Daily calendar pages. Never treat the latest value on a home tile as history."""
    from 步数 import parse_day
    pending=set()
    for title,keys in (("步数",("步数",)),("心脏健康",("心率","心率变异性")),
                       ("情绪健康",("压力","情绪")),("血氧饱和度",("血氧饱和度",))):
        tasks={k:[day for day in days if d.plan.should_read(day,k)] for k in keys}
        if not any(tasks.values()):continue
        d.progress("正在核对"+title+"…")
        if title=="步数" or not any(t==title and 330<center(b)[1]<2380 for b,t in home):
            home=d.top(home)
        view=open_card(d,home,title)
        for key,dates in tasks.items():
            if not dates:continue
            if key in TABS:
                part=section(view,title)
                buttons=[b for b,s in part if s==TABS[key] and 900<center(b)[1]<2420]
                if len(buttons)!=1:raise Paused("无法确认"+key+"图表入口。")
                view=d.input("click",*center(buttons[0]),delay=1.1,full=True)
            for day in dates:
                d.progress(f"正在核对 {day} 的{key}…")
                view=choose(d,view,title,day)
                if key=="步数":
                    for attempt in range(3):
                        try:
                            obj=parse_day(view,day)
                            texts=obj["页面文本"]
                            ok=obj["步数"] is not None or (any(empty_text(t,"步数") for t in texts)
                                and not any(ERROR.search(t) or LOADING.search(t) for t in texts))
                            if ok or attempt==2:break
                        except Paused:
                            if attempt==2:raise
                        time.sleep(.75)
                        view=d.view(True)
                    state="有记录" if obj["步数"] is not None else "确认无数据" if ok else "读取失败"
                    obj["读取状态"]=state
                    folder=root/str(day.year)/"日常记录"/"步数"
                    path=max(folder.glob(f"{day}*.json"),key=lambda p:p.stat().st_mtime_ns,default=None)
                    if not path or js(path)["页面文本"]!=obj["页面文本"]:
                        obj["读取时间"]=datetime.now(TZ).isoformat(timespec="seconds")
                        write_record(root,f"{day.year}/日常记录/步数/{day}.json",obj)
                else:
                    view,obj=read_signal(d,view,day,key)
                    persist(root,day,key,obj)
                    state=obj["读取状态"]
                d.plan.outcome(day,key,state)
                if not d.plan.verified(day,key):pending.add(day)
        home=d.input("keyEvent","Back")
        d.check_today(home)
    return home,pending
