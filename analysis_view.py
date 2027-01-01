"""Local report UI. External sharing and API calls are always separate actions."""
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import threading
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, GLib, Pango
from library import ROOT, TZ, js
import weekly
import health_notes as health
from 核对 import output
import export_report as ex
import 点评 as ai
from dashboard import title_tone, enriched, bold, scrolling
from report_charts import draw_report

KINDS = {"day":"日报","week":"周报","month":"月报","session":"单次运动"}
def text(s, name=None, width=52):
    w=Gtk.Label(label=s,xalign=0,yalign=0,selectable=True)
    w.set_line_wrap(True)
    w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    w.set_max_width_chars(width)
    if name:
        w.set_name(name)
    return w


def btn(s, callback):
    b=Gtk.Button(label=s)
    b.connect("clicked",callback)
    return b


def pack(box,widget,expand=False):
    box.pack_start(widget,expand,expand,0)
    return widget


def lay_dialog(parent,title,action,width=600,height=0):
    d=Gtk.Dialog(title=title,transient_for=parent,modal=True)
    d.set_default_size(width,height or -1)
    d.add_button("取消" if action else "关闭",Gtk.ResponseType.CANCEL)
    if action:
        d.add_button(action,Gtk.ResponseType.OK)
    box=d.get_content_area()
    box.set_border_width(18)
    box.set_spacing(12)
    return d,box


def long_text(box,content):
    scroll=Gtk.ScrolledWindow()
    scroll.set_min_content_height(230)
    view=Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR,editable=False,cursor_visible=False,
                      left_margin=16,right_margin=16,top_margin=15,bottom_margin=15)
    view.get_buffer().set_text(content)
    scroll.add(view)
    pack(box,scroll,True)
    return view.get_buffer()


def show_text(parent,title,body):
    dlg,box=lay_dialog(parent,title,None,640,480)
    long_text(box,body)
    dlg.show_all()
    dlg.run()
    dlg.destroy()


def journal_path(day):
    return ROOT/str(day.year)/"日常记录"/"每日补充"/f"{day}.json"


def save_journal(day, intake, state, notes, meals=None):
    if day>datetime.now(TZ).date():
        raise ValueError("请选择今天或更早的日期。")
    if intake and (not re.fullmatch(r"[0-9]{1,5}",intake) or not 0 <= int(intake)<=99999):
        raise ValueError("摄入请输入整数千卡，不知道时请留空。")
    if state not in [None,1,2,3,4,5]:
        raise ValueError("请选择 1 至 5 的自评状态。")
    path=journal_path(day)
    old=js(path) if path.exists() else None
    entry={**(old or {}),"日期":str(day),"状态_1至5":state,"备注":notes.strip()}
    entry.update(health.dietary(intake,meals or {}))
    if old and old!=entry:
        from library import write_record
        write_record(path.parent/"历史版本",path.name,old)
    output(path,entry)


class Reports(Gtk.Box):
    def __init__(self, parent):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=0,name="report")
        self.host=parent
        self.kind="week"
        self.rolling=True
        self.anchor=datetime.now(TZ).date()
        self.rec=None
        self.items=[]
        self.doc={}
        self.locked=False
        self.api_busy=False
        bar=pack(self,Gtk.Box(spacing=7,name="report-bar"))
        linked=pack(bar,Gtk.Box())
        linked.get_style_context().add_class("linked")
        self.modes={}
        for k,desc in KINDS.items():
            b=Gtk.RadioButton.new_with_label_from_widget(self.modes.get("day"),desc)
            b.set_mode(False)
            b.set_name("segment")
            self.modes[k]=pack(linked,b)
        self.modes["week"].set_active(True)
        for k,b in self.modes.items():
            b.connect("toggled",self.mode_change,k)
        self.nav=pack(bar,Gtk.Box(spacing=4))
        self.back=pack(self.nav,btn("‹",lambda *_:self.move(-1)))
        self.datebutton=pack(self.nav,btn(str(self.anchor),self.pick))
        self.forward=pack(self.nav,btn("›",lambda *_:self.move(1)))
        self.current=pack(self.nav,btn("今天",lambda *_:self.set_day(datetime.now(TZ).date())))
        self.session=pack(bar,Gtk.ComboBoxText())
        self.session.set_no_show_all(True)
        self.session.set_size_request(255,-1)
        self.session.connect("changed",self.choose_session)
        self.nav.set_no_show_all(True)
        self.nav.show_all()
        pack(bar,Gtk.Box(),True)
        self.note=pack(bar,btn("补记摄入与状态",self.edit_day))
        self.write=pack(bar,btn("保存报告",self.save))
        self.share=pack(bar,btn("导出给 ChatGPT",self.export))
        self.review=pack(bar,btn("DeepSeek 点评",self.deepseek))
        self.review.set_name("primary")
        self.scroll=pack(self,Gtk.ScrolledWindow(),True)
        scrolling(self.scroll)
        self.body=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        self.body.set_name("report-content")
        self.body.set_vexpand(True)
        self.scroll.add(self.body)
        self.nav.set_no_show_all(False)
        self.nav.show_all()
        self.nav.set_no_show_all(True)
        self.render()

    def notice(self,s):
        self.host.status.set_text(s)

    def mode_change(self,button,kind):
        if button.get_active() and not self.locked:
            self.kind=kind
            self.render()

    @property
    def period(self):
        return "rolling" if self.kind=="week" and self.rolling else self.kind

    def toggle_week(self,*_):
        self.rolling=not self.rolling
        self.render()

    def move(self,delta):
        self.set_day(max(date(2026,1,1),min(ex.shift(self.anchor,self.period,delta),datetime.now(TZ).date())))

    def set_day(self,day):
        if day.year<2026 or day.year>max(2027,datetime.now(TZ).year):
            self.notice("请选择已有档案的年份。")
            return
        self.anchor=day
        if self.host.year.get_active_id()!=str(day.year):
            self.locked=True
            if not self.host.year.set_active_id(str(day.year)):
                self.host.year.prepend(str(day.year),f"{day.year} 年")
                self.host.year.set_active_id(str(day.year))
            self.locked=False
        self.render()

    def refresh(self):
        if self.locked:
            return
        year=int(self.host.year.get_active_id())
        if year!=self.anchor.year:
            self.anchor=date(year,1,1) if year>datetime.now(TZ).year else date(year,12,31)
            if year==datetime.now(TZ).year:
                self.anchor=datetime.now(TZ).date()
            self.rec=None
        self.render()

    def pick(self,*_):
        dlg,box=lay_dialog(self.host,"选择日期","查看",330)
        cal=pack(box,Gtk.Calendar())
        cal.select_month(self.anchor.month-1,self.anchor.year)
        cal.select_day(self.anchor.day)
        cal.connect("day-selected-double-click", lambda *_:dlg.response(Gtk.ResponseType.OK))
        dlg.show_all()
        ok=dlg.run()
        y,m,d=cal.get_date()
        dlg.destroy()
        if ok==Gtk.ResponseType.OK:
            self.set_day(date(y,m+1,d))

    def choose_session(self,combo):
        if self.locked or self.kind!="session":
            return
        i=combo.get_active()
        if 0<=i<len(self.items):
            self.rec=self.items[i]
            self.anchor=date.fromisoformat(self.rec["时间"][:10])
            self.render(False)

    def select_workout(self,stamp,sport):
        self.anchor=date.fromisoformat(stamp[:10])
        self.rec={"时间":stamp.replace(" ","T"),"项目":sport}
        self.locked=True
        self.kind="session"
        self.modes["session"].set_active(True)
        self.host.tabs.set_current_page(self.host.tabs.page_num(self))
        self.locked=False
        self.render()

    def load_sessions(self):
        self.locked=True
        try:
            self.session.remove_all()
            self.items=[s for r in ex.day_rows(ROOT,date(self.anchor.year,1,1),date(self.anchor.year,12,31))
                        for s in r.get("已存运动",[])]
            self.items.sort(key=lambda r:r["时间"],reverse=True)
            active=None
            for i,r in enumerate(self.items):
                stamp=r["时间"][:16]
                self.session.append_text(stamp.replace("T"," ")+"  "+r["项目"])
                if self.rec and stamp==self.rec["时间"][:16] and r["项目"]==self.rec["项目"]:
                    active=i
            if self.items:
                if active is None:
                    active=next((i for i,r in enumerate(self.items) if r["时间"][:10]<=str(self.anchor)),0)
                self.session.set_active(active)
                self.rec=self.items[active]
                self.anchor=date.fromisoformat(self.rec["时间"][:10])
            else:
                self.rec=None
        finally:
            self.locked=False

    def render(self, reload=True):
        for child in self.body.get_children():
            child.destroy()
        single=self.kind=="session"
        self.nav.set_visible(not single)
        self.session.set_visible(single)
        self.note.set_visible(not single)
        self.datebutton.set_label(str(self.anchor))
        self.forward.set_sensitive(ex.range_for(self.anchor,self.period)[1]<datetime.now(TZ).date())
        self.back.set_sensitive(self.anchor.year>=2026 and
                                ex.range_for(self.anchor,self.period)[0]>date(2026,1,1))
        try:
            if single and reload:
                self.load_sessions()
            self.doc=(weekly.session_report(ROOT,self.rec,formal=True) if self.rec else {}) if single else weekly.report(ROOT,self.anchor,self.period,formal=True)
        except (KeyError,OSError,ValueError,TypeError):
            self.doc={}
            pack(self.body,text("读取分析索引失败，请运行说明中的本地核对工具。"))
        for b in (self.write,self.share,self.review):
            b.set_sensitive(bool(self.doc.get("through")) and (b!=self.review or not self.api_busy))
        if not self.doc:
            pack(self.body,text("这个年份暂时没有可分析的运动记录。"))
        else:
            draw_report(self,ROOT)
            more=pack(self.body,Gtk.Expander(label="展开详细解读与数据依据"))
            cols=Gtk.Box(spacing=12,homogeneous=True)
            more.add(cols)
            sides=[pack(cols,Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12),True) for _ in range(2)]
            for n,item in enumerate(self.doc["sections"]):
                name=item["title"]
                i=n%2 if single else (0 if name in ["运动与训练","睡眠与分期","日间活动快照","记录覆盖"] else 1)
                block=pack(sides[i],Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8,name="metric-block"))
                tone=title_tone(name)
                title_label=pack(block,text("","metric-title"))
                title_label.set_markup(bold(name,tone,"large"))
                body=pack(block,text(""))
                body.set_markup(enriched(item["body"],tone))
        self.body.show_all()
        self.scroll.get_vadjustment().set_value(0)

    def edit_pressure(self,day):
        dlg,box=lay_dialog(self.host,"记录血压","保存这次测量",690)
        line=pack(box,Gtk.Box(spacing=18))
        cal=pack(line,Gtk.Calendar())
        cal.select_month(day.month-1,day.year)
        cal.select_day(day.day)
        fields=pack(line,Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9),True)
        widgets=[]
        for title,hint in (("测量时间","08:30"),("高压 · 收缩压","mmHg"),("低压 · 舒张压","mmHg"),("脉搏（可选）","次/分")):
            bar=pack(fields,Gtk.Box(spacing=8))
            pack(bar,text(title),True)
            widgets.append(pack(bar,Gtk.Entry(placeholder_text=hint,width_chars=9,max_length=5)))
        widgets[0].set_text(datetime.now(TZ).strftime("%H:%M"))
        msg=pack(box,text("同一天可分次保存，每条保留日期和时间。"))
        info=long_text(box,"")
        def selected():
            y,m,d=cal.get_date()
            return date(y,m+1,d)
        def load(*_):
            try:
                records=health.readings(ROOT,selected().year)
                info.set_text("本年血压记录\n"+"\n".join(
                    r["测量时间"][:16].replace("T"," ")+"    "+health.pressure_label(r) for r in records))
            except (OSError,KeyError,ValueError):info.set_text("有记录无法读取，请检查血压档案。")
        cal.connect("day-selected",load)
        load()
        dlg.show_all()
        while dlg.run()==Gtk.ResponseType.OK:
            try:
                day=selected()
                health.pressure(ROOT,day,*(w.get_text().strip() for w in widgets))
            except (ValueError,OSError) as exc:
                msg.set_text(str(exc) if isinstance(exc,ValueError) else "保存失败，请检查本机磁盘。")
                continue
            self.host.dashboard.go(day)
            self.host.status.set_text("已在本机保存血压记录  "+str(day)+" "+widgets[0].get_text())
            break
        dlg.destroy()

    def edit_day(self,*_):
        dlg,box=lay_dialog(self.host,"补记饮食与状态","保存到本机",700)
        layout=pack(box,Gtk.Box(spacing=18))
        left=pack(layout,Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10))
        right=pack(layout,Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=9),True)
        box=left
        cal=pack(box,Gtk.Calendar())
        day=min(self.anchor,datetime.now(TZ).date())
        cal.select_month(day.month-1,day.year)
        cal.select_day(day.day)
        box=right
        pack(box,text("分餐热量  ·  千卡"))
        meals={}
        for name in health.MEALS:
            line=pack(box,Gtk.Box(spacing=8))
            pack(line,text(name))
            meals[name]=pack(line,Gtk.Entry(placeholder_text="未记录留空",max_length=5),True)
        subtotal=pack(box,text(""))
        intake=pack(box,Gtk.Entry(placeholder_text="可选，手填全天总量",max_length=5))
        def total(*_):
            try:
                values=health.dietary(intake.get_text(),{k:w.get_text() for k,w in meals.items()})
                parts=[v for v in values["三餐与加餐_千卡"].values() if v is not None]
                value=values["摄入_千卡"]
                subtotal.set_text(f"全天 {value:,} 千卡" if value is not None else
                                  f"已记 {sum(parts):,} 千卡 · 三餐未填齐" if parts else "三餐填齐后自动合计")
            except ValueError as exc:subtotal.set_text(str(exc))
        for field in [*meals.values(),intake]:field.connect("changed",total)
        box=left
        mood=pack(box,Gtk.ComboBoxText())
        for s in ["未自评","1  很疲惫","2  偏疲惫","3  一般","4  良好","5  精力充沛"]:
            mood.append_text(s)
        notes=pack(box,Gtk.Entry(placeholder_text="私人备注，仅保留在本机",max_length=400))
        msg=pack(right,text("手填全天值优先，不与分餐重复相加。"))
        def selected():
            y,m,d=cal.get_date()
            return date(y,m+1,d)
        def load(*_):
            p=journal_path(selected())
            current=js(p) if p.exists() else {}
            for k,w in meals.items():
                part=current.get("三餐与加餐_千卡",{}).get(k)
                w.set_text("" if part is None else str(part))
            value=current.get("全天手填_千卡",current.get("摄入_千卡"))
            intake.set_text("" if value is None else str(value))
            mood.set_active(current.get("状态_1至5") or 0)
            notes.set_text(current.get("备注",""))
            total()
        cal.connect("day-selected",load)
        load()
        dlg.show_all()
        while dlg.run()==Gtk.ResponseType.OK:
            day=selected()
            try:
                save_journal(day,intake.get_text().strip(),mood.get_active() or None,notes.get_text(),
                             {k:w.get_text() for k,w in meals.items()})
            except (ValueError,OSError) as exc:
                msg.set_text(str(exc) if isinstance(exc,ValueError) else "无法写入，请检查磁盘空间。")
                continue
            self.set_day(day)
            if hasattr(self.host,"dashboard"):
                self.host.dashboard.render(day.year)
            self.notice("已将 "+str(day)+" 的补充记录保存到本机。")
            break
        dlg.destroy()

    def save(self,*_):
        try:
            path=(weekly.save_session(ROOT,self.rec,formal=True) if self.kind=="session" else
                  weekly.save_report(ROOT,self.anchor,self.period,formal=True))
            self.notice("报告已保存至 "+str(path))
        except (ValueError,OSError,KeyError):
            self.notice("报告保存失败，请检查所选日期及文件权限。")

    def export(self,*_):
        dlg,box=lay_dialog(self.host,"给网页版 ChatGPT 的报告预览","保存为本地 TXT",730,660)
        pack(box,text("文件含个人健康数据和日期。不会自动上传。你可以取消下列选项，并核对全文。","tip",90))
        toggles=pack(box,Gtk.Box(spacing=20))
        profile=pack(toggles,Gtk.CheckButton(label="包含性别、年龄段和身高"))
        days=pack(toggles,Gtk.CheckButton(label="包含逐日数据"))
        full_year=pack(toggles,Gtk.CheckButton(label="改为年度概览"))
        profile.set_active(True)
        days.set_active(self.kind!="session")
        days.set_sensitive(self.kind!="session")
        buffer=long_text(box,"")
        def update(*_):
            days.set_sensitive(not full_year.get_active() and self.kind!="session")
            if full_year.get_active():
                data=ex.annual(ROOT,self.anchor,profile.get_active())
            else:
                data=ex.prepare(ROOT,self.anchor,self.period,self.doc,profile.get_active(),
                                days.get_active(), self.rec if self.kind=="session" else None)
            buffer.set_text(data)
        for b in [profile,days,full_year]:
            b.connect("toggled",update)
        update()
        dlg.show_all()
        if dlg.run()==Gtk.ResponseType.OK:
            try:
                kind="year" if full_year.get_active() else self.period
                anchor=min(date(self.anchor.year,12,31),datetime.now(TZ).date()) if kind=="year" else self.anchor
                path=ex.save_text(ROOT,anchor,kind,buffer.get_text(*buffer.get_bounds(),True))
                self.notice("已保存供外部分析的文件 "+path.name)
                self.host.open_path(path.parent)
            except OSError:
                self.notice("导出失败，请检查本地剩余空间和权限。")
        dlg.destroy()

    def deepseek(self,*_):
        try:
            summary=ai.preview(self.doc.get("agent_data"))
        except ValueError:
            self.notice("没有符合隐私筛选要求的汇总。仍可使用本地报告。")
            return
        title=self.doc["period"]
        dlg,box=lay_dialog(self.host,"可选点评 · DeepSeek API","确认发送这份汇总",690,640)
        pack(box,text("仅下方的汇总会发送至 api.deepseek.com，由 DeepSeek 生成点评。汇总仍涉及健康信息。按你的 API 账户计费，取消不会发送。","tip",78))
        pack(box,text(title,"summary",70))
        long_text(box,summary)
        entry=pack(box,Gtk.Entry(visibility=False,placeholder_text="输入 DeepSeek API Key，已保存时可留空"))
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        row=pack(box,Gtk.Box(spacing=15))
        remember=pack(row,Gtk.CheckButton(label="成功后存入系统密钥环"))
        status=pack(box,text("只需要 API 密钥，不需要账号密码。使用模型 "+ai.MODEL,"tip",72))
        def forget(*_):
            try:
                ai.clear_key()
                status.set_text("已清除本程序保存的密钥。环境变量不受影响。")
            except Exception:
                status.set_text("系统密钥环暂不可用。")
        pack(row,btn("清除保存的密钥",forget))
        dlg.show_all()
        while dlg.run()==Gtk.ResponseType.OK:
            supplied=entry.get_text().strip()
            try:
                key=supplied or ai.load_key()
            except Exception:
                key=""
            if not key:
                status.set_text("未找到密钥，请在上方输入 API Key。")
                continue
            keep=remember.get_active() and bool(supplied)
            entry.set_text("")
            dlg.destroy()
            self.api_busy=True
            self.review.set_sensitive(False)
            self.notice("正在请求 DeepSeek 点评…")
            def work():
                try:
                    reply=ai.request(key,summary)
                    if keep:
                        try:
                            if not ai.store_key(key):
                                reply+="\n\n系统密钥环未保存本次密钥。"
                        except Exception:
                            reply+="\n\n密钥环不可用，本次密钥未保留。"
                except RuntimeError as err:
                    reply=str(err)
                except Exception:
                    reply="未获得有效点评，请检查网络或密钥。未改动本地报告。"
                GLib.idle_add(self.show_review,title,reply)
            threading.Thread(target=work,daemon=True).start()
            return
        dlg.destroy()

    def show_review(self,title,reply):
        self.api_busy=False
        self.review.set_sensitive(bool(self.doc.get("through")))
        self.notice("本地报告未更改。")
        show_text(self.host,"DeepSeek 点评 · 仅供参考",title+"\n\n"+reply)
        return False
