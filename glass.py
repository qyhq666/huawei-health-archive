"""Locally painted, cached glass backdrop and small vector navigation marks."""
import math
import cairo
from gi.repository import Gtk


def rgb(s):
    return tuple(int(s[i:i+2],16)/255 for i in (1,3,5))


def backdrop(widget,cr):
    """A small softly sampled color field keeps scrolling independent of screen size."""
    if not hasattr(widget,"sky"):
        surface=cairo.ImageSurface(cairo.FORMAT_RGB24,720,460)
        ctx=cairo.Context(surface)
        ctx.set_source_rgb(*rgb("#D9E8F7"))
        ctx.paint()
        for x,y,r,tone,opacity in [
            (20,25,340,"#ACDDFA",.88),(340,58,283,"#EEF8FF",1),
            (666,4,255,"#A8B0FB",.82),(648,225,210,"#F8D7F4",.73),
            (132,320,240,"#BCD2FE",.94),(12,445,200,"#A6E9DD",.7),
            (437,454,302,"#ACE8E7",.87),(700,428,225,"#99C1FC",.91)]:
            g=cairo.RadialGradient(x,y,0,x,y,r)
            g.add_color_stop_rgba(0,*rgb(tone),opacity)
            g.add_color_stop_rgba(1,*rgb(tone),0)
            ctx.set_source(g)
            ctx.paint()
        # Distant, soft highlights crossing the colored surface.
        for offset,alpha in ((0,.25),(23,.13),(187,.15)):
            ctx.move_to(-30,146+offset)
            ctx.curve_to(192,-65+offset,372,245+offset,750,2+offset)
            glow=cairo.LinearGradient(0,30+offset,0,167+offset)
            glow.add_color_stop_rgba(0,1,1,1,alpha)
            glow.add_color_stop_rgba(1,1,1,1,0)
            ctx.set_source(glow)
            ctx.line_to(750,490)
            ctx.line_to(-30,490)
            ctx.close_path()
            ctx.fill_preserve()
            ctx.set_source_rgba(1,1,1,alpha+.06)
            ctx.set_line_width(.65)
            ctx.stroke()
        widget.sky=surface
    cr.save()
    cr.scale(max(1,widget.get_allocated_width())/720,max(1,widget.get_allocated_height())/460)
    cr.set_source_surface(widget.sky,0,0)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()
    return False


def tab_mark(title,kind):
    tab=Gtk.Box(spacing=8)
    glyph=Gtk.DrawingArea()
    glyph.set_size_request(21,21)
    tab.pack_start(glyph,False,False,0)
    tab.pack_start(title,False,False,0)
    def draw(w,cr):
        size=min(w.get_allocated_width(),w.get_allocated_height())
        cr.translate(0,(w.get_allocated_height()-size)/2)
        cr.scale(size/24,size/24)
        cr.set_line_width(2.1)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgb(*rgb(("#255EBC","#05815F","#3C51B3","#774FC1","#AE541B","#207699")[kind]))
        def line(*pts):
            cr.move_to(*pts[0])
            for point in pts[1:]:cr.line_to(*point)
            cr.stroke()
        if kind==0:
            line((2,11),(12,2),(22,11))
            line((5,10),(5,21),(10,21),(10,15),(14,15),(14,21),(19,21),(19,10))
        elif kind==1:
            line((1,12),(6,12),(10,3),(14,21),(18,12),(23,12))
        elif kind==2:
            for x,h in [(4,9),(10,16),(16,12),(22,19)]:line((x,21),(x,21-h))
        elif kind==3:
            cr.move_to(11,2)
            cr.curve_to(5,13,14,17,22,14)
            cr.curve_to(18,27,0,21,3,10)
            cr.curve_to(4,6,6,3,11,2)
            cr.stroke()
            line((18,3),(18,8));line((15.5,5.5),(20.5,5.5))
        elif kind==4:
            cr.rectangle(3,3,18,18);cr.stroke()
            line((7,8),(12,10),(17,8));line((12,10),(14,6))
        else:
            line((3,7),(3,21),(21,21),(21,7));line((12,2),(12,15))
            line((7,10),(12,15),(17,10))
    glyph.connect("draw",draw)
    tab.show_all()
    return tab
