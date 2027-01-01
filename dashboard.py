"""Today overview, annual clickable heatmap and workout filter panel."""
from collections import Counter
from datetime import date, datetime, timedelta
from statistics import fmean
import re
from gi.repository import Gtk, GLib, Pango, Gdk
from library import ROOT,TZ,js
from charts import BLUE, VIOLET, AMBER, CORAL, TEAL, Series, Rings, Heatmap, Motif, SplitBar
from score import HEAT_COLORS,HEAT_LABELS,heat_count,heat_values,read_year
import weekly
import health_notes as health
from sports_data import sport_color, groups, km, monthly, is_fitness, sport_card, FITNESS_FIELDS, RUN_GREEN

def font_css(size):
    return (f"window, dialog, entry, treeview, textview, menu, button, combobox, notebook, "
            f"#metric-block label, #report-bar, #summary, #segment, #total, #period "
            f"{{font-size:{size}px;}} "
            f"#metric-block label#metric-title, #total {{font-size:{size+2}px;font-weight:bold;}} "
            f"#brand,#dashboard-title {{font-size:{size+6}px;font-weight:800;}} "
            f"#tip,#tagline,#meta {{font-size:{size-2}px;}} ")

def safe(s):
    return GLib.markup_escape_text(str(s))

def bold(s,tone=BLUE,scale="large"):
    return f'<span foreground="{tone}" weight="bold" size="{scale}">{safe(s)}</span>'

def enriched(s,tone):
    out=[]
    last=0
    for m in re.finditer(r"[+-]?\d+(?:[.,:：/年\-]\d+)*(?:%|％|小时|分钟|公斤|厘米|千卡|公里|次/分钟|次|天|晚|步|米|分|岁|日|月)?",s):
        out.extend((safe(s[last:m.start()]),bold(m[0],tone,"medium")))
        last=m.end()
    out.append(safe(s[last:]))
    return "".join(out)

def title_tone(name):
    if "睡眠" in name: return VIOLET
    if "体重" in name: return AMBER
    if "心率" in name or "摄入" in name: return CORAL
    if "建议" in name or "快照" in name: return TEAL
    return BLUE

def label(s,name=None,markup=False):
    w=Gtk.Label(xalign=0,yalign=.5)
    if markup: w.set_markup(str(s))
    else: w.set_text(str(s))
    w.set_line_wrap(True)
    w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    w.set_max_width_chars(58)
    if name:w.set_name(name)
    return w

def put(box,w,stretch=False):
    box.pack_start(w,stretch,stretch,0)
    return w

def row(spacing=12,equal=False):
    return Gtk.Box(spacing=spacing,homogeneous=equal)

def col(name="card",spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=spacing,name=name)

def link(s,action):
    b=Gtk.Button(label=s,name="link",valign=Gtk.Align.CENTER)
    b.connect("clicked",lambda *_:action())
    return b

def fmt_minutes(n):
    return f"{int(n)//60} 小时 {int(n)%60} 分" if n>=60 else f"{int(n)} 分钟"

def daylabel(day):
    return day.strftime("%m 月 %d 日")+"  星期"+"一二三四五六日"[day.weekday()]

def chart_card(parent,title,big,caption,series,name="card"):
    body=put(parent,col(name),True)
    put(body,label(title,"card-title"))
    put(body,label(big,markup=True))
    if series:
        put(body,series,True)
    put(body,label(caption,"meta"))
    return body


class Dashboard(Gtk.ScrolledWindow):
    def __init__(self,host):
        super().__init__()
        self.host=host
        self.selected=None
        self.display_day=None
        self.follow_today=True
        self.heat_mode="score"
        scrolling(self)
        self.box=col("archive-content",14)
        self.box.set_vexpand(True)
        self.add(self.box)

    def go(self,day):
        now=datetime.now(TZ).date()
        if day>now or day<date(2026,1,1):
            return
        self.selected=day
        self.follow_today=day==now
        if self.host.year.get_active_id()!=str(day.year):
            if not self.host.year.set_active_id(str(day.year)):
                self.host.year.prepend(str(day.year),f"{day.year} 年")
                self.host.year.set_active_id(str(day.year))
        else:
            self.render(day.year)
        self.host.tabs.set_current_page(self.host.tabs.page_num(self))
        self.get_vadjustment().set_value(0)
        self.host.status.set_text("当前日期   "+str(day)+"      ·      F11 全屏")

    def open_report(self,day):
        reports=self.host.reports
        reports.locked=True
        reports.kind="day"
        reports.modes["day"].set_active(True)
        reports.locked=False
        reports.set_day(day)
        self.host.tabs.set_current_page(self.host.tabs.page_num(reports))

    def render(self,year):
        for c in self.box.get_children():
            c.destroy()
        now=datetime.now(TZ).date()
        if self.selected and self.selected.year==year and not self.follow_today:
            d=self.selected
        else:
            d=now if now.year==year else (date(year,12,31) if year<now.year else date(year,1,1))
            self.selected=d
            self.follow_today=d==now
        self.display_day=d
        rows,notes,values,target=read_year(ROOT,year,now)
        current=rows.get(d,{})
        heading=put(self.box,row())
        lead=put(heading,col("dash",2),True)
        prefix="今日" if d==now else f"{year} 年"
        put(lead,label(f"{prefix}    {daylabel(d)}","dashboard-title"))
        profile=day_profile(ROOT,d) if d<=now else "新年度的健康记录将在开始同步后显示。"
        if d.year==2026:profile+="    ·    试用档案"
        put(lead,label(enriched(profile,BLUE),"meta",True))
        prev=put(heading,link("‹ 前一天",lambda:self.go(d-timedelta(days=1))))
        prev.set_sensitive(date(2026,1,1)<d<=now)
        nxt=put(heading,link("后一天 ›",lambda:self.go(d+timedelta(days=1))))
        nxt.set_sensitive(d<now)
        if d!=now:
            put(heading,link("回到今天",lambda:self.go(datetime.now(TZ).date())))
        bp=put(heading,link("记血压",lambda:self.host.reports.edit_pressure(d)))
        bp.set_sensitive(d<=now)
        edit=put(heading,link("三餐与状态",self.edit))
        edit.set_sensitive(d<=now)
        put(heading,link("查看当天报告  ›",lambda:self.open_report(d)))
        if d>now:
            preview=put(self.box,row(14,True),True)
            for name,theme,title,tone,desc in (
                ("card-blue","swim","训练回顾",BLUE,"同步后按运动项目对比时长、距离和消耗"),
                ("card-violet","sleep","睡眠与状态",VIOLET,"查看睡眠分期、夜间时长和状态自评"),
                ("card-peach","weight","体重与饮食",AMBER,"按测量日期统计体重，摄入热量可手动补记")):
                illustration(put(preview,col(name),True),theme,title,tone,desc)
        else:
            day_panels(self.box,self.host,d,now,current,notes.get(d,{}),values.get(d,(None,[])))
        bottom=put(self.box,col("card",11))
        line=put(bottom,row(16))
        put(line,label(f"{year} 年","card-title"))
        tabs=put(line,row(6))
        tabs.set_name("heat-tabs")
        self.heat_buttons={}
        for mode,title in HEAT_LABELS.items():
            btn=Gtk.RadioButton.new_with_label_from_widget(self.heat_buttons.get("score"),title)
            btn.set_mode(False)
            btn.set_name("heat-"+mode)
            self.heat_buttons[mode]=put(tabs,btn)
        self.heat_buttons[self.heat_mode].set_active(True)
        self.heat_summary=put(line,label(""),True)
        self.heat_summary.set_xalign(1)
        self.heat_data={k:heat_values(k,rows,values) for k in HEAT_LABELS}
        self.heat=put(bottom,Heatmap(year,self.heat_data[self.heat_mode],d,self.go,self.heat_mode))
        foot=put(bottom,row(14))
        self.heat_hint=put(foot,label("","meta"),True)
        self.heat_hint.set_max_width_chars(92)
        self.heat_legend=put(foot,label("","meta"))
        goal_label=f"优先使用当天锻炼目标，缺少时参考当年最近读取的 {target} 分钟目标。" if target else "未读取锻炼目标时，运动项不参与评分。"
        note=goal_label+"运动目标完成度（上限 100）、睡眠评分、自评换算分取已有项目的平均值。缺项不扣分。当天分数会变化，仅用于习惯回顾。"
        self.heat_help=put(line,link("评分说明",lambda:score_info(self.host,note)))
        self.heat_help.set_no_show_all(True)
        for key,btn in self.heat_buttons.items():
            btn.connect("toggled",self.choose_heat,key)
        self.choose_heat(self.heat_buttons[self.heat_mode],self.heat_mode)
        self.box.show_all()

    def choose_heat(self,button,mode):
        if not button.get_active() or self.heat_buttons.get(mode) is not button:
            return
        self.heat_mode=mode
        data=self.heat_data[mode]
        self.heat.set_metric(mode,data)
        accent={"score":"#137556","sleep":VIOLET,"steps":AMBER,"sport":BLUE}[mode]
        title={"score":"已评分","sleep":"有睡眠评分","steps":"满 1 万步","sport":"有运动记录"}[mode]
        prefix=""
        if mode=="steps":
            logged=sum(v is not None for v in data.values())
            prefix=f"已记录 {logged} 天   ·   "
        self.heat_summary.set_markup(prefix+title+"  "+bold(heat_count(mode,data),accent,"large")+" 天")
        description={
            "score":"灰色为暂无评分",
            "sleep":"紫色越深，睡眠评分越高",
            "steps":"满 10,000 步才上色，步数越多橙色越深",
            "sport":"有运动记录的日期标蓝，悬停查看项目",
        }[mode]
        self.heat_hint.set_text(description+"   ·   点击日期查看当天   ·   空框为未来日期")
        colors=" ".join(bold("■",c,"large") for c in HEAT_COLORS[mode])
        legend={"score":"低  "+colors+"  高","sleep":"低  "+colors+"  高",
                "steps":"1 万  "+colors+"  2 万及以上","sport":colors+"  有运动"}[mode]
        self.heat_legend.set_markup(legend)
        self.heat_help.set_visible(mode=="score")
        if mode=="score":
            self.heat_help.get_child().show()

    def edit(self):
        self.host.reports.kind="day"
        self.host.reports.modes["day"].set_active(True)
        self.host.reports.set_day(self.display_day)
        self.host.reports.edit_day()
        self.host.refresh()


class Sports(Gtk.Box):
    def __init__(self,host,table):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=10,name="dash")
        self.host=host
        self.set_border_width(14)
        tools=put(self,row())
        put(tools,label("运动记录","dashboard-title"),True)
        self.filter=put(tools,Gtk.ComboBoxText())
        self.filter.connect("changed",self.show_rows)
        put(tools,link("分析选中运动  ›",self.analyze))
        self.top=put(self,row(12,True))
        self.view=table.get_child()
        scrolling(table,True)
        self.top.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        self.top.connect("scroll-event",lambda w,e:wheel(table,e))
        self.split=put(self,Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL),True)
        self.split.pack1(table,True,True)
        self.side=Gtk.ScrolledWindow()
        scrolling(self.side)
        self.inspector=col("dash",12)
        self.side.add(self.inspector)
        self.split.pack2(self.side,True,True)
        self.split.connect("size-allocate",self.fit)
        self.view.get_selection().connect("changed",self.select)
        self.view.get_column(3).set_title("距离 / 次数 / 热量")
        self.view.get_column(4).set_title("配速 / 其他指标")
        self.view.get_column(4).set_visible(False)
        self.view.get_column(3).set_expand(True)
        def sport_cell(column,cell,model,it,data):
            cell.set_property("foreground",sport_color(model[it][1]))
        for column in self.view.get_columns()[1:]:
            column.set_cell_data_func(column.get_cells()[0],sport_cell,None)
        self.active=None
        self.by_key={}
        self.rows=[]
        self.loading=False

    def fit(self,paned,a):
        if a.width>100 and getattr(self,"last_width",0)!=a.width:
            self.last_width=a.width
            wide=a.width>=1650
            self.view.get_column(4).set_visible(wide)
            self.view.get_column(3).set_expand(not wide)
            paned.set_position(int(a.width*(.56 if a.width<1550 else .51)))

    def load(self,rows):
        self.rows=rows
        year=self.host.year.get_active_id()
        path=ROOT/year/"核对结果"/"每日索引.json"
        try:
            index=js(path) if path.exists() else []
            self.by_key={(s["时间"][:16].replace("T"," "),s["项目"],str(timedelta(seconds=s["时长_秒"]))):s
                         for day in index for s in day.get("已存运动",[])}
        except (KeyError,TypeError,OSError,ValueError):
            self.by_key={}
        active=self.filter.get_active_text()
        self.loading=True
        self.filter.remove_all()
        items=["全部运动"]+sorted(set(x[1] for x in rows))
        for key in items:
            self.filter.append_text(key)
        self.filter.set_active(items.index(active) if active in items else 0)
        self.loading=False
        self.show_rows()

    def show_rows(self,*_):
        if self.loading:
            return
        key=self.filter.get_active_text()
        items=[r for r in self.rows if key=="全部运动" or r[1]==key]
        model=self.view.get_model()
        model.clear()
        sessions=[]
        for entry in items:
            model.append(list(map(str,entry)))
            detail=self.by_key.get(tuple(entry[:3]))
            if detail is None:
                h,m,s=map(int,entry[2].split(":"))
                detail={"时间":entry[0],"项目":entry[1],"时长_秒":h*3600+m*60+s}
                if match:=re.fullmatch(r"([\d,]+) 米",entry[3]):
                    detail["距离_米"]=int(match[1].replace(",",""))
            sessions.append(detail)
        if items:
            self.view.get_selection().select_path(0)
        for w in self.top.get_children():
            w.destroy()
        summary=groups(sessions)
        known=[dist for _,_,dist,_ in summary if dist is not None]
        single=summary[0][0] if len(summary)==1 else None
        info=put(self.top,col(sport_card(single) if single else "card-blue",6),True)
        head=put(info,row())
        put(head,label(f"运动项目 · {len(summary)} 种","card-title"),True)
        if known:put(head,label(bold(km(sum(known)),sport_color(single) if single else BLUE,"medium"),markup=True))
        scroller=put(info,Gtk.ScrolledWindow(),True)
        scrolling(scroller)
        scroller.set_min_content_height(110)
        stack=col("data-block",5)
        scroller.add(stack)
        for name,n,dist,covered in summary:
            tone=sport_color(name)
            line=put(stack,row(8))
            put(line,label(bold("●  "+name,tone,"medium"),markup=True),True)
            put(line,label(str(n)+" 次","meta"))
            amount=km(dist) if dist is not None else "无距离"
            if dist is None and is_fitness(name):
                seconds=sum(rec["时长_秒"] for rec in sessions if rec["项目"]==name)
                amount=f"{seconds/3600:.1f} 小时" if seconds>=3600 else f"{round(seconds/60)} 分钟"
            put(line,label(bold(amount,tone,"medium"),markup=True))
            line.set_tooltip_text(f"{name}  ·  {n} 次中有 {covered} 次记录了距离")
        if not items:put(stack,label("本年暂无运动记录","meta"))
        self.month_charts=[]
        year=int(self.host.year.get_active_id())
        today=datetime.now(TZ).date()
        for key,title,unit,tone in (("count","各月次数","次",BLUE),("hours","各月时长","小时",TEAL)):
            if single:tone=sport_color(single)
            series=monthly(sessions,key)
            values=[(str(i),sum(g.values()) if g or (year,i)<=(today.year,today.month) else None)
                    for i,g in enumerate(series,1)]
            month=put(self.top,col(),True)
            head=put(month,row())
            put(head,label(title+" · "+unit,"card-title"),True)
            total=len(items) if key=="count" else sum(r["时长_秒"] for r in sessions)/3600
            text=f"{total} 次" if key=="count" else f"{total:.1f} 小时"
            put(head,label(bold(text,tone),markup=True))
            chart=put(month,Series(values,tone,unit=unit,height=158,segments=series,monthly=True),True)
            self.month_charts.append(chart)
        if not items:self.select(self.view.get_selection())
        self.top.show_all()

    def select(self,selection):
        model,it=selection.get_selected()
        for child in self.inspector.get_children():child.destroy()
        self.active=None
        if it is None:
            put(self.inspector,label("选择一条运动记录，查看训练详情","meta"))
        else:
            values=tuple(model[it])
            self.active=values[:3]
            self.view.set_name("running-selection" if sport_color(values[1])==RUN_GREEN else "sport-selection")
            workout_panel(self.inspector,values,self.by_key.get(self.active,{}),self.analyze)
        self.inspector.show_all()
        self.side.get_vadjustment().set_value(0)

    def analyze(self):
        model,it=self.view.get_selection().get_selected()
        if it is not None:
            self.host.reports.select_workout(model[it][0],model[it][1])



def day_profile(root,d):
    files=sorted(root.glob("????/日常记录/基本资料_????-??-??.json"))
    if not files:return "个人档案"
    matches=[path for path in files if path.stem[-10:]<=str(d)]
    z=js(matches[-1] if matches else files[0]).get("资料",{})
    fields=[]
    if z.get("性别") in ("男","女"):fields.append(z["性别"])
    birth=re.fullmatch(r"(\d{4})年(\d+)月(\d+)日",z.get("出生日期",""))
    if birth:
        y,m,day=map(int,birth.groups())
        fields.append(str(d.year-y-((d.month,d.day)<(m,day)))+" 岁")
    if z.get("身高"):fields.append("身高 "+z["身高"])
    return "    ·    ".join(fields) or "个人档案"


def illustration(parent,theme,title,color,caption=""):
    pair=put(parent,row(12),True)
    detail=put(pair,col("data-block",6),True)
    put(detail,label(bold(title,color),markup=True))
    if caption:put(detail,label(caption,"meta"))
    detail.set_valign(Gtk.Align.CENTER)
    icon=put(pair,Motif(theme))
    def resize_icon(_w,a):
        size=min(166,max(64,int(a.width*.17)))
        if icon.get_size_request()[0]!=int(1.56*size):
            GLib.idle_add(resize_after_layout,size)
    def resize_after_layout(size):
        if icon.get_parent() is not None:icon.set_size_request(int(1.56*size),size)
        return False
    pair.connect("size-allocate",resize_icon)
    return detail


def sport_theme(events):
    if not events:return "rest"
    name=events[0].get("项目","")
    if is_fitness(name):return "gym"
    if "跑" in name or "马拉松" in name:return "running"
    return "swim" if "泳" in name else "bike" if "骑" in name else "run"


def training_card(body,events,day,now,host,fields):
    total=sum(r.get("时长_秒",0) for r in events)
    if not events:
        mins=fields.get("锻炼时长_分钟")
        goal=fields.get("目标锻炼时长_分钟")
        headline="今天暂无运动记录" if day==now else "当天暂无运动记录"
        desc="同步手表后可查看训练详情" if day==now else "档案里没有这一天的训练"
        if mins is not None and goal:
            desc=f"零散活动也会计入锻炼时长"
        illustration(body,"rest",headline,BLUE,desc)
        if mins is not None and goal:
            progress_line(body,"锻炼目标",mins,goal,"分钟",BLUE)
        return
    tone=sport_color(events[0]["项目"]) if len({e["项目"] for e in events})==1 else BLUE
    head=illustration(body,sport_theme(events),f"{len(events)} 次  ·  {fmt_minutes(total/60)}",tone)
    kcal=[weekly._energy(r) for r in events]
    if kcal and all(x is not None for x in kcal):
        put(head,label("运动总消耗   "+bold(f"{sum(kcal):,.0f} 千卡",tone),markup=True))
    for event in events:
        b=put(body,row(8))
        s=event["时间"][11:16]+"   "+event["项目"]
        extras=[]
        if event.get("距离_米") is not None:extras.append(f"{event['距离_米']:,} 米")
        if event.get("跳绳次数") is not None:extras.append(f"{event['跳绳次数']} 次")
        if is_fitness(event["项目"]):
            measures=weekly._metrics(event)
            for field in ("组数","训练组数","重复次数","负重"):
                if isinstance(measures.get(field),str):extras.append(measures[field])
        if len(events)>1:extras.append(fmt_minutes(event["时长_秒"]/60))
        tone=sport_color(event["项目"])
        put(b,label(bold(s,tone,"medium")+"    "+bold(" · ".join(extras),tone,"medium"),markup=True),True)
        put(b,link("分析  ›",lambda r=event:host.reports.select_workout(r["时间"][:16],r["项目"])))


def sleep_card(parent,sl):
    body=put(parent,col("card-violet",9),True)
    put(body,label("夜间睡眠" if sl.get("夜间睡眠_分钟") else "睡眠","card-title"))
    night=sl.get("夜间睡眠_分钟")
    total=sl.get("总时长_分钟")
    value=fmt_minutes(night) if night else ("小睡 "+fmt_minutes(total) if total else "未显示时长")
    if sl.get("评分") is not None:value+=f"  ·  {sl['评分']} 分"
    clocks="  –  ".join(x for x in [sl.get("页面入睡时刻"),sl.get("页面醒来时刻")] if x)
    illustration(body,"sleep",value,VIOLET,clocks)
    phase=[(sl.get(k+"_分钟"),color) for k,color in zip(("深睡","浅睡","快速眼动"),("#7651C6","#B392EA","#68AECF"))]
    if all(v is not None for v,c in phase):
        put(body,SplitBar(phase))
        desc="   ".join(bold(name+" "+str(v),tone,"medium") for (v,c),name,tone in zip(phase,["深睡","浅睡","眼动"],["#6540BB","#8542A6","#246A98"]))
        put(body,label(desc+" 分钟",markup=True))
    if sl.get("睡眠心率范围_次每分钟"):
        hr=sl["睡眠心率范围_次每分钟"]
        rate=" – ".join(map(str,hr)) if isinstance(hr,list) else str(hr)
        put(body,label(enriched("睡眠心率  "+rate+" 次/分钟",VIOLET),markup=True))


def weight_card(parent,weights):
    body=put(parent,col("card-peach",9),True)
    put(body,label("体重记录","card-title"))
    if not weights:
        illustration(body,"weight","当天暂无称重",AMBER,"仅显示当天的测量值")
        return
    kg=weights[-1]["体重_公斤"]
    illustration(body,"weight",f"{kg:.2f} 公斤",AMBER,weights[-1]["测量时间"][11:16]+" 测量")
    metrics=weights[-1].get("体成分",{})
    if metrics:
        from body_scale import format_value
        fields=[(k,metrics[k]) for k in ("脂肪率","骨骼肌量") if k in metrics]
        put(body,label("     ".join(k+"  "+bold(format_value(k,v),TEAL,"medium")
                                   for k,v in fields),markup=True))
    if len(weights)>1:
        put(body,Series([(s["测量时间"][11:16],s["体重_公斤"]) for s in weights],AMBER,"line","公斤",88))
        put(body,label("当日均重  "+bold(f"{fmean(s['体重_公斤'] for s in weights):.2f} 公斤",AMBER,"medium"),markup=True))


def journal_card(parent,note,performance):
    body=put(parent,col("card-mint",9),True)
    put(body,label("饮食与状态","card-title"))
    intake=note.get("摄入_千卡")
    mood=note.get("状态_1至5")
    summary=illustration(body,"food",f"{intake:,} 千卡" if intake is not None else "摄入待补记",TEAL)
    meals=note.get("三餐与加餐_千卡",{})
    if any(v is not None for v in meals.values()):
        parts=[k+" "+(str(meals[k]) if meals.get(k) is not None else "—") for k in health.MEALS
               if k!="加餐" or meals.get(k) is not None]
        put(body,label("   ·   ".join(parts)+" 千卡","meta"))
        if intake is None:
            put(body,label(f"已记小计 {sum(x for x in meals.values() if x is not None):,} 千卡，三餐未填齐","meta"))
    put(summary,label("状态自评   "+bold(f"{mood} / 5" if mood else "待补记",TEAL,"medium"),markup=True))
    score,parts=performance
    if score is not None:
        put(body,SplitBar([(score,"#2AA692"),(100-score,"#D1E8E2")]))
        put(body,label("表现  "+bold(f"{score} 分",TEAL,"medium")+"     "+safe(" · ".join(f"{k} {v:.0f}" for k,v in parts)),markup=True))
    else:put(body,label("表现分待补充","meta"))


def score_info(host,description):
    dialog=Gtk.MessageDialog(transient_for=host,modal=True,buttons=Gtk.ButtonsType.CLOSE,
                             text="每日表现怎么算？")
    dialog.format_secondary_text(description)
    dialog.run()
    dialog.destroy()


def progress_line(parent,name,value,goal,unit,tone):
    line=put(parent,row(10))
    put(line,label(name),True)
    suffix=(f" / {goal:,}" if goal else "")+" "+unit
    put(line,label(bold(f"{value:,}",tone)+safe(suffix),markup=True))
    if goal:
        put(parent,SplitBar([(min(value,goal),tone),(max(0,goal-value),"#E3EAF4")],height=9))


def day_panels(parent,host,d,now,current,note,performance):
    snap=current.get("日间活动快照") or {}
    fields=snap.get("指标",{})
    steps=weekly.step_value(current,fields)
    first=put(parent,row(16,True),True)
    activity=put(first,col(),True)
    line=put(activity,row())
    put(line,label("活动记录" if fields else "当日表现","card-title"),True)
    if snap.get("读取时间"):
        put(line,label("更新于 "+snap["读取时间"][11:16],"meta"))
    ringline=put(activity,row(20),True)
    measures=[("活动热量_千卡","活动热量","千卡",CORAL),("锻炼时长_分钟","锻炼时长","分钟",AMBER),
              ("活动小时数","活动小时","小时",TEAL)]
    value,parts=performance
    if fields:
        put(ringline,Rings([(fields.get(k),fields.get("目标"+k)) for k,*_ in measures]),True)
    elif value is not None:
        put(ringline,Rings([(value,100)],score=value),True)
    else:
        put(ringline,Motif("rest",114,105),True)
    nums=put(ringline,col("dash-values",5),True)
    nums.set_valign(Gtk.Align.CENTER)
    if fields:
        for k,name,unit,tone in measures:
            if fields.get(k) is not None:
                progress_line(nums,name,fields[k],fields.get("目标"+k),unit,tone)
    elif parts:
        for name,val in parts:
            progress_line(nums,name+"分",round(val),100,"分",{"睡眠":VIOLET,"自评":TEAL}.get(name,BLUE))
    else:
        put(nums,label("没有足够的评分数据","card-title"))
    if steps is not None:
        progress_line(nums,"步数",steps,fields.get("目标步数"),"步",BLUE)
    if not fields:
        put(nums,label("当天未采集活动三环","meta"))
    event_names={r["项目"] for r in current.get("已存运动",[])}
    right=put(first,col(sport_card(next(iter(event_names))) if len(event_names)==1 else "card-blue"),True)
    top=put(right,row())
    put(top,label("今日运动" if d==now else "当日运动","card-title"),True)
    put(top,link("全部运动  ›",lambda:host.tabs.set_current_page(1)))
    training_card(right,current.get("已存运动",[]),d,now,host,fields)
    second=put(parent,row(16,True),True)
    sleep_card(second,current.get("睡眠") or {})
    weight_card(second,sorted(current.get("已存称重",[]),key=lambda r:r["测量时间"]))
    journal_card(second,note,performance)
    vitals=current.get("健康监测",{})
    try:bp=health.readings(ROOT,d.year,d)
    except (ValueError,KeyError,OSError,TypeError):bp=None
    if d.year>=2027 or vitals or bp or bp is None:
        tiles=put(parent,row(14,True),True)
        def card(title,style):
            pane=put(tiles,col(style,7),True)
            put(pane,label(title,"card-title"))
            return pane
        def data(key):return vitals.get(key,{}).get("指标",{})
        def metric(pane,title,value,tone):
            put(pane,label(safe(title)+"  "+bold(value,tone,"medium"),markup=True))
        def span(key,code,unit):
            values=data(key)
            if "最低"+code in values and "最高"+code in values:
                return f'{values["最低"+code]}–{values["最高"+code]} {unit}'
            return vitals.get(key,{}).get("读取状态","未读取")
        heart=card("心脏健康","card-rose")
        metric(heart,"心率",span("心率","心率","次/分"),CORAL)
        if "静息心率" in data("心率"):metric(heart,"静息",str(data("心率")["静息心率"])+" 次/分",CORAL)
        hrv=data("心率变异性").get("HRV_毫秒")
        hrv_data=data("心率变异性")
        hrv_text=vitals.get("心率变异性",{}).get("读取状态","未读取")
        if hrv is not None:hrv_text=f"{hrv:g} 毫秒"
        if "最低HRV" in hrv_data and "最高HRV" in hrv_data:
            hrv_text=f'{hrv_data["最低HRV"]:g}–{hrv_data["最高HRV"]:g} 毫秒'
        metric(heart,"HRV",hrv_text,CORAL)
        emotion=card("情绪健康","card-violet")
        metric(emotion,"压力范围",span("压力","压力",""),VIOLET)
        pressure_shares="  ".join(k[:-2]+" "+str(v) for k,v in data("压力").items() if k.endswith("占比"))
        if pressure_shares:put(emotion,label(pressure_shares,"meta"))
        mood=data("情绪")
        metric(emotion,"情绪","、".join(mood.get("页面情绪",[])) or vitals.get("情绪",{}).get("读取状态","未读取"),VIOLET)
        shares="  ".join(k[:-2]+" "+str(v) for k,v in mood.items() if k.endswith("占比"))
        if shares:put(emotion,label(shares,"meta"))
        oxygen=card("血氧饱和度","card-blue")
        metric(oxygen,"范围",span("血氧饱和度","血氧","%"),BLUE)
        if (avg:=data("血氧饱和度").get("平均血氧")) is not None:
            metric(oxygen,"平均",f"{avg:g} %",BLUE)
        panel=card("血压","card-mint")
        if bp:
            for item in bp:metric(panel,item["测量时间"][11:16],health.pressure_label(item),TEAL)
        else:put(panel,label("当天未记录" if bp is not None else "无法读取，请检查档案","meta"))
        put(panel,link("记录与历史  ›",lambda:host.reports.edit_pressure(d)))


def wheel(scroll,event):
    """Keep vertical wheel events inside the content viewport, also above drawings."""
    if event.state & (Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK):
        return False
    adj=scroll.get_vadjustment()
    if adj.get_upper()<=adj.get_page_size():
        return False
    if event.direction==Gdk.ScrollDirection.SMOOTH:
        ok,dx,dy=event.get_scroll_deltas()
        if not ok or not dy or abs(dx)>abs(dy):
            return False
        delta=dy*max(32,min(80,adj.get_page_size()*.075))
    elif event.direction in (Gdk.ScrollDirection.UP,Gdk.ScrollDirection.DOWN):
        sign=1 if event.direction==Gdk.ScrollDirection.DOWN else -1
        delta=sign*max(64,min(160,adj.get_page_size()*.14))
    else:
        return False
    adj.set_value(adj.get_value()+delta)
    return True


def scrolling(scroll,table=False):
    scroll.set_shadow_type(Gtk.ShadowType.NONE)
    scroll.set_policy(Gtk.PolicyType.AUTOMATIC if table else Gtk.PolicyType.NEVER,
                      Gtk.PolicyType.AUTOMATIC)
    scroll.set_overlay_scrolling(False)
    scroll.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
    scroll.connect("scroll-event",wheel)


def workout_panel(parent,values,rec,analyze):
    stamp,name,duration,amount,extra=values
    metrics=weekly._metrics(rec)
    def pretty(v):
        return "、".join(map(str,v)) if isinstance(v,list) else str(v)
    hero=put(parent,col(sport_card(name),10))
    top=put(hero,row())
    put(top,label(stamp,"meta"),True)
    put(top,link("完整分析  ›",analyze))
    head=illustration(hero,sport_theme([{"项目":name}]),name,sport_color(name))
    put(head,label(bold(duration,sport_color(name))+("   "+bold(amount,sport_color(name)) if amount!="—" else ""),markup=True))
    if extra and extra!="—" and not metrics.get("平均配速"):
        put(head,label(extra,"meta"))
    energy=weekly._energy(rec)
    if energy is not None or metrics.get("平均心率"):
        tiles=put(parent,row(10,True))
        if energy is not None:
            box=put(tiles,col("card-peach"),True)
            put(box,label("运动总消耗","card-title"))
            put(box,label(bold(f"{energy:,.0f} 千卡",AMBER),markup=True))
            if metrics.get("活动热量"):
                put(box,label("其中活动热量  "+pretty(metrics["活动热量"]),"meta"))
        if metrics.get("平均心率"):
            box=put(tiles,col("card-rose"),True)
            put(box,label("平均心率","card-title"))
            put(box,label(bold(pretty(metrics["平均心率"]),CORAL),markup=True))
            if metrics.get("最大心率"):
                put(box,label("最高  "+pretty(metrics["最大心率"]),"meta"))
    skip={"运动时间","总消耗热量"}
    if metrics.get("平均心率"):skip.update(("平均心率","最大心率"))
    if energy is not None:skip.add("活动热量")
    preferred=["平均配速","最快配速","主泳姿","泳池长度","趟数","划水次数","平均划水频率",
               "平均SWOLF","最佳 SWOLF","平均步频","最大步频","平均步幅","步数","累计爬升","累计下降"]
    keys=[k for k in dict.fromkeys(list(FITNESS_FIELDS)+preferred+list(metrics)) if k not in skip and metrics.get(k) is not None]
    if keys:
        panel=put(parent,col("card",10))
        put(panel,label("专项指标","card-title"))
        for n in range(0,len(keys),2):
            pair=put(panel,row(16,True))
            for key in keys[n:n+2]:
                entry=put(pair,col("data-block",3),True)
                put(entry,label(key,"meta"))
                put(entry,label(bold(pretty(metrics[key]),TEAL if key not in ("平均配速","最快配速") else sport_color(name),"medium"),markup=True))
            if n+2<len(keys):put(panel,Gtk.Separator())
    elif not metrics:
        put(parent,label("当前只有列表摘要，未采集到专项指标。","meta"))
