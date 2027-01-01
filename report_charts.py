"""Native charts for local day, week, month and workout reports."""
from datetime import datetime
from statistics import fmean
from gi.repository import Gtk
from library import TZ
from score import read_year
from dashboard import (BLUE, TEAL, VIOLET, CORAL, AMBER, Series, SplitBar, Motif,
                       col, row, put, label, bold, safe, enriched, link, day_panels,
                       illustration, sport_theme, fmt_minutes)
from report_data import (period_data, points_for, values, comparison, sleep_summary,
                         weight_change, session_pace)
import weekly
from charts import Composition
from sports_data import sport_color, parts, groups as sport_groups, km, sport_card, FITNESS_FIELDS


def trend(parent, points, key, title, headline, caption, tone, style, unit, theme, kind="bars"):
    card=put(parent,col(style,9),True)
    header=put(card,row())
    put(header,label(title,"card-title"),True)
    nums=values(points,key)
    if not nums:
        illustration(card,theme,"暂无记录",tone,caption)
        return card
    put(header,label(f"{len(nums)} / {len(points)} 天","meta"))
    put(card,label(bold(headline,tone,"x-large"),markup=True))
    segments=[parts(p["sessions"],key) for p in points] if key in ("energy","minutes") else None
    plot=put(card,Series(points_for(points,key),tone,kind,unit,174,segments=segments,
                         interpolate=key in ("sleep","weight","fat","muscle","fat_mass")),True)
    if any(v is not None for v in plot.estimates):caption+="  ·  虚线为估算"
    plot.link_days([p["day"] for p in points],parent.jump)
    if key=="minutes":
        classes=sport_groups(s for p in points for s in p["sessions"])
        legend="    ".join(bold("● "+name+" "+str(n)+" 次",sport_color(name),"medium")
                            for name,n,_,_ in classes)
        put(card,label(legend,"meta",True))
    else:
        put(card,label(enriched(caption,tone),"meta",True))
    return card


def avg(nums,unit,digits=0):
    return f"日均 {fmean(nums):,.{digits}f} {unit}" if nums else ""


def period_charts(report,root):
    doc=report.doc
    data=period_data(root,doc)
    stats=doc["agent_data"]["本期"]
    prior=doc["agent_data"]["参照期"]
    first=put(report.body,row(14,True),True)
    first.jump=lambda day:report.host.dashboard.go(day)
    mins=values(data,"minutes")
    steps=values(data,"steps")
    sleep=values(data,"sleep")
    count=stats["已存运动次数"]
    training=fmt_minutes(round(sum(mins))) if mins else ""
    sports={s["项目"] for p in data for s in p["sessions"]}
    single=next(iter(sports)) if len(sports)==1 else None
    trend(first,data,"minutes","运动时长 · 分钟",training,"同步后查看训练时长",
          sport_color(single) if single else BLUE,sport_card(single) if single else "card-blue","分钟","run")
    quality=stats.get("睡眠平均评分")
    night=f"有记录 {len(sleep)} 晚"
    if quality is not None: night+=f"    平均评分 {quality:.0f} 分"
    trend(first,data,"sleep","夜间睡眠 · 小时","平均 "+sleep_summary(data),night if sleep else "等待睡眠记录",
          VIOLET,"card-violet","小时","sleep")
    step_note=f"最高 {max(steps):,} 步" if steps else "仅统计有步数的日期"
    trend(first,data,"steps","日常步数",avg(steps,"步"),step_note,TEAL,"card-mint","步","run")
    second=put(report.body,row(14,True),True)
    second.jump=first.jump
    weights=values(data,"weight")
    trend(second,data,"weight","体重 · 每日均值",avg(weights,"公斤",2),weight_change(data) if weights else "等待体重秤测量",
          AMBER,"card-peach","公斤","weight","line")
    kcals=values(data,"energy")
    kcal_caption=f"运动 {count} 次    有消耗值 {stats['含总消耗次数']} 次" if kcals else "等待单次消耗数据"
    trend(second,data,"energy","运动消耗",f"已记录 {sum(kcals):,.0f} 千卡",kcal_caption,
          CORAL,"card-rose","千卡","run")
    scores=values(data,"score")
    trend(second,data,"score","每日表现",avg(scores,"分"),"缺少的项目不扣分" if scores else "等待运动、睡眠评分或自评",
          TEAL,"card","分","rest","line")
    if any(values(data,k) for k in ("fat","muscle","fat_mass")):
        body=put(report.body,row(14,True),True)
        body.jump=first.jump
        for key,title,unit,tone,style in [
                ("fat","脂肪率","%",AMBER,"card-peach"),
                ("muscle","骨骼肌量","公斤",TEAL,"card-mint"),
                ("fat_mass","脂肪量","公斤",VIOLET,"card-violet")]:
            vals=values(data,key)
            hint=("设备估计值 · 按测量日统计" if len(vals)>1 else
                  "仅 1 天有记录，暂不判断变化" if vals else "本期未读取到此项")
            trend(body,data,key,title,avg(vals,unit,2),hint,tone,style,unit,"weight","line")
    if any(values(data,k) for k in ("resting","oxygen","stress")):
        health=put(report.body,row(14,True),True)
        health.jump=first.jump
        for key,title,unit,tone,style in (
            ("resting","静息心率","次/分",CORAL,"card-rose"),
            ("oxygen","平均血氧","%",BLUE,"card-blue"),
            ("stress","每日最高压力","",VIOLET,"card-violet")):
            nums=values(data,key)
            trend(health,data,key,title,avg(nums,unit,1),"仅统计有记录的日期" if nums else "等待设备记录",
                  tone,style,unit,"rest","line")
    distributions(report,stats,data)
    third=put(report.body,row(14,True),True)
    third.jump=first.jump
    intake=values(data,"intake")
    mood=values(data,"mood")
    trend(third,data,"intake","饮食摄入",avg(intake,"千卡"),"只统计已填写的日期" if intake else "补记全天饮食后可查看",
          TEAL,"card-mint","千卡","food")
    trend(third,data,"mood","自评状态",avg(mood,"分",1),"每天自评 1 – 5 分",VIOLET,"card-violet","分","rest","line")
    compare=put(third,col("card",14),True)
    section=next((s["title"] for s in doc["sections"] if s["title"].startswith("与")),"同期对比")
    put(compare,label(section,"card-title"))
    pairs=list(comparison(stats,prior))
    if not pairs:
        illustration(compare,"rest","暂时无法对比",BLUE,"两个时段都需要有记录")
    for title,change in pairs:
        line=put(compare,row(),True)
        put(line,label(title),True)
        put(line,label(bold(change.replace("较参照期 ","").replace("与参照期",""),VIOLET if "睡眠" in title else BLUE),markup=True))
    if pairs:put(compare,label("只比较两期都有记录的项目","meta"))


def duration_label(seconds):
    if seconds is None: return "未记录"
    return weekly._time(round(seconds))


def session_charts(report):
    stats=next(iter(report.doc["agent_data"].values()))
    rec=report.rec
    metrics=weekly._metrics(rec)
    first=put(report.body,row(14,True),True)
    tone=sport_color(rec["项目"])
    hero=put(first,col(sport_card(rec["项目"]),12),True)
    put(hero,label("训练概览","card-title"))
    pace=session_pace(stats)
    info=illustration(hero,sport_theme([rec]),rec["项目"],sport_color(rec["项目"]),pace and "按总时长折算")
    if pace:
        put(info,label(bold(pace,tone),markup=True))
    elif stats.get("总消耗_千卡") is not None:
        put(info,label(bold(f"{stats['总消耗_千卡']:,.0f} 千卡",tone),markup=True))
    put(hero,label(f"同项目对比样本  {stats['用于比较的同类次数']} 次","meta"))
    def paired(key,title,unit,tone,style,scale=1):
        current=stats.get(key)
        if current is None:return
        past=stats.get("此前同类中位数_"+key)
        card=put(first,col(style,10),True)
        put(card,label(title,"card-title"))
        big=duration_label(current) if key=="时长_秒" else f"{current:,g} {unit}"
        put(card,label(bold(big,tone,"x-large"),markup=True))
        entries=[("本次",current/scale)]
        if past is not None:entries.append(("同类中位数",past/scale))
        put(card,Series(entries,tone,unit=unit,height=152),True)
        desc="暂无同类历史" if past is None else f"与此前中位数相差  {(current-past)/scale:+,.1f} {unit}"
        put(card,label(enriched(desc,tone),"meta",True))
    paired("时长_秒","训练时长 · 分钟","分钟",tone,sport_card(rec["项目"]),60)
    if stats.get("距离_米") is not None:
        paired("距离_米","运动距离","米",TEAL,"card-mint")
    elif stats.get("跳绳次数") is not None:
        paired("跳绳次数","跳绳次数","次",TEAL,"card-mint")
    second=put(report.body,row(14,True),True)
    for title,tone,style,unit,measures,tip in [
        ("运动心率",CORAL,"card-rose","次/分钟",[("平均","平均心率_次每分钟"),("最高","最大心率_次每分钟")],"本次训练的已存心率"),
        ("消耗热量",AMBER,"card-peach","千卡",[("总消耗","总消耗_千卡"),("活动","活动热量_千卡")],"活动热量已包含在总消耗中")]:
        entries=[(name,stats[k]) for name,k in measures if stats.get(k) is not None]
        if not entries:continue
        card=put(second,col(style),True)
        put(card,label(title,"card-title"))
        put(card,label(bold(f"{entries[0][0]} {entries[0][1]:,.0f} {unit}",tone,"x-large"),markup=True))
        put(card,Series(entries,tone,unit=unit,height=138),True)
        put(card,label(tip,"meta"))
    keys=FITNESS_FIELDS+("主泳姿","趟数","平均SWOLF","划水次数","平均划水频率","平均步频","平均步幅","平均配速","最快配速","平均速度","累计爬升","步数")
    entries=[(k,metrics[k]) for k in keys if metrics.get(k) is not None]
    if entries:
        card=put(second,col("card"),True)
        put(card,label("专项数据","card-title"))
        for k,v in entries[:5]:
            pair=put(card,row(8),True)
            put(pair,label(k),True)
            value="、".join(map(str,v)) if isinstance(v,list) else str(v)
            put(pair,label(bold(value,BLUE),markup=True))
    if not second.get_children():
        second.destroy()


def draw_report(report,root):
    doc=report.doc
    heading=put(report.body,row(12))
    put(heading,label(doc["period"],"dashboard-title"),True)
    if report.kind in ("week","month") and doc.get("through"):
        put(heading,label("点击图表查看当天","meta"))
    if report.kind=="week":
        clipped=doc["start"]=="2027-01-01" and doc["end"]<"2027-01-07"
        put(heading,label("正式记录起始周" if clipped else ("近 7 天" if report.rolling else "自然周"),"card-title"))
        put(heading,link("切换到自然周" if report.rolling else "切换到近 7 天",report.toggle_week))
    if not doc.get("through"):
        card=put(report.body,col("card-blue"),True)
        illustration(card,"rest","这个时段尚未开始",BLUE,"开始记录后，这里会显示你的图表。")
        return
    if report.kind=="day":
        today=datetime.now(TZ).date()
        d=report.anchor
        rows,notes,scores,_=read_year(root,d.year,today)
        day_panels(report.body,report.host,d,today,rows.get(d,{}),notes.get(d,{}),scores.get(d,(None,[])))
    elif report.kind=="session":
        session_charts(report)
    else:
        period_charts(report,root)
    tip=next((s["body"].splitlines()[0] for s in doc["sections"] if s["title"] in ("下一步建议","复盘建议") and s["body"]),"")
    if tip:
        block=put(report.body,col("card",4))
        summary=put(block,row(18))
        put(summary,label(bold("回顾建议",TEAL,"medium"),markup=True))
        text=put(summary,label(enriched(tip,TEAL),markup=True),True)
        text.set_max_width_chars(102)



def breakdown(parent,title,items,center,caption,palette):
    card=put(parent,col("card"),True)
    put(card,label(title,"card-title"))
    body=put(card,row(14),True)
    total=sum(v for name,v,desc in items)
    parts=[(v,tone) for (_,v,_),tone in zip(items,palette)]
    put(body,Composition(parts,center,caption),True)
    legend=put(body,col("data-block",7),True)
    for (name,v,desc),tone in zip(items,palette):
        line=put(legend,row(),True)
        put(line,label(bold("●",tone,"medium")+"  "+safe(name),markup=True),True)
        put(line,label(bold(desc,tone,"medium"),markup=True))
        line.set_tooltip_text(f"{name}    {v/total:.1%}")


def distributions(report,stats,data):
    pairs=put(report.body,row(14,True),True)
    groups=sport_groups(s for p in data for s in p["sessions"])
    if groups:
        items=[(name,n,f"{n} 次   "+(km(dist) if dist is not None else "无距离")+
                (f"（{covered} 次有距离）" if 0<covered<n else "")) for name,n,dist,covered in groups]
        breakdown(pairs,"训练构成 · 次数与里程",items,str(sum(n for _,n,_,_ in groups)),"运动次数",
                  [sport_color(name) for name,_,_,_ in groups])
    count=stats["分期时长齐全天数"]
    if count:
        items=[]
        for name in ("深睡","浅睡","快速眼动"):
            v=stats["平均"+name+"_分钟"]
            items.append((name,v,f"{v:.0f} 分钟"))
        if sum(n for _,n,_ in items):
            breakdown(pairs,"睡眠分期 · 每晚均值",items,str(count),"完整夜晚",
                      [VIOLET,"#9368C7","#267EAD"])
    clock=stats["入睡时刻中位数_距零点分钟"]
    if clock is not None:
        card=put(pairs,col("card-violet"),True)
        put(card,label("入睡规律","card-title"))
        head=illustration(card,"sleep",f"{clock//60:02d}:{clock%60:02d}",VIOLET,
                          f"{stats['入睡时间记录晚数']} 晚的入睡时刻中位数")
        variation=stats["入睡时间偏差中位数_分钟"]
        item=put(card,label("典型偏差   "+bold(f"{variation} 分钟",VIOLET),markup=True))
        item.set_tooltip_text("每晚入睡时间与中位时刻相差多少分钟，再取这些差值的中位数。")
    if not pairs.get_children():pairs.destroy()
