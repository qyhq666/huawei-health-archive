"""Read exact visible step dates and totals, no interpolation from month charts."""
from device import DAY, MONTH, Paused, require, center, calendar_cell, exclusive, Device
from library import ROOT, TZ, js, write_record
from datetime import date,datetime,timedelta
from threading import Event
import re, time,os


def parse_day(view,day):
    start=next((i for i,(b,t) in enumerate(view) if t=="步数" and 120<center(b)[1]<290),None)
    if start is None:
        raise Paused("不是步数日视图。")
    part=[]
    for b,s in view[start:]:
        if s.startswith("什么是") or s in ("今日","运动记录","洞察","为你推荐"):
            break
        if s.strip() and len(s)<140:
            part.append(s)
    m=next((m for s in part if (m:=DAY.fullmatch(s))),None)
    if not m or (int(m[1] or day.year),int(m[2]),int(m[3]),m[4].replace("天","日"))!=(day.year,day.month,day.day,"一二三四五六日"[day.weekday()]):
        raise Paused("步数页日期不符。")
    total=next((m[1] for s in part if (m:=re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+),?\s*步",s))),None)
    return {"日期":str(day),"步数":int(total.replace(",","")) if total else None,
            "来源":"运动健康步数日视图","页面文本":part}


def collect_steps(d, first, last, root=ROOT):
    view=d.view(True)
    for n in range((last-first).days+1):
        day=last-timedelta(days=n)
        if n:
            require(view,"步数","年","日","半年")
            control=next((b for b,s in view if DAY.fullmatch(s) and 500<center(b)[1]<670),None)
            if not control: raise Paused("未见日历入口。")
            view=d.input("click",*center(control),delay=.56)
            for _ in range(5):
                require(view,"步数","年","半年")
                cell=calendar_cell(view,day)
                if cell:break
                if not any(MONTH.fullmatch(t) for b,t in view):raise Paused("无法确认日历。")
                view=d.input("swipe",600,935,600,1840,1150,delay=.65)
            if not cell:raise Paused("无可验证的步数日期。")
            view=d.input("click",*cell,full=True,delay=.77)
        obj=parse_day(view,day)
        path=f"{day.year}/日常记录/步数/{day}.json"
        if not (root/path).exists() or js(root/path)["页面文本"]!=obj["页面文本"]:
            obj["读取时间"]=datetime.now(TZ).isoformat(timespec="seconds")
            write_record(root,path,obj)
        d.progress(f"已核对步数日历 {day}")
    return view

if __name__=="__main__":
    os.umask(0o077)
    with exclusive():
        d=Device(Event(),lambda x:print(x,flush=True))
        collect_steps(d,date(2026,12,1),date(2026,12,29))
