"""Interactive sleep and weigh-in timelines. Missing nights are not zeroes."""
from datetime import date, datetime, timedelta
from library import TZ
from statistics import fmean
import math
import cairo
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, Gdk, GLib
from charts import VIOLET, AMBER, MUTED, BLUE, TEAL, CORAL, draw_text, color, estimates, draw_gaps
from dashboard import row,col,put,label,bold,link,scrolling,wheel
from 核对 import minutes
from body_scale import UNITS, format_value
SCALE_COL={k:i for i,k in enumerate(UNITS,3)}

SLEEP = {"夜间睡眠":3,"总睡眠":2,"睡眠评分":4,"深睡":7,"浅睡":8,"快速眼动":9,"清醒次数":11}


def weighings(rows,metric):
    """Keep a slot for every scale reading, including two in the same minute."""
    col=1 if metric=="体重" else SCALE_COL[metric]
    for row in sorted(rows):
        weight=float(row[1])
        if not math.isfinite(weight) or weight<=0:continue
        value=None
        if len(row)>col and row[col] not in ("—","",None):
            v=float(row[col])
            if math.isfinite(v) and v>=0:value=v
        yield row[0],value


def samples(rows,metric):
    if metric=="体重" or metric in SCALE_COL:
        return [(stamp,v) for stamp,v in weighings(rows,metric) if v is not None]
    data={}
    for r in rows:
        raw=r[SLEEP[metric]]
        if metric in ("睡眠评分","清醒次数"):
            value=int(raw) if raw.isdecimal() else None
        else:
            value=minutes(raw) if not (metric=="夜间睡眠" and r[1]=="仅小睡") else None
        data[date.fromisoformat(r[0])]=value
    if not data:return []
    start=min(data)
    return [(str(d),data.get(d)) for i in range((max(data)-start).days+1)
            if (d:=start+timedelta(days=i))]


def calendar_slots(points):
    """Insert display-only dates between weigh-ins. Retain every original timestamp."""
    result=[]
    previous=None
    for stamp,value in points:
        day=date.fromisoformat(stamp[:10])
        if previous is not None:
            result.extend((str(previous+timedelta(days=n)),None)
                          for n in range(1,(day-previous).days))
        result.append((stamp,value))
        previous=day
    return result


def reading(value,estimate,metric):
    if value is not None or estimate is None:return measure(value,metric)
    return "估算 "+measure(estimate,metric)


def measure(v,metric,compact=False):
    if v is None:return "未记录"
    if metric in UNITS:return format_value(metric,v,compact)
    if metric=="体重":return f"{v:.2f}"+("" if compact else " 公斤")
    if metric in ("睡眠评分","清醒次数"):
        return f"{v:.1f}".removesuffix(".0")+("" if compact else " 分" if metric=="睡眠评分" else " 次")
    h,m=divmod(round(v),60)
    return f"{h}:{m:02}" if compact else f"{h} 小时 {m:02} 分"


class Timeline(Gtk.DrawingArea):
    def __init__(self,select):
        super().__init__()
        self.select=select
        self.data=[]
        self.metric=""
        self.layers={}
        self.fitted=[]
        self.layer_fitted={}
        self.bounds=None
        self.layer_bounds={}
        self.hover=self.selected=None
        self.set_size_request(200,182)
        self.set_hexpand(True)
        self.set_has_tooltip(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.POINTER_MOTION_MASK|Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("draw",self.paint)
        self.connect("query-tooltip",self.tooltip)
        self.connect("button-press-event",self.pressed)
        self.connect("motion-notify-event",self.move)
        self.connect("leave-notify-event",self.leave)
        self.connect("realize",lambda w:w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(),"pointer")))

    def update(self,items,metric,tone,fitted=None):
        self.data,self.metric,self.tone=items,metric,tone
        self.fitted=fitted if fitted is not None else estimates([v for _,v in items])
        self.hover=self.selected=None
        self.get_accessible().set_name(metric+"趋势，点击数据点定位下方记录")
        self.queue_draw()

    def geometry(self):
        w,h=self.get_allocated_width(),self.get_allocated_height()
        font=min(28,max(15,round(w/77)))
        left=font*5.7
        return w,h,font,left,(w-left-2.1*font)/max(1,len(self.data)-1)

    def index(self,x):
        if not self.data:return None
        w,h,font,left,dx=self.geometry()
        return min(len(self.data)-1,max(0,round((x-left)/max(.00001,dx))))

    def move(self,w,event):
        idx=self.index(event.x)
        if self.hover!=idx:
            self.hover=idx
            self.queue_draw()
        return False

    def leave(self,*_):
        self.hover=None
        self.queue_draw()
        return False

    def tooltip(self,w,x,y,keyboard,tip):
        idx=self.index(x)
        if idx is None:return False
        stamp,value=self.data[idx]
        lines=[stamp,self.metric+"  "+reading(value,self.fitted[idx],self.metric)]
        for key,(tone,series) in self.layers.items():
            lines.append(key+"  "+reading(series[idx],self.layer_fitted[key][idx],key))
        if value is not None:lines.append("点击定位到下方明细")
        elif self.fitted[idx] is not None:lines.append("仅供查看趋势，不计入统计")
        tip.set_text("\n".join(lines))
        return True

    def pressed(self,w,event):
        i=self.index(event.x)
        if event.button!=1 or i is None or self.data[i][1] is None:return False
        self.select(self.data[i])
        return True

    def paint(self,w,cr):
        width,height,font,left,step=self.geometry()
        raw=[v for key,v in self.data]
        vals=[v for v in raw if v is not None]
        if not vals:vals=[v for v in self.fitted if v is not None]
        if not vals and self.layers and self.bounds and any(
                any(v is not None for v in series) or any(v is not None for v in self.layer_fitted[key])
                for key,(_,series) in self.layers.items()):
            vals=list(self.bounds)
        if not vals:
            draw_text(cr,"这段时间没有可用的"+self.metric+"记录",width/2,height/2,font,MUTED,False,.5)
            return
        low,high=self.bounds or (min(vals),max(vals))
        minimum={"体重":.2,"睡眠评分":2,"清醒次数":1}.get(self.metric,12)
        if self.metric in UNITS:
            minimum={"公斤":.2,"%":.5,"岁":1,"级":1,"分":1,"千卡/日":20}.get(UNITS[self.metric],.3)
        pad=max((high-low)*.15,minimum)
        lo=max(0,low-pad)
        hi=high+pad
        top=font*1.55
        base=height-font*1.7
        n=len(self.data)
        def x(i):return left+i*step if n>1 else width/2
        def y(v):return base-(v-lo)/(hi-lo)*(base-top)
        for i in range(4):
            v=lo+(hi-lo)*i/3
            cr.set_line_width(1)
            color(cr,"#DCE3F1")
            cr.move_to(left-font*.48,y(v))
            cr.line_to(width-4,y(v))
            cr.stroke()
            val=measure(v,self.metric,True)
            if self.metric in ("清醒次数","睡眠评分"):val=f"{v:.1f}".removesuffix(".0")
            if self.layers:val=("较低","","","较高")[i]
            draw_text(cr,val,left-font*1.85,y(v),font*.86,MUTED,False,1)
        focus=self.hover if self.hover is not None else self.selected
        if focus is not None and focus<n:
            color(cr,self.tone,.30)
            cr.set_line_width(2)
            cr.move_to(x(focus),top)
            cr.line_to(x(focus),base)
            cr.stroke()
        # Horizontal end tangents keep every curve segment within its observations.
        points=[(x(i),y(v)) if v is not None else None for i,(_,v) in enumerate(self.data)]
        runs=[]
        for i,p in enumerate(points):
            if p is not None:
                if not i or points[i-1] is None:runs.append([])
                runs[-1].append(p)
        for run in runs:
            if len(run)<2:continue
            cr.move_to(*run[0])
            for (x0,y0),(x1,y1) in zip(run,run[1:]):
                mid=(x0+x1)*.5
                cr.curve_to(mid,y0,mid,y1,x1,y1)
            path=cr.copy_path()
            cr.line_to(run[-1][0],base)
            cr.line_to(run[0][0],base)
            cr.close_path()
            grad=cairo.LinearGradient(0,top,0,base)
            rgb=tuple(int(self.tone[k:k+2],16)/255 for k in (1,3,5))
            grad.add_color_stop_rgba(0,*rgb,.22)
            grad.add_color_stop_rgba(1,*rgb,.015)
            cr.set_source(grad)
            cr.fill()
            cr.append_path(path)
            color(cr,self.tone,.88)
            cr.set_line_width(max(2.5,font*.15))
            cr.stroke()
        draw_gaps(cr,x,y,raw,self.fitted,self.tone,max(2,font*.124))
        for key,(tone,series) in self.layers.items():
            actual=[value for value in series if value is not None]
            if not actual:actual=[v for v in self.layer_fitted[key] if v is not None]
            if not actual:continue
            floor,ceiling=self.layer_bounds.get(key,(min(actual),max(actual)))
            pad=max(.15*(ceiling-floor),.01)
            def height_of(v):
                return base-(v-floor+pad)/(ceiling-floor+2*pad)*(base-top)
            draw_gaps(cr,x,height_of,series,self.layer_fitted[key],tone,max(2,font*.11))
            previous=None
            cr.set_line_width(max(2.2,font*.12))
            for i,v in enumerate(series):
                if v is None:
                    previous=None
                    continue
                px,py=x(i),height_of(v)
                color(cr,tone,.87)
                if previous:
                    mx=(previous[0]+px)/2
                    cr.move_to(*previous)
                    cr.curve_to(mx,previous[1],mx,py,px,py)
                    cr.stroke()
                cr.arc(px,py,font*(.3 if i==focus else .17) if step>font else 1.8,0,math.tau)
                cr.fill()
                previous=(px,py)
        many_years=self.data[0][0][:4]!=self.data[-1][0][:4]
        spacing=math.ceil(font*(5.4 if many_years else 3.8)/max(.00001,step))
        idxs=[]
        priority=[focus,n-1,0]+[i for i,(_,v) in enumerate(self.data) if v in (low,high)]
        for i in priority+list(range(n)):
            if i is not None and i<n and points[i] and all(abs(i-j)>=spacing for j in idxs):
                idxs.append(i)
        for i,(stamp,v) in enumerate(self.data):
            if i==n-1 or (i%spacing==0 and n-1-i>=spacing):
                tick=stamp[2:10] if many_years else stamp[5:10]
                draw_text(cr,tick.replace("-","/"),min(x(i),width-font*2.1),height-font*.60,font*.86,MUTED,False,.5)
            if v is None:
                if (i==focus or n==1) and self.fitted[i] is not None:
                    text="估算 "+measure(self.fitted[i],self.metric,True)
                    tx=max(left+font*1.6,min(x(i),width-font*3.3))
                    draw_text(cr,text,tx,y(self.fitted[i])-font*.99,font*.9,MUTED,True,.5)
                continue
            radius=font*.24 if (width-left)/max(1,len(vals))>=font else max(1.8,font*.115)
            if i==focus:
                radius=font*.34
                color(cr,self.tone,.16)
                cr.arc(x(i),y(v),radius*2.1,0,math.tau)
                cr.fill()
            color(cr,self.tone)
            cr.arc(x(i),y(v),radius,0,math.tau)
            cr.fill()
            if radius>=3:
                color(cr,"#FFFFFF")
                cr.arc(x(i),y(v),radius*.47,0,math.tau)
                cr.fill()
            if i in idxs and (not self.layers or i==focus):
                below=(i>0 and i<n-1 and points[i-1] and points[i+1] and
                       y(v)>max(points[i-1][1],points[i+1][1]) and base-y(v)>font*1.35)
                draw_text(cr,measure(v,self.metric,True),x(i),y(v)+font*(.96 if below else -1.02),font,self.tone,True,.5)


class TrendTab(Gtk.Box):
    def __init__(self,table,weight=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=12,name="dash")
        self.set_border_width(14)
        self.weight=weight
        self.rows=[]
        self.all_points=[]
        self.view=table.get_child()
        self.tone=AMBER if weight else VIOLET
        head=put(self,row())
        put(head,label("体重与体成分" if weight else "睡眠趋势","dashboard-title"),True)
        self.fields=put(head,Gtk.ComboBoxText())
        for key in (["体重",*UNITS] if weight else SLEEP):self.fields.append_text(key)
        self.fields.set_active(0)
        self.fields.connect("changed",self.reset)
        self.prev=put(head,link("‹ 上一段",lambda:self.shift(-1)))
        self.period=put(head,Gtk.ComboBoxText())
        for count in ([10,30,0] if weight else [7,14,30,0]):
            self.period.append(str(count),f"{count} "+("次测量" if weight else "天") if count else "全年")
        if weight:self.period.append("all","全部历史")
        self.period.set_active_id("all" if weight else "14")
        self.period.connect("changed",self.reset)
        self.next=put(head,link("下一段 ›",lambda:self.shift(1)))
        put(head,link("最新",self.reset))
        card=put(self,col("card",7))
        self.summary=put(card,row(16))
        self.plot=put(card,Timeline(self.select),True)
        self.sliding=False
        self.length=1
        self.end=0
        controls=put(card,row(12))
        self.sliders={}
        for title,hint in (("缩放","向右放大，显示更少的测量点"),("平移","拖动查看前后记录，保持缩放比例")):
            put(controls,label(title,"meta"))
            slider=put(controls,Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,1,2,1),True)
            slider.set_draw_value(False)
            slider.set_digits(0)
            slider.set_tooltip_text(hint)
            slider.set_size_request(95,-1)
            slider.get_accessible().set_name(title)
            slider.connect("value-changed",self.slide,title)
            self.sliders[title]=slider
        self.window_size=put(controls,label("","meta"))
        self.caption=put(card,label("","meta"))
        card.add_events(Gdk.EventMask.SCROLL_MASK|Gdk.EventMask.SMOOTH_SCROLL_MASK)
        card.connect("scroll-event",lambda w,e:wheel(table,e))
        scrolling(table,True)
        if weight:
            self.history=[]
            self.loaded_scope=None
            self.details=Gtk.ScrolledWindow()
            scrolling(self.details)
            self.detail_box=col("card",10)
            self.details.add(self.detail_box)
            self.detail_head=put(self.detail_box,label("","card-title"))
            self.grid=put(self.detail_box,Gtk.Grid(column_spacing=8,row_spacing=8,column_homogeneous=True))
            self.tiles={}
            self.checks={}
            self.changing=False
            self.legend=put(card,label("","meta"))
            self.legend.set_no_show_all(True)
            for i,key in enumerate(["体重",*UNITS,"身体类型"]):
                tone=(AMBER,VIOLET,TEAL,"#D03F74","#1D5CA4",BLUE,"#067B9C","#99520E",
                      "#A52A56","#557323",CORAL,"#735125","#5543B2","#077D49","#AE405C",BLUE)[i]
                tile=row(4)
                if key!="身体类型":
                    check=put(tile,Gtk.CheckButton())
                    check.set_tooltip_text("叠加显示"+key+"曲线")
                    self.checks[key]=check
                    check.connect("toggled",self.overlay)
                btn=put(tile,Gtk.Button(),True)
                box=col("tile",2)
                btn.add(box)
                put(box,label(key,"meta"))
                amount=put(box,label("",markup=True))
                self.tiles[key]=(btn,amount,tone)
                if key!="身体类型":
                    btn.connect("clicked",lambda _,idx=i:self.fields.set_active(idx))
                    btn.set_tooltip_text("切换主曲线为"+key)
                else:btn.set_tooltip_text("设备原始分类，仅作记录")
                self.grid.attach(tile,i%3,i//3,1,1)
            split=put(self,Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL),True)
            split.pack1(table,True,True)
            split.pack2(self.details,True,True)
            split.connect("size-allocate",self.fit)
        else:
            put(self,table,True)
        self.view.get_selection().connect("changed",self.highlight,True)
        self.connect("size-allocate",self.resize)

    def resize(self,w,a):
        wanted=max(166,min(445,round(a.height*.315)))
        if wanted!=self.plot.get_size_request()[1]:
            GLib.idle_add(self.plot.set_size_request,200,wanted)

    def fit(self,paned,a):
        if a.width>100 and getattr(self,"last_width",0)!=a.width:
            self.last_width=a.width
            paned.set_position(int(a.width*.46))

    def load(self,rows,history=None):
        today=str(datetime.now(TZ).date())
        self.rows=[r for r in rows if r[0][:10]<=today]
        self.history=[r for r in history if r[0][:10]<=today] if history is not None else self.rows
        self.loaded_scope=None
        self.reset()

    def show_detail(self,record):
        if record is None:
            self.detail_head.set_text("选择一次称重查看完整数据")
        else:
            n=sum(record[i]!="—" for i in SCALE_COL.values())
            self.detail_head.set_text(record[0]+(f"   ·   {n} 项体成分" if n else "   ·   仅体重"))
        for i,(key,(btn,amount,tone)) in enumerate(self.tiles.items()):
            val="—"
            if record is not None:
                if key=="身体类型":
                    val=record[-1] if len(record)>3+len(UNITS) else "—"
                elif (raw:=record[SCALE_COL.get(key,1)])!="—":
                    val=measure(float(raw),key)
            amount.set_markup(bold(val,tone if val!="—" else MUTED,"medium"))
            btn.set_name("metric-active" if key==self.metric else "metric-tile")


    def overlay(self,*_):
        if not self.weight or self.changing:return
        rows=self.history if self.loaded_scope else self.rows
        layers={}
        self.plot.layer_bounds={}
        self.plot.layer_fitted={}
        for name,check in self.checks.items():
            if name!=self.metric and check.get_active():
                if name not in self.layer_cache:
                    values=[v for _,v in calendar_slots(weighings(rows,name))]
                    actual=[v for v in values if v is not None]
                    bounds=(min(actual),max(actual)) if actual else None
                    self.layer_cache[name]=(values,estimates(values),bounds)
                values,fitted,bounds=self.layer_cache[name]
                layers[name]=(self.tiles[name][2],values[self.start:self.end])
                self.plot.layer_fitted[name]=fitted[self.start:self.end]
                if bounds:self.plot.layer_bounds[name]=bounds
        self.plot.layers=layers
        parts=[bold("● "+self.metric,self.tone,"medium")]
        for key,(tone,vals) in layers.items():
            suffix="" if any(x is not None for x in vals) else (
                "（本段仅估算）" if any(x is not None for x in self.plot.layer_fitted[key]) else "（本段无值）")
            parts.append(bold("● "+key+suffix,tone,"medium"))
        self.legend.set_markup("    ".join(parts)+"     各项独立缩放，悬停查看数值")
        self.legend.set_max_width_chars(120)
        self.legend.set_visible(bool(layers))
        self.plot.queue_draw()
        self.explain_plot()

    def reset(self,*_):
        previous=getattr(self,"metric",None)
        self.metric=self.fields.get_active_text()
        if self.weight:
            self.tone=self.tiles[self.metric][2]
            self.changing=True
            for name,check in self.checks.items():
                if name==self.metric:check.set_active(True)
                elif name==previous:check.set_active(False)
                check.set_sensitive(name!=self.metric)
            self.changing=False
            for i,c in enumerate(self.view.get_columns()):
                c.set_visible(i in (0,1,SCALE_COL.get(self.metric,3)))
            history=self.period.get_active_id()=="all"
            if self.loaded_scope!=history:
                self.loaded_scope=history
                model=self.view.get_model()
                model.clear()
                for rec in (self.history if history else self.rows):model.append(list(map(str,rec)))
                if len(model):self.view.get_selection().select_path(0)
        source=self.history if self.weight and self.loaded_scope else self.rows
        if self.weight:
            self.layer_cache={}
            points=calendar_slots(weighings(source,self.metric))
            self.all_points=points if any(v is not None for _,v in points) else []
        else:
            self.all_points=samples(source,self.metric)
        self.fitted=estimates([v for _,v in self.all_points])
        self.end=len(self.all_points)
        n=(0 if self.period.get_active_id()=="all" else int(self.period.get_active_id()))
        self.length=max(1,min(self.end,n or self.end))
        self.page_size=n if self.weight else 0
        if self.page_size:
            self.positions=[i for i,(_,v) in enumerate(self.all_points) if v is not None]
            self.length=max(1,self.end-(self.positions[-n] if len(self.positions)>=n else 0))
        vals=[v for stamp,v in self.all_points if v is not None]
        self.plot.bounds=(min(vals),max(vals)) if vals else None
        self.draw_range()

    def slide(self,slider,title):
        if self.sliding or not self.all_points:return
        self.page_size=0  # A manual zoom or pan switches to a fixed-width display window.
        position=round(slider.get_value())
        if title=="缩放":
            n=len(self.all_points)
            length=max(1,n-position+1)
            center=(self.start+self.end)/2
            self.end=n if self.end==n else min(n,max(length,round(center+length/2)))
            self.length=length
        else:
            self.end=position-1+self.length
        self.draw_range()

    def sync_sliders(self):
        n=len(self.all_points)
        self.sliding=True
        try:
            for name,value,upper in (("缩放",n-self.length+1,n),("平移",self.start+1,n-self.length+1)):
                slider=self.sliders[name]
                slider.set_range(1,max(2,upper))
                slider.set_increments(1,max(1,upper//12))
                slider.set_value(max(1,value))
                slider.set_sensitive(upper>1)
            if n and self.weight:
                stamps=self.all_points[self.start:self.end]
                label_text=stamps[0][0][5:10]+" 至 "+stamps[-1][0][5:10]
            else:label_text=f"{self.start+1}–{self.end} / {n} 天" if n else "暂无记录"
            self.window_size.set_text(label_text)
        finally:
            self.sliding=False

    def shift(self,direction):
        if self.page_size:
            # Presets count real measurements, even if the dates are widely spaced.
            ids=self.positions
            if direction<0:
                last=next((i for i,x in enumerate(ids) if x>=self.start),len(ids))
                first=max(0,last-self.page_size)
            else:
                first=next((i for i,x in enumerate(ids) if x>=self.end),len(ids))
                last=min(len(ids),first+self.page_size)
            if last<=first:return
            self.end=len(self.all_points) if last==len(ids) else ids[last-1]+1
            self.length=self.end-(ids[first] if first else 0)
        else:
            self.end=min(len(self.all_points),max(self.length,self.end+direction*self.length))
        self.draw_range()

    def draw_range(self):
        self.start=max(0,self.end-self.length)
        self.sync_sliders()
        self.prev.set_sensitive(self.start>0)
        self.next.set_sensitive(self.end<len(self.all_points))
        data=self.all_points[self.start:self.end]
        self.plot.update(data,self.metric,self.tone,self.fitted[self.start:self.end])
        self.overlay()
        for child in self.summary.get_children():child.destroy()
        vals=[v for _,v in data if v is not None]
        if vals:
            mean=fmean(vals)
            if self.weight:
                by_day={}
                for stamp,v in data:
                    if v is not None:by_day.setdefault(stamp[:10],[]).append(v)
                mean=fmean(fmean(x) for x in by_day.values())
            for title,value in [("日均" if self.weight else "平均",mean),("最低",min(vals)),("最高",max(vals))]:
                put(self.summary,label(title+"  "+bold(measure(value,self.metric),self.tone),markup=True),True)
        count=f"{len(vals)} 条 · {len({s[:10] for s,v in data if v is not None})} 天" if self.weight else f"{len(vals)} / {len(data)} 天有值"
        put(self.summary,label(count,"meta"))
        self.summary.show_all()
        if not self.weight:self.explain_plot()
        self.highlight(self.view.get_selection())

    def explain_plot(self):
        data=self.plot.data
        hint="圆点为实测 · 可勾选叠加" if self.weight else "圆点为实际记录"
        if any(v is not None for v in self.plot.fitted) or any(
                v is not None for layer in self.plot.layer_fitted.values() for v in layer):
            hint+=" · 虚线为估算，不计入统计"
        if data:hint=data[0][0][:10]+"  至  "+data[-1][0][:10]+"     ·     "+hint+"     ·     点击数据点定位明细"
        self.caption.set_text(hint if data else "所选时段暂无"+self.metric+"记录")

    def find(self,values):
        if self.weight:
            i=SCALE_COL.get(self.metric,1)
            return None if values[i]=="—" else (values[0],float(values[i]))
        return next((p for p in self.all_points if p[0]==values[0]),None)

    def highlight(self,selection,follow=False):
        model,it=selection.get_selected()
        if self.weight:self.show_detail(tuple(model[it]) if it is not None else None)
        point=self.find(model[it]) if it is not None else None
        if follow and point in self.all_points and point not in self.plot.data:
            self.page_size=0
            remaining=len(self.all_points)-1-self.all_points.index(point)
            self.end=max(self.length,len(self.all_points)-remaining//self.length*self.length)
            self.draw_range()
            return
        self.plot.selected=self.plot.data.index(point) if point in self.plot.data else None
        self.plot.queue_draw()

    def select(self,point):
        for r in self.view.get_model():
            if r[0]==point[0] and (not self.weight or self.find(r)==point):
                self.view.get_selection().select_path(r.path)
                self.view.scroll_to_cell(r.path,None,True,.35,0)
                break
