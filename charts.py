"""Native, local, resizable GTK/Cairo charts with exact date hit testing."""
import math
from datetime import date, timedelta
import gi
from pathlib import Path
try:
    gi.require_foreign("cairo")
except ImportError:
    gi.__path__.append(str(Path(__file__).resolve().parent/"工具/gtk-cairo/usr/lib/python3/dist-packages/gi"))
    gi.require_foreign("cairo")
gi.require_version("Gtk","3.0")
gi.require_version("PangoCairo","1.0")
from gi.repository import Gtk,Gdk,GLib,Pango,PangoCairo
import cairo
from sports_data import sport_color
from score import HEAT_LABELS, heat_text, shade, year_dates

BLUE="#2760CB"
VIOLET="#7347BF"
AMBER="#B35512"
CORAL="#CC4356"
TEAL="#06796C"
INK="#1E2C44"
MUTED="#61718B"
RINGS=("#F16E72","#FFAF43","#36B8AB")


def color(cr,h,opacity=1):
    cr.set_source_rgba(*(int(h[n:n+2],16)/255 for n in (1,3,5)),opacity)


def layout_for(cr,s,size,bold):
    layout=PangoCairo.create_layout(cr)
    font=Pango.FontDescription("Noto Sans CJK SC")
    font.set_absolute_size(size*Pango.SCALE)
    font.set_weight(Pango.Weight.BOLD if bold else Pango.Weight.NORMAL)
    layout.set_font_description(font)
    layout.set_text(str(s),-1)
    return layout


def draw_text(cr,s,x,y,size=14,fill=MUTED,bold=False,anchor=0):
    layout=layout_for(cr,s,size,bold)
    w,h=layout.get_pixel_size()
    cr.move_to(round(x-anchor*w),round(y-h/2))
    color(cr,fill)
    PangoCairo.show_layout(cr,layout)


def rect(cr,x,y,w,h,r):
    r=max(0,min(r,w/2,h/2))
    cr.new_sub_path()
    for a,b,u,v in ((x+w-r,y+r,-.5,0),(x+w-r,y+h-r,0,.5),(x+r,y+h-r,.5,1),(x+r,y+r,1,1.5)):
        cr.arc(a,b,r,u*math.pi,v*math.pi)
    cr.close_path()


class Rings(Gtk.DrawingArea):
    def __init__(self,items,score=None):
        super().__init__()
        self.items=items
        self.score=score
        self.set_size_request(168,168)
        self.connect("draw",self.paint)

    def paint(self,widget,cr):
        w,h=self.get_allocated_width(),self.get_allocated_height()
        edge=min(w,h)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for i,((value,goal),tone) in enumerate(zip(self.items,RINGS)):
            if self.score is not None:tone=TEAL
            r=edge*(.432-.103*i)
            cr.set_line_width(edge*.078)
            color(cr,tone,.17)
            cr.arc(w/2,h/2,r,0,math.tau)
            cr.stroke()
            if value is not None and goal and value>0:
                color(cr,tone)
                cr.arc(w/2,h/2,r,-math.pi/2,math.tau*min(1,value/goal)-math.pi/2)
                cr.stroke()
        if self.score is not None:
            draw_text(cr,str(self.score),w/2,h/2-edge*.055,edge*.24,INK,True,.5)
            draw_text(cr,"表现分",w/2,h/2+edge*.125,edge*.09,MUTED,False,.5)
            return
        achieved=sum(bool(goal and value is not None and value>=goal) for value,goal in self.items)
        count=sum(bool(goal and value is not None) for value,goal in self.items)
        draw_text(cr,f"{achieved}/{count}" if count else "—",w/2,h/2-edge*.05,edge*.122,INK,True,.5)
        draw_text(cr,"达标" if count else "未读取",w/2,h/2+edge*.083,edge*.073,MUTED,False,.5)


def estimates(values):
    """A separate drawing layer. Only interpolate interior gaps, never extrapolate."""
    fitted=[None]*len(values)
    left=None
    for right,value in enumerate(values):
        if value is None:continue
        if left is not None and right>left+1:
            for i in range(left+1,right):
                fitted[i]=values[left]+(value-values[left])*(i-left)/(right-left)
        left=right
    return fitted


def draw_gaps(cr,x,y,actual,fitted,tone,weight=2.4):
    """Draw just the missing spans. Markers always belong to original observations."""
    cr.save()
    cr.set_line_width(weight)
    cr.set_dash([weight*2.6,weight*1.9])
    color(cr,tone,.74)
    active=False
    for i in range(1,len(actual)):
        if fitted[i-1] is None and fitted[i] is None:
            active=False
            continue
        a=actual[i-1] if actual[i-1] is not None else fitted[i-1]
        b=actual[i] if actual[i] is not None else fitted[i]
        if a is None or b is None:
            active=False
            continue
        if not active:cr.move_to(x(i-1),y(a))
        cr.line_to(x(i),y(b))
        active=True
    cr.stroke()
    cr.restore()


class Series(Gtk.DrawingArea):
    def __init__(self,records,tone,kind="bars",unit="",height=110,segments=None,monthly=False,interpolate=False):
        super().__init__()
        self.records=records
        self.tone=tone
        self.kind=kind
        self.unit=unit
        self.segments=segments
        self.monthly=monthly
        self.estimates=estimates([v for _,v in records]) if interpolate else [None]*len(records)
        self.focus=None
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("motion-notify-event",self.motion)
        self.connect("leave-notify-event",self.leave)
        self.set_hexpand(True)
        self.set_size_request(100,height)
        self.set_has_tooltip(True)
        self.connect("draw",self.paint)
        self.connect("query-tooltip",self.hover)

    def link_days(self,dates,visit):
        self.dates=dates
        self.visit=visit
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("button-press-event",self.open_day)
        self.connect("realize",lambda w:w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(),"pointer")))

    def open_day(self,widget,event):
        if event.button!=1 or not self.dates:return False
        self.visit(self.dates[self.index(event.x)])
        return True

    def index(self,x):
        return max(0,min(len(self.records)-1,int((x-2)/max(1,self.get_allocated_width()-4)*len(self.records))))

    def motion(self,w,event):
        index=self.index(event.x) if self.records else None
        if self.focus!=index:
            self.focus=index
            self.queue_draw()
        return False

    def leave(self,*_):
        self.focus=None
        self.queue_draw()
        return False

    def detail(self,v):
        if v is None:return "未记录"
        if self.unit in ("分钟","小时"):
            mins,secs=divmod(round(v*(3600 if self.unit=="小时" else 60)),60)
            hours,mins=divmod(mins,60)
            return (f"{hours}小时" if hours else "")+f"{mins}分"+(f"{secs:02}秒" if secs else "")
        return f"{v:,.2f}".rstrip("0").rstrip(".")+" "+self.unit

    def reading(self,i):
        if self.estimates[i] is not None:
            v=self.estimates[i]
            if self.unit=="小时":v=round(v*60)/60
            return "估算 "+self.detail(v)
        return self.detail(self.records[i][1])

    def hover(self,widget,x,y,keyboard,tooltip):
        if not self.records:return False
        i=self.index(x)
        key,v=self.records[i]
        if hasattr(self,"dates"):key=str(self.dates[i])
        if self.monthly:key+="月"
        lines=[key+"   "+self.reading(i)]
        if self.segments:
            lines.extend(name+"   "+self.detail(val) for name,val in self.segments[i].items())
        if hasattr(self,"dates"):lines.append("点击查看当天")
        tooltip.set_text("\n".join(lines))
        return True

    def tag(self,cr,i,x,y,w,font):
        key,v=self.records[i]
        if hasattr(self,"dates"):key=self.dates[i].strftime("%m/%d")
        if self.monthly:key+="月"
        title=key+"  ·  "+self.reading(i)
        size=min(font,22)
        tw,th=layout_for(cr,title,size,True).get_pixel_size()
        if tw>w-26:
            size=max(11,size*(w-26)/tw)
            tw,th=layout_for(cr,title,size,True).get_pixel_size()
        left=min(w-tw-21,max(1,x-tw/2-10))
        top=max(0,y-th-13)
        tone=self.tone
        if self.segments and len(self.segments[i])==1:
            tone=sport_color(next(iter(self.segments[i])))
        rect(cr,left,top,tw+20,th+8,8)
        color(cr,tone if v is not None else MUTED)
        cr.fill()
        draw_text(cr,title,left+10,top+4+th/2,size,"#FFFFFF",True)

    def paint(self,widget,cr):
        w,h=self.get_allocated_width(),self.get_allocated_height()
        vals=[v for _,v in self.records if v is not None]
        if not vals:
            draw_text(cr,"这个时段暂无记录",w/2,h/2,16,MUTED,False,.5)
            return
        line=self.kind=="line"
        lo=min(vals) if line else 0
        hi=max(vals)
        if line:
            pad=max((hi-lo)*.18,.35)
            hi+=pad
            lo-=pad
        step=(w-4)/len(self.records)
        font=min(26,max(15,int(w/30)))
        top,bottom=min(h*.32,round(min(22,font)*1.5)+14),h-font-12
        coords=[]
        cr.set_line_width(1)
        for y in (top+(bottom-top)*.5,bottom):
            color(cr,"#DAE2EF")
            cr.move_to(1,y+.5)
            cr.line_to(w-1,y+.5)
            cr.stroke()
        for i,(label,v) in enumerate(self.records):
            x=2+(i+.5)*step
            tick_x=min(w-font*.88,max(font*.88,x))
            if len(self.records)<=7 or self.monthly or i in (0,len(self.records)-1) or ((i+1)%5==0 and i<len(self.records)-3):
                draw_text(cr,label,tick_x,h-font*.75,min(font,max(11,step*.32)) if 4<=len(self.records)<=7 else min(font,step*.66) if self.monthly else font,MUTED,False,.5)
            if v is None:
                color(cr,"#C8D1E1")
                cr.arc(x,bottom-3,2,0,math.tau)
                cr.fill()
                coords.append(None)
                continue
            y=bottom-(bottom-top)*(v-lo)/max(.001,hi-lo)
            coords.append((x,y))
            if not line:
                active=i==self.focus
                r=min(40,step*.416) if active else min(29,step*.27)
                bar_h=min(bottom-top,max(3 if v else 1.5,bottom-y))
                rect(cr,x-r,bottom-bar_h,2*r,bar_h,5)
                alpha=1 if active else .89 if self.segments or v==max(vals) else .72
                if self.segments and self.segments[i] and v:
                    cr.save()
                    cr.clip()
                    cursor=bottom
                    for name,amount in self.segments[i].items():
                        delta=bar_h*amount/v
                        if delta<=0:continue
                        color(cr,sport_color(name),alpha)
                        cr.rectangle(x-r,cursor-delta,2*r,delta+.4)
                        cr.fill()
                        cursor-=delta
                    cr.restore()
                else:
                    color(cr,self.tone,alpha)
                    cr.fill()
                if (len(self.records)<=7 or self.monthly) and step>=29 and self.focus is None:
                    display=f"{v:.1f}" if self.unit=="小时" else f"{v:.0f}"
                    size=min(font,max(11,step/(.73*len(display)+.4)))
                    draw_text(cr,display,x,y-size*.82,size,self.tone,True,.5)
        if any(v is not None for v in self.estimates):
            draw_gaps(cr,lambda i:2+(i+.5)*step,
                      lambda v:bottom-(bottom-top)*(v-lo)/max(.001,hi-lo),
                      [v for _,v in self.records],self.estimates,self.tone)
        if line:
            cr.set_line_width(2.8)
            for a,b in zip(coords,coords[1:]):
                if a and b:
                    color(cr,self.tone,.65)
                    cr.move_to(*a)
                    cr.line_to(*b)
                    cr.stroke()
            for i,p in enumerate(coords):
                if p:
                    color(cr,self.tone)
                    cr.arc(*p,7 if i==self.focus else 4.5,0,math.tau)
                    cr.fill()
                    if self.focus is None and (i in (0,len(coords)-1) or (len(coords)<=7 and step>52)):
                        display=f"{self.records[i][1]:.0f}" if self.unit=="分" else f"{self.records[i][1]:.1f}"
                        if self.unit in ("公斤","%"):
                            display=f"{self.records[i][1]:.2f}".rstrip("0").rstrip(".")
                        tx=min(w-font*1.6,max(font*1.6,p[0]))
                        draw_text(cr,display,tx,p[1]-font*.75,font,self.tone,True,.5)
        if self.focus is not None and self.focus<len(coords):
            i=self.focus
            x,y=coords[i] or (2+(i+.5)*step,bottom-3)
            if self.estimates[i] is not None:
                y=bottom-(bottom-top)*(self.estimates[i]-lo)/max(.001,hi-lo)
            self.tag(cr,i,x,y,w,font)


class Heatmap(Gtk.DrawingArea):
    def __init__(self,year,values,selected,visit,mode="score"):
        super().__init__()
        self.days=year_dates(year)
        self.cols=max(k[0] for k in self.days)+1
        self.visit=visit
        self.selected=selected
        self.cursor=selected
        self.set_size_request(650,178)
        self.connect("size-allocate",self.rescale)
        self.set_can_focus(True)
        self.set_has_tooltip(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.POINTER_MOTION_MASK|
                        Gdk.EventMask.LEAVE_NOTIFY_MASK|Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("draw",self.paint)
        self.connect("query-tooltip",self.tooltip)
        self.connect("button-press-event",self.clicked)
        self.connect("key-press-event",self.key)
        self.connect("motion-notify-event",self.motion)
        self.connect("leave-notify-event",self.leave)
        self.set_metric(mode,values)

    def set_metric(self,mode,values):
        self.mode=mode
        self.values=values
        self.cursor=self.selected
        self.get_accessible().set_name(HEAT_LABELS[mode]+"日历，可用方向键移动，按回车打开当天图表")
        self.queue_draw()

    def geometry(self):
        width=self.get_allocated_width()
        left=max(48,min(90,width*.038))
        step=(width-left-3)/self.cols
        return left, max(26,step*.94), step

    def rescale(self,w,allocation):
        _,top,step=self.geometry()
        height=math.ceil(top+step*7)+3
        if height>90 and self.get_size_request()[1]!=height:
            GLib.idle_add(self.apply_height,height)

    def apply_height(self,height):
        if self.get_parent() is not None:
            self.set_size_request(650,height)
        return False

    def hit(self,x,y):
        left,top,step=self.geometry()
        col,row=math.floor((x-left)/step),math.floor((y-top)/step)
        if (x-left)%step>step-max(2,step*.14) or (y-top)%step>step-max(2,step*.14):
            return None
        return self.days.get((col,row))

    def clicked(self,widget,event):
        d=self.hit(event.x,event.y)
        if event.button==1 and d in self.values:
            self.cursor=d
            self.grab_focus()
            self.visit(d)
            return True
        return False

    def motion(self,widget,event):
        d=self.hit(event.x,event.y)
        if d in self.values and d!=self.cursor:
            self.cursor=d
            self.queue_draw()
        widget.get_window().set_cursor(Gdk.Cursor.new_from_name(self.get_display(),"pointer") if d in self.values else None)
        return False

    def leave(self,*_):
        self.cursor=self.selected
        self.queue_draw()
        return False

    def key(self,w,event):
        direction={Gdk.KEY_Left:-7,Gdk.KEY_Right:7,Gdk.KEY_Up:-1,Gdk.KEY_Down:1}
        if self.cursor is None:
            return False
        if event.keyval in direction:
            nxt=self.cursor+timedelta(days=direction[event.keyval])
            if nxt in self.values:
                self.cursor=nxt
                self.queue_draw()
                self.trigger_tooltip_query()
            return True
        if event.keyval in (Gdk.KEY_Return,Gdk.KEY_space) and self.cursor in self.values:
            self.visit(self.cursor)
            return True
        return False

    def tooltip(self,widget,x,y,keyboard,tooltip):
        d=self.cursor if keyboard else self.hit(x,y)
        if d not in self.values:
            return False
        tooltip.set_text(f"{d}   {heat_text(self.mode,self.values[d])}")
        return True

    def paint(self,w,cr):
        left,top,step=self.geometry()
        size=step-max(2,step*.14)
        size_font=max(14,min(24,step*.65))
        for r,name in ((1,"周一"),(3,"周三"),(5,"周五")):
            draw_text(cr,name,0,top+(r+.5)*step-1,size_font,MUTED)
        for (col,row),d in self.days.items():
            x,y=left+col*step,top+row*step
            if d.day==1:
                draw_text(cr,f"{d.month}月",x,top*.42,size_font,MUTED,True)
            rect(cr,x,y,size,size,max(3,step*.15))
            if d in self.values:
                color(cr,shade(self.values[d],self.mode))
                cr.fill()
            else:
                color(cr,"#E6EBF0")
                cr.set_line_width(1)
                cr.stroke()
            if d==self.cursor and d in self.values:
                rect(cr,x-1,y-1,size+2,size+2,4)
                color(cr,"#283E60")
                cr.set_line_width(2)
                cr.stroke()



class SplitBar(Gtk.DrawingArea):
    """A composition when all segments are measured, or one goal ratio."""
    def __init__(self, segments, height=16):
        super().__init__()
        self.segments=segments
        self.set_size_request(90,height)
        self.set_hexpand(True)
        self.connect("draw",self.paint)

    def paint(self,w,cr):
        width,h=self.get_allocated_width(),self.get_allocated_height()
        h=min(18,h)
        rect(cr,0,0,width,h,h/2)
        cr.clip()
        total=sum(max(0,n) for n,c in self.segments)
        x=0
        if not total:return
        for n,c in self.segments:
            size=width*max(0,n)/total
            if size:
                color(cr,c)
                cr.rectangle(x,0,max(0,size-1),h)
                cr.fill()
                x+=size


class Motif(Gtk.DrawingArea):
    """Compact vector motifs in the same palette as each card."""
    def __init__(self,theme="run",width=108,height=78):
        super().__init__()
        self.theme=theme
        self.set_size_request(width,height)
        self.connect("draw",self.paint)
    def paint(self,w,cr):
        W,H=self.get_allocated_width(),self.get_allocated_height()
        sc=min(W/152.,H/108.)
        cr.translate((W-152*sc)/2,(H-108*sc)/2)
        cr.scale(sc,sc)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        def dot(x,y,r,h,a=1):
            color(cr,h,a)
            cr.arc(x,y,r,0,math.tau)
            cr.fill()
        def path(h,width,pts):
            color(cr,h)
            cr.set_line_width(width)
            cr.move_to(*pts[0])
            for p in pts[1:]:cr.line_to(*p)
            cr.stroke()
        def tile(x,y,w,h,c,r=8):
            rect(cr,x,y,w,h,r)
            color(cr,c);cr.fill()
        theme=self.theme
        if theme=="sleep":
            dot(74,52,39,"#E8DDFB")
            dot(76,47,32,"#8265CF")
            dot(90,34,28,"#E8DDFB")
            for x,y in [(42,23),(120,39),(105,12)]:
                path("#B687ED",3,[(x-4,y),(x+4,y)])
                path("#B687ED",3,[(x,y-4),(x,y+4)])
            for x,y,r in [(41,79,11),(59,74,17),(77,80,10),(107,68,9),(120,64,13),(132,69,8)]:
                dot(x,y,r,"#C9BAF2")
            tile(32,77,52,13,"#C9BAF2")
        elif theme=="gym":
            dot(77,55,49,"#FFE1CA")
            cr.save()
            cr.translate(76,54)
            cr.rotate(-.46)
            tile(-64,-6,128,12,"#8D3D34",5)
            tile(-30,-5,60,5,"#F8AB64",2)
            for x in (-42,42):
                tile(x-10,-30,20,60,"#C65229",7)
                tile(x-6,-26,6,41,"#FF9754",3)
                tile((x*1.37)-6,-20,12,40,"#EB7950",5)
            cr.restore()
            for x,y in ((29,19),(125,85)):
                path("#D97939",3,[(x-5,y),(x+5,y)])
                path("#D97939",3,[(x,y-5),(x,y+5)])
        elif theme=="running":
            dot(76,54,48,"#C4F2DA")
            for x,y in ((17,45),(13,55),(23,65)):path("#69C693",3,[(x,y),(x+15,y)])
            dot(92,18,10,"#098854")
            path("#109459",8,[(69,54),(58,74),(33,68)])
            path("#076F4B",9,[(67,55),(88,71),(101,94)])
            path("#20AC71",14,[(79,34),(67,56)])
            path("#20AC71",7,[(78,34),(56,28),(42,45)])
            path("#096F51",7,[(81,35),(95,47),(112,34)])
        elif theme=="weight":
            dot(75,54,47,"#FBE1C7")
            tile(37,17,79,77,"#F4AA65",19)
            tile(39,16,75,73,"#FFBD7B",18)
            tile(53,25,47,23,"#FFF4E9",8)
            for x in (61,69,77,85,93):path("#E5A165",1.5,[(x,29),(x,32)])
            path("#BA591F",4,[(76,43),(84,34)])
            for x in (54,98):tile(x-6,57,12,22,"#FFE3BD",6)
        elif theme=="food":
            dot(76,55,45,"#CEEEE7")
            dot(76,56,35,"#FFFFFF")
            dot(76,56,27,"#E6F7F0")
            for x,y,r,c in [(63,54,10,"#FA9167"),(79,70,8,"#F6AF48"),(85,48,12,"#51B8A0"),(77,46,7,"#2E967D"),(66,67,6,"#E7796A")]:
                dot(x,y,r,c)
            for x in (23,29,35):path(TEAL,3,[(x,32),(x,47),(29,53)])
            path(TEAL,4,[(29,53),(29,84)])
            path(TEAL,4,[(125,53),(125,84)])
            dot(125,45,8,TEAL)
        else:
            dot(78,50,43,"#DAE8FF")
            dot(112,25,13,"#FFCD87")
            if theme=="swim":
                dot(101,51,11,BLUE)
                path("#3C78DF",10,[(40,66),(78,53),(100,67)])
                path("#244FAD",9,[(76,54),(55,33),(30,47)])
                for k,c in [(68,"#77BDFA"),(83,"#2E98DE")]:
                    for i in range(3):
                        x=15+40*i
                        cr.move_to(x,k)
                        cr.curve_to(x+14,k-15,x+27,k+15,x+40,k)
                        color(cr,c);cr.set_line_width(6);cr.stroke()
            elif theme=="bike":
                for x in (34,118):
                    cr.arc(x,75,21,0,math.tau);color(cr,BLUE);cr.set_line_width(5);cr.stroke()
                path("#48A5CF",5,[(34,75),(57,46),(76,75),(34,75),(91,49),(118,75)])
                dot(88,20,9,BLUE)
                path("#244FAD",9,[(76,30),(55,48),(77,62),(76,75)])
                path("#477EDB",7,[(76,30),(90,44),(104,42)])
            elif theme=="rest":
                dot(69,50,25,"#83ADEE")
                dot(97,51,18,"#9BBCF0")
                dot(45,59,16,"#9BBCF0")
                tile(35,56,75,19,"#9BBCF0")
                path("#477EDB",4,[(42,84),(110,84)])
                path("#83ADEE",4,[(65,94),(88,94)])
            else:
                dot(92,18,10,BLUE)
                path("#355DAD",8,[(69,54),(58,74),(33,68)])
                path("#234CA8",9,[(67,55),(88,71),(101,94)])
                path("#4283DF",14,[(79,34),(67,56)])
                path("#4283DF",7,[(78,34),(56,28),(42,45)])
                path("#194AAB",7,[(81,35),(95,47),(112,34)])
                path("#76AFE9",4,[(22,55),(46,55)])
                path("#76AFE9",4,[(45,92),(76,92)])


class Composition(Gtk.DrawingArea):
    """Use measured durations, or counts if complete durations are unavailable."""
    def __init__(self,parts,caption,sub):
        super().__init__()
        self.parts=parts
        self.caption=caption
        self.sub=sub
        self.set_size_request(142,146)
        self.connect("draw",self.paint)

    def paint(self,w,cr):
        width,height=self.get_allocated_width(),self.get_allocated_height()
        size=min(width,height)
        cx,cy=width/2,height/2
        start=-math.pi/2
        total=sum(v for v,_ in self.parts)
        if not total:return
        cr.set_line_width(size*.109)
        for value,tone in self.parts:
            angle=math.tau*value/total
            gap=min(.018,angle/5) if len(self.parts)>1 else 0
            color(cr,tone)
            cr.arc(cx,cy,size*.414,start+gap,start+angle-gap)
            cr.stroke()
            start+=angle
        draw_text(cr,self.caption,cx,cy-size*.057,size*.158,INK,True,.5)
        draw_text(cr,self.sub,cx,cy+size*.104,size*.09,MUTED,False,.5)
