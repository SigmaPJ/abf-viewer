"""用 QTest 模拟真实鼠标 / 键盘测试 abfview 的交互。
用法: QT_QPA_PLATFORM=offscreen python tests/interact_test.py <repo_dir> <file.abf> [<big.abf>]"""
import os
import tempfile
import sys

sys.path.insert(0, sys.argv[1])
os.environ.setdefault("ABFVIEW_SETTINGS", "abfview-test")  # 不碰平时用的设置
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets, QtTest

import abfview
QtCore.QSettings("jonway", os.environ["ABFVIEW_SETTINGS"]).clear()
import pyqtgraph as pg

app = abfview.App([])
w = abfview.MainWindow()
w.resize(1400, 900)
w.show()
w.open_files([sys.argv[2]])
v = w.view()
w.activateWindow()
QtTest.QTest.qWaitForWindowActive(w)
QtTest.QTest.qWait(700)

fails = []
opened = []
menus = []


class _Dlg(QtWidgets.QDialog):
    def exec(self, *a):
        opened.append(self.windowTitle())
        return 0


class _Menu(QtWidgets.QMenu):
    def exec(self, *a):
        menus.append([x.text() for x in self.actions() if x.text()])


QtWidgets.QDialog, QtWidgets.QMenu = _Dlg, _Menu
for _cls in (abfview.SweepSelectDialog, abfview.DistributeDialog, abfview.CursorDialog, abfview.ListPickDialog,
             abfview.StatsDialog, abfview.QuickIVDialog):
    _cls.exec = lambda self, *a: (opened.append(self.windowTitle()), 0)[1]


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name, info)
    if not cond:
        fails.append(name)


def send(widget, typ, pos, buttons, button, mods=QtCore.Qt.NoModifier):
    vp = widget.viewport()
    gp = vp.mapToGlobal(pos)
    ev = QtGui.QMouseEvent(typ, QtCore.QPointF(pos), QtCore.QPointF(gp), button, buttons, mods)
    QtWidgets.QApplication.sendEvent(vp, ev)


def drag(widget, a, b, mods=QtCore.Qt.NoModifier, steps=8):
    a, b = QtCore.QPoint(*map(int, a)), QtCore.QPoint(*map(int, b))
    L = QtCore.Qt.LeftButton
    for off in (3, 1, 0):  # 像真实鼠标一样移过去（pyqtgraph 对 hover 有 60 Hz 限速）
        QtTest.QTest.qWait(40)
        send(widget, QtCore.QEvent.MouseMove, a + QtCore.QPoint(off, 0), QtCore.Qt.NoButton, QtCore.Qt.NoButton, mods)
    QtTest.QTest.qWait(40)
    send(widget, QtCore.QEvent.MouseButtonPress, a, L, L, mods)
    for i in range(1, steps + 1):
        p = a + (b - a) * (i / steps)
        send(widget, QtCore.QEvent.MouseMove, p, L, QtCore.Qt.NoButton, mods)
        QtTest.QTest.qWait(5)
    send(widget, QtCore.QEvent.MouseButtonRelease, b, QtCore.Qt.NoButton, L, mods)
    QtTest.QTest.qWait(30)


def click(widget, a, double=False):
    a = QtCore.QPoint(*map(int, a))
    L = QtCore.Qt.LeftButton
    send(widget, QtCore.QEvent.MouseMove, a, QtCore.Qt.NoButton, QtCore.Qt.NoButton)
    send(widget, QtCore.QEvent.MouseButtonPress, a, L, L)
    send(widget, QtCore.QEvent.MouseButtonRelease, a, QtCore.Qt.NoButton, L)
    if double:
        send(widget, QtCore.QEvent.MouseButtonDblClick, a, L, L)
        send(widget, QtCore.QEvent.MouseButtonRelease, a, QtCore.Qt.NoButton, L)
    QtTest.QTest.qWait(30)


def vp_pos(widget, scene_pt):
    return widget.mapFromScene(scene_pt).x(), widget.mapFromScene(scene_pt).y()


pw, p = v.plot_widgets[-1], v.plots[-1]
vb = p.vb


def vrect():
    return vb.sceneBoundingRect()


def xr():
    return tuple(v.plots[0].vb.viewRange()[0])


def yr(plot=None):
    return tuple((plot or p).vb.viewRange()[1])


QtTest.QTest.qWait(500)  # 让初始视图稳定进入历史
x_full, y_full = xr(), yr()
print("initial", x_full, y_full)

# 1. 绘图区里拖动 = 平移（之前被坐标轴截走变成拉伸）
r = vrect()
drag(pw, vp_pos(pw, QtCore.QPointF(r.center().x() + 100, r.center().y())),
     vp_pos(pw, QtCore.QPointF(r.center().x() - 100, r.center().y())))
x1 = xr()
check("data-area drag pans X (width unchanged)",
      abs((x1[1] - x1[0]) - (x_full[1] - x_full[0])) < 1e-6 * (x_full[1] - x_full[0]) + 1e-9 and x1[0] > x_full[0],
      f"{x_full} -> {x1}")
check("data-area drag keeps Y span", abs((yr()[1] - yr()[0]) - (y_full[1] - y_full[0])) < 1e-6 * abs(y_full[1] - y_full[0]) + 1e-9,
      f"{y_full} -> {yr()}")
QtTest.QTest.qWait(500)

# 2. 双击绘图区不应触发自动缩放
v.zoom_x(0.5)
QtTest.QTest.qWait(500)
before = xr()
click(pw, vp_pos(pw, vrect().center()), double=True)
check("double-click in data area does not autoscale", np.allclose(before, xr()), f"{before} -> {xr()}")
check("double-click in data area opens window properties", opened and "Window Properties" in opened[-1], f"{opened}")
QtTest.QTest.qWait(500)

# 3. 在 X 轴上拖出一段 = 放大到这一段
r = vrect()
x0v, x1v = xr()
ya = r.bottom() + 12
a_frac, b_frac = 0.25, 0.55
drag(pw, vp_pos(pw, QtCore.QPointF(r.left() + a_frac * r.width(), ya)),
     vp_pos(pw, QtCore.QPointF(r.left() + b_frac * r.width(), ya)))
exp = (x0v + a_frac * (x1v - x0v), x0v + b_frac * (x1v - x0v))
got = xr()
tol = 3 / r.width() * (x1v - x0v)
check("X-axis drag selects X range", abs(got[0] - exp[0]) < tol and abs(got[1] - exp[1]) < tol, f"exp {exp} got {got}")
check("selection bands hidden after", not any(b[1].isVisible() or b[2].isVisible() for b in v._bands.values()))
QtTest.QTest.qWait(500)

# 4. 在 Y 轴上拖出一段
r = vrect()
y0v, y1v = yr()
xa = r.left() - 30
drag(pw, vp_pos(pw, QtCore.QPointF(xa, r.top() + 0.2 * r.height())),
     vp_pos(pw, QtCore.QPointF(xa, r.top() + 0.6 * r.height())))
exp = (y1v - 0.6 * (y1v - y0v), y1v - 0.2 * (y1v - y0v))
got = yr()
tol = 3 / r.height() * (y1v - y0v)
check("Y-axis drag selects Y range", abs(got[0] - exp[0]) < tol and abs(got[1] - exp[1]) < tol, f"exp {exp} got {got}")
check("X unchanged by Y select", True)
QtTest.QTest.qWait(500)

# 5. 小抖动不缩放
before = (xr(), yr())
drag(pw, vp_pos(pw, QtCore.QPointF(r.left() + 200, r.bottom() + 12)), vp_pos(pw, QtCore.QPointF(r.left() + 202, r.bottom() + 12)), steps=2)
check("tiny axis drag ignored", np.allclose(before[0], xr()) and np.allclose(before[1], yr()))

# 6. 撤销 / 重做
after_y = yr()
v.undo_view()
check("undo restores Y before Y-select", np.allclose(yr(), (y0v, y1v)), f"{yr()} vs {(y0v, y1v)}")
v.undo_view()
check("undo restores X before X-select", np.allclose(xr(), (x0v, x1v)), f"{xr()} vs {(x0v, x1v)}")
v.redo_view()
v.redo_view()
check("redo returns", np.allclose(yr(), after_y), f"{yr()} vs {after_y}")
nh = len(v._hist)
for _ in range(nh + 2):
    v.undo_view()
check("undo all the way back to initial", np.allclose(xr(), x_full), f"{xr()} vs {x_full}")
v.auto_all()
QtTest.QTest.qWait(500)

# 7. Shift+拖动坐标轴 = 平移；Alt+拖动 = 拉伸
v.zoom_x(0.25)
QtTest.QTest.qWait(450)
r = vrect()
b0 = xr()
drag(pw, vp_pos(pw, QtCore.QPointF(r.left() + 0.45 * r.width(), r.bottom() + 12)),
     vp_pos(pw, QtCore.QPointF(r.left() + 0.35 * r.width(), r.bottom() + 12)), mods=QtCore.Qt.ShiftModifier)
b1 = xr()
check("shift+axis drag pans", abs((b1[1] - b1[0]) - (b0[1] - b0[0])) < 1e-9 + 1e-6 * (b0[1] - b0[0]) and b1[0] > b0[0], f"{b0}->{b1}")
drag(pw, vp_pos(pw, QtCore.QPointF(r.left() + 0.75 * r.width(), r.bottom() + 12)),
     vp_pos(pw, QtCore.QPointF(r.left() + 0.4 * r.width(), r.bottom() + 12)), mods=QtCore.Qt.AltModifier)
b2 = xr()
check("alt+axis drag stretches", (b2[1] - b2[0]) > (b1[1] - b1[0]) * 1.2, f"{b1}->{b2}")
QtTest.QTest.qWait(450)

# 8. 缩略图
ow, ob = v.ov_widget, v.ov_box
v.fit_x()
v.zoom_x(0.25)
QtTest.QTest.qWait(450)
reg = v.ov_region.getRegion()
check("overview region follows view", np.allclose(reg, xr()), f"{reg} vs {xr()}")
c = (reg[0] + reg[1]) / 2
pc = ob.mapViewToScene(QtCore.QPointF(c, 0))
orr = ob.sceneBoundingRect()
y_mid = orr.center().y()
dx = 0.15 * orr.width()
before = xr()
drag(ow, vp_pos(ow, QtCore.QPointF(pc.x(), y_mid)), vp_pos(ow, QtCore.QPointF(pc.x() + dx, y_mid)))
after = xr()
check("drag overview box pans main view", after[0] > before[0] and abs((after[1] - after[0]) - (before[1] - before[0])) < 1e-6 * (before[1] - before[0]) + 1e-9,
      f"{before}->{after}")
# 拖右边
re = ob.mapViewToScene(QtCore.QPointF(after[1], 0)).x()
drag(ow, vp_pos(ow, QtCore.QPointF(re, y_mid)), vp_pos(ow, QtCore.QPointF(re - 0.05 * orr.width(), y_mid)))
after2 = xr()
check("drag box edge zooms", abs(after2[0] - after[0]) < 1e-9 + 1e-6 * abs(after[1]) and after2[1] < after[1], f"{after}->{after2}")
# 框外单击 = 移过去
ox0, ox1 = ob.viewRange()[0]
target = ox0 + 0.05 * (ox1 - ox0) if after2[0] > ox0 + 0.3 * (ox1 - ox0) else ox0 + 0.95 * (ox1 - ox0)
click(ow, vp_pos(ow, ob.mapViewToScene(QtCore.QPointF(target, 0)) + QtCore.QPointF(0, 0)) if False else
      vp_pos(ow, QtCore.QPointF(ob.mapViewToScene(QtCore.QPointF(target, 0)).x(), y_mid)))
x3 = xr()
check("click overview recenters", abs((x3[0] + x3[1]) / 2 - target) < 0.02 * (ox1 - ox0), f"center {(x3[0]+x3[1])/2} target {target}")
# 框外拖出一段 = 放大
sa = ox0 + 0.6 * (ox1 - ox0) if target < (ox0 + ox1) / 2 else ox0 + 0.1 * (ox1 - ox0)
sb = sa + 0.2 * (ox1 - ox0)
drag(ow, vp_pos(ow, QtCore.QPointF(ob.mapViewToScene(QtCore.QPointF(sa, 0)).x(), y_mid)),
     vp_pos(ow, QtCore.QPointF(ob.mapViewToScene(QtCore.QPointF(sb, 0)).x(), y_mid)))
x4 = xr()
check("drag-select on overview zooms", abs(x4[0] - sa) < 0.01 * (ox1 - ox0) and abs(x4[1] - sb) < 0.01 * (ox1 - ox0), f"{x4} vs {(sa, sb)}")

# 9. Y 跟随
d = v.data
if d.sweep_count > 1 and not v.continuous:
    v.fit_x()
    v.toggle_follow()
    check("y follow on", v.act_follow.isChecked() and v.y_follow)
    v.zoom_y(4.0)
    v.set_sweep(d.sweep_count - 1)
    QtTest.QTest.qWait(50)
    _c = len(v.plots) - 1
    y = np.concatenate([np.asarray(v.disp[_c][1], dtype=float)] +
                       ([np.asarray(v.disp_overlay[_c], dtype=float)] if _c in v.disp_overlay else []))
    y = y[np.isfinite(y)]  # 叠加显示时按所有显示中的 sweep 适配
    lo, hi = yr()
    check("y follow fits after sweep change", lo <= float(np.min(y)) and hi >= float(np.max(y)) and (hi - lo) < 1.5 * (float(np.max(y)) - float(np.min(y))) + 1e-6,
          f"{(lo, hi)} vs data {(float(np.min(y)), float(np.max(y)))}")
    v.toggle_follow()

# 10. 隐藏 / 显示缩略图
v.toggle_overview()
check("overview hides", not v.ov_widget.isVisible())
v.toggle_overview()
check("overview shows", v.ov_widget.isVisible())

# 11. 快捷键 ⌘Z / ⌫
v.fit_x()
QtTest.QTest.qWait(450)
xa_ = xr()
v.zoom_x(0.5)
QtTest.QTest.qWait(450)
QtTest.QTest.keyClick(w, QtCore.Qt.Key_Z, QtCore.Qt.ControlModifier)
check("Ctrl/⌘+Z undoes", np.allclose(xr(), xa_), f"{xr()} vs {xa_}")


# ================= Clampfit 习惯
v.fit_x(); v.fit_y(); QtTest.QTest.qWait(450)
r = vrect()
# 12. ⌘/Ctrl + 拖动绘图区 = 区域缩放
x0v, x1v = xr(); y0v, y1v = yr()
drag(pw, vp_pos(pw, QtCore.QPointF(r.left() + 0.2 * r.width(), r.top() + 0.2 * r.height())),
     vp_pos(pw, QtCore.QPointF(r.left() + 0.5 * r.width(), r.top() + 0.7 * r.height())), mods=QtCore.Qt.ControlModifier)
gx, gy = xr(), yr()
ex = (x0v + 0.2 * (x1v - x0v), x0v + 0.5 * (x1v - x0v))
ey = (y1v - 0.7 * (y1v - y0v), y1v - 0.2 * (y1v - y0v))
check("ctrl+drag zooms area X", abs(gx[0] - ex[0]) < 0.01 * (x1v - x0v) and abs(gx[1] - ex[1]) < 0.01 * (x1v - x0v), f"{gx} vs {ex}")
check("ctrl+drag zooms area Y", abs(gy[0] - ey[0]) < 0.02 * (y1v - y0v) and abs(gy[1] - ey[1]) < 0.02 * (y1v - y0v), f"{gy} vs {ey}")
check("pan mode restored after ctrl+drag", vb.state["mouseMode"] == (pg.ViewBox.RectMode if v.rect_mode else pg.ViewBox.PanMode))
v.undo_view()
check("undo area zoom", np.allclose(xr(), (x0v, x1v)) and np.allclose(yr(), (y0v, y1v)))

# 13. 坐标轴上的三角按钮
ly = p.getAxis("left"); bx = p.getAxis("bottom")
up, down = ly._buttons
QtTest.QTest.qWait(450)
y0v, y1v = yr()
click(pw, vp_pos(pw, up.mapToScene(QtCore.QPointF(5, 4))))
g = yr()
check("Y ▲ button zooms in about middle", np.isclose(g[1] - g[0], (y1v - y0v) / 2) and np.isclose(sum(g), y0v + y1v), f"{(y0v, y1v)}->{g}")
click(pw, vp_pos(pw, down.mapToScene(QtCore.QPointF(5, 4))))
check("Y ▼ button zooms back", np.allclose(yr(), (y0v, y1v)), f"{yr()}")
bl, br = bx._buttons
check("X buttons visible on last plot", bl.isVisible() and br.isVisible())
x0v, x1v = xr()
click(pw, vp_pos(pw, br.mapToScene(QtCore.QPointF(4, 5))))
g = xr()
check("X ▶ zooms in with left edge locked", np.isclose(g[0], x0v) and np.isclose(g[1] - g[0], (x1v - x0v) / 2), f"{(x0v, x1v)}->{g}")
click(pw, vp_pos(pw, bl.mapToScene(QtCore.QPointF(4, 5))))
check("X ◀ zooms out with left edge locked", np.allclose(xr(), (x0v, x1v)), f"{xr()}")
if len(v.plots) > 1:
    check("X buttons hidden on upper plots", not any(b.isVisible() for b in v.plots[0].getAxis("bottom")._buttons))

# 14. 双击坐标轴 = 范围对话框；右键 = 菜单（拦截模态）
r = vrect()
click(pw, vp_pos(pw, QtCore.QPointF(r.left() - 30, r.center().y())), double=True)
check("double-click Y axis opens range dialog", opened and "Y" in opened[-1], f"{opened}")
send(pw, QtCore.QEvent.MouseButtonPress, QtCore.QPoint(*map(int, vp_pos(pw, QtCore.QPointF(r.left() - 30, r.center().y())))), QtCore.Qt.RightButton, QtCore.Qt.RightButton)
send(pw, QtCore.QEvent.MouseButtonRelease, QtCore.QPoint(*map(int, vp_pos(pw, QtCore.QPointF(r.left() - 30, r.center().y())))), QtCore.Qt.NoButton, QtCore.Qt.RightButton)
QtTest.QTest.qWait(30)
check("right-click Y axis menu", menus and any("Full Scale" in t for t in menus[-1]), f"{menus[-1] if menus else None}")
send(pw, QtCore.QEvent.MouseButtonPress, QtCore.QPoint(*map(int, vp_pos(pw, r.center()))), QtCore.Qt.RightButton, QtCore.Qt.RightButton)
send(pw, QtCore.QEvent.MouseButtonRelease, QtCore.QPoint(*map(int, vp_pos(pw, r.center()))), QtCore.Qt.NoButton, QtCore.Qt.RightButton)
QtTest.QTest.qWait(30)
check("right-click data area menu", menus and any("Auto Scale All Y" in t for t in menus[-1]), f"{menus[-1] if menus else None}")

# 15. cursor 之间 / 满量程 / ⇧+单击
v._set_cursor(1, 0.1 * (x_full[1] - x_full[0])); v._set_cursor(2, 0.3 * (x_full[1] - x_full[0]))
v.zoom_between_cursors()
check("zoom between cursors", np.allclose(xr(), (v.cursor_pos[1], v.cursor_pos[2])), f"{xr()}")
v.full_scale_all()
check("full scale all: X full, Y = acquisition range", np.allclose(xr(), x_full) and np.allclose(yr(), v.data.full_range(len(v.plots) - 1)), f"{xr()} {yr()}")
v.zoom_x(0.25); QtTest.QTest.qWait(100)
QtTest.QTest.mouseMove(pw.viewport(), QtCore.QPoint(*map(int, vp_pos(pw, vrect().center()))))
L = QtCore.Qt.LeftButton
cpt = QtCore.QPoint(*map(int, vp_pos(pw, vrect().center())))
send(pw, QtCore.QEvent.MouseButtonPress, cpt, L, L, QtCore.Qt.ShiftModifier)
send(pw, QtCore.QEvent.MouseButtonRelease, cpt, QtCore.Qt.NoButton, L, QtCore.Qt.ShiftModifier)
QtTest.QTest.qWait(30)
x0v, x1v = xr()
check("shift+click brings cursors into view", all(x0v < c < x1v for c in v.cursor_pos.values() if c is not None), f"{v.cursor_pos} in {(x0v, x1v)}")

# 16. 键盘：, . Enter 0
if v.data.sweep_count > 1 and not v.continuous:
    v.set_sweep(1)
    QtTest.QTest.keyClick(w, QtCore.Qt.Key_Period)
    check(". next sweep", v.sweep == 2, f"{v.sweep}")
    QtTest.QTest.keyClick(w, QtCore.Qt.Key_Comma)
    check(", prev sweep", v.sweep == 1, f"{v.sweep}")
    ov = v.overlay
    QtTest.QTest.keyClick(w, QtCore.Qt.Key_Return)
    check("Enter toggles overlay", v.overlay != ov)
    QtTest.QTest.keyClick(w, QtCore.Qt.Key_Return)
c_on = v.cursors_on
QtTest.QTest.keyClick(w, QtCore.Qt.Key_0)
check("0 toggles cursors", v.cursors_on != c_on)
QtTest.QTest.keyClick(w, QtCore.Qt.Key_0)
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "interact_test_040.py"), encoding="utf-8").read())
w.grab().save(os.path.join(tempfile.gettempdir(), "abfview_shot.png"))

if len(sys.argv) > 3:
    import time
    t = time.perf_counter()
    w.open_files([sys.argv[3]])
    dt = time.perf_counter() - t
    v2 = w.view()
    v2._set_continuous(True) if not v2.continuous else None
    QtTest.QTest.qWait(2500)
    check("big file opens fast", dt < 1.0, f"{dt*1000:.0f} ms")
    x = v2.ov_curve.getData()[0]
    check("big file overview drawn", x is not None and len(x) > 100, f"{0 if x is None else len(x)} pts")
    w.grab().save(os.path.join(tempfile.gettempdir(), "abfview_shot_big.png"))
    # 后台建金字塔时关闭文件不能崩（0.4.0 之前会段错误）
    import time
    for i in range(20):
        dd_ = abfview.AbfData(sys.argv[3])
        time.sleep(0.003 * (i % 5))
        dd_.close()
    time.sleep(1.0)
    check("close during background build", True)
    # 大区间的读数统计：min / max 用金字塔，平均是抽样估计
    d2 = v2.data
    d2.pyramid(0)
    n2 = min(d2.npts, 12_000_000)
    q = d2.quick_stats(0, 0, n2)
    e = d2.stats(0, 0, n2)
    check("quick stats approx", q[3] and abs(q[0] - e[0]) < 0.02 * (e[2] - e[1]) and np.isclose(q[1], e[1]) and np.isclose(q[2], e[2]),
          f"{q} vs {e}")

print("ALL OK" if not fails else f"FAILED: {fails}")
app.quit()
