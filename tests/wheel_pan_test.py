"""滚轮 / 触控板平移、⌘+滚轮缩放、按住空格拖动平移（手形光标）、⌥ 方向键平移。
用法：QT_QPA_PLATFORM=offscreen python tests/wheel_pan_test.py . <file.abf>"""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ["ABFVIEW_SETTINGS"] = "abfview-test"
sys.path.insert(0, sys.argv[1])
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets, QtTest
import abfview as av
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
fails = []
def check(c, msg, info=""):
    print(("ok  " if c else "FAIL"), msg, info)
    if not c: fails.append(msg)

w = av.MainWindow(); w.resize(1400, 800); w.show(); w.activateWindow()
QtTest.QTest.qWaitForWindowActive(w)
w.open_files([sys.argv[2]]); QtTest.QTest.qWait(500)
v = w.view(); pw, vb = v.plot_widgets[0], v.plots[0].vb
v.auto_all(); QtTest.QTest.qWait(100)
v.zoom_x(0.5); QtTest.QTest.qWait(100)

def center():
    c = pw.mapFromScene(vb.sceneBoundingRect().center())
    return QtCore.QPointF(c)

def wheel(pos, angle=QtCore.QPoint(0, 0), pixel=QtCore.QPoint(0, 0), mods=QtCore.Qt.NoModifier):
    vp = pw.viewport()
    ev = QtGui.QWheelEvent(pos, QtCore.QPointF(vp.mapToGlobal(pos.toPoint())), pixel, angle,
                           QtCore.Qt.NoButton, mods, QtCore.Qt.NoScrollPhase, False)
    QtWidgets.QApplication.sendEvent(vp, ev)
    QtTest.QTest.qWait(30)

def ranges():
    return tuple(vb.viewRange()[0]), tuple(vb.viewRange()[1])

def send(typ, pos, buttons, button, mods=QtCore.Qt.NoModifier):
    vp = pw.viewport()
    ev = QtGui.QMouseEvent(typ, QtCore.QPointF(pos), QtCore.QPointF(vp.mapToGlobal(pos)), button, buttons, mods)
    QtWidgets.QApplication.sendEvent(vp, ev)

L = QtCore.Qt.LeftButton
def drag(a, b, during=None, steps=8):
    a, b = QtCore.QPoint(*map(int, a)), QtCore.QPoint(*map(int, b))
    for off in (3, 1, 0):
        QtTest.QTest.qWait(40)
        send(QtCore.QEvent.MouseMove, a + QtCore.QPoint(off, 0), QtCore.Qt.NoButton, QtCore.Qt.NoButton)
    QtTest.QTest.qWait(40)
    send(QtCore.QEvent.MouseButtonPress, a, L, L)
    for i in range(1, steps + 1):
        send(QtCore.QEvent.MouseMove, a + (b - a) * (i / steps), L, QtCore.Qt.NoButton)
        QtTest.QTest.qWait(5)
        if during and i == steps // 2:
            during()
    send(QtCore.QEvent.MouseButtonRelease, b, QtCore.Qt.NoButton, L)
    QtTest.QTest.qWait(30)

def cursor_shape():
    c = QtWidgets.QApplication.overrideCursor()
    return None if c is None else c.shape()

# 1. 鼠标滚轮往上一格：Y 上移 10%，X 不变，不缩放
(x0, y0) = ranges()
wheel(center(), angle=QtCore.QPoint(0, 120))
(x1, y1) = ranges()
h = y0[1] - y0[0]
check(np.allclose(x1, x0), "vertical wheel leaves X alone")
check(abs((y1[0] - y0[0]) - 0.1 * h) < 1e-6 * max(1, abs(h)) and abs((y1[1] - y1[0]) - h) < 1e-9 * max(1, abs(h)),
      "wheel up pans Y up 10% without zoom", f"{y0} -> {y1}")
wheel(center(), angle=QtCore.QPoint(0, -120))
check(np.allclose(ranges()[1], y0), "wheel down pans back")
# 2. 触控板：按像素，左右 = X
(x0, y0) = ranges()
wheel(center(), pixel=QtCore.QPoint(-50, 0), angle=QtCore.QPoint(-50, 0))
(x1, y1) = ranges()
px = vb.viewPixelSize()[0]
check(abs((x1[0] - x0[0]) - 50 * px) < 1e-6 * max(1, abs(x0[1] - x0[0])) and np.allclose(y1, y0),
      "trackpad sideways pans X by the finger distance", f"{x1[0] - x0[0]:.6g} vs {50 * px:.6g}")
# 3. ⇧ + 滚轮（Windows / Linux 上不会自动变成横向）= X
(x0, y0) = ranges()
wheel(center(), angle=QtCore.QPoint(0, -120), mods=QtCore.Qt.ShiftModifier)
(x1, y1) = ranges()
check(x1[0] > x0[0] and np.allclose(y1, y0) and np.isclose(x1[1] - x1[0], x0[1] - x0[0]), "shift+wheel pans X")
# 4. ⌘ / Ctrl + 滚轮 = 缩放
(x0, y0) = ranges()
wheel(center(), angle=QtCore.QPoint(0, 120), mods=QtCore.Qt.ControlModifier)
(x1, y1) = ranges()
check((x1[1] - x1[0]) < (x0[1] - x0[0]) * 0.999, "cmd+wheel zooms in", f"{x0} -> {x1}")
# 5. 在坐标轴上滚动：只平移该轴
ax = v.plots[0].getAxis("left")
r = vb.sceneBoundingRect()
(x0, y0) = ranges()
wheel(QtCore.QPointF(pw.mapFromScene(QtCore.QPointF(r.left() - 30, r.center().y()))), angle=QtCore.QPoint(0, 120))
(x1, y1) = ranges()
check(np.allclose(x1, x0) and y1[0] > y0[0] and np.isclose(y1[1] - y1[0], y0[1] - y0[0]), "wheel on Y axis pans Y only")
last = v.plots[-1]; lpw, lvb = v.plot_widgets[-1], last.vb
lr = lvb.sceneBoundingRect()
(x0, y0) = ranges()
pos = QtCore.QPointF(lpw.mapFromScene(QtCore.QPointF(lr.center().x(), lr.bottom() + 12)))
vp = lpw.viewport()
QtWidgets.QApplication.sendEvent(vp, QtGui.QWheelEvent(pos, QtCore.QPointF(vp.mapToGlobal(pos.toPoint())), QtCore.QPoint(),
                                 QtCore.QPoint(0, -120), QtCore.Qt.NoButton, QtCore.Qt.NoModifier, QtCore.Qt.NoScrollPhase, False))
QtTest.QTest.qWait(30)
(x1, y1) = ranges()
check(x1[0] > x0[0] and np.isclose(x1[1] - x1[0], x0[1] - x0[0]), "wheel down on X axis moves later in time, no zoom", f"{x0} -> {x1}")
# 6. 按住空格：张开的手；拖动：握拳、平移（框选模式下也是）；松开空格：恢复
if not v.rect_mode:
    v.toggle_rect()
check(v.rect_mode, "rect (box zoom) mode on")
QtTest.QTest.keyPress(w, QtCore.Qt.Key_Space)
check(av.DataBox.space_pan and cursor_shape() == QtCore.Qt.OpenHandCursor, "space held -> open hand", f"{cursor_shape()}")
(x0, y0) = ranges()
c = center().toPoint()
seen = []
drag((c.x(), c.y()), (c.x() - 120, c.y() + 40), during=lambda: seen.append(cursor_shape()))
(x1, y1) = ranges()
check(seen and seen[0] == QtCore.Qt.ClosedHandCursor, "dragging -> closed hand", f"{seen}")
check(x1[0] > x0[0] and np.isclose(x1[1] - x1[0], x0[1] - x0[0]), "space+drag pans X even in rect mode", f"{x0} -> {x1}")
check(cursor_shape() == QtCore.Qt.OpenHandCursor, "after drag, still open hand while space held")
QtTest.QTest.keyRelease(w, QtCore.Qt.Key_Space)
check(not av.DataBox.space_pan and cursor_shape() is None, "space released -> normal cursor")
v.toggle_rect()
# 普通拖动（平移模式）也是握拳
seen = []
drag((c.x(), c.y()), (c.x() + 80, c.y()), during=lambda: seen.append(cursor_shape()))
check(seen and seen[0] == QtCore.Qt.ClosedHandCursor and cursor_shape() is None, "plain pan drag shows closed hand, then resets")
# 7. 输入框里的空格照常输入
le = QtWidgets.QLineEdit(w); le.show(); le.setFocus(); QtTest.QTest.qWait(20)
QtTest.QTest.keyClick(le, QtCore.Qt.Key_Space)
check(le.text() == " " and not av.DataBox.space_pan, "space still types in a line edit")
le.deleteLater(); w.activateWindow(); pw.setFocus(); QtTest.QTest.qWait(20)
# 8. ⌥↑ / ⌥↓ / ⌥← / ⌥→
v._set_active_cursor(None)
(x0, y0) = ranges()
yA = tuple(v.plots[v.active_ch].vb.viewRange()[1])
QtTest.QTest.keyClick(w, QtCore.Qt.Key_Up, QtCore.Qt.AltModifier); QtTest.QTest.qWait(30)
yB = tuple(v.plots[v.active_ch].vb.viewRange()[1])
check(yB[0] > yA[0] and np.isclose(yB[1] - yB[0], yA[1] - yA[0]), "alt+up pans active channel up", f"{yA} -> {yB}")
QtTest.QTest.keyClick(w, QtCore.Qt.Key_Right, QtCore.Qt.AltModifier); QtTest.QTest.qWait(30)
(x1, _) = ranges()
check(abs((x1[0] - x0[0]) - 0.25 * (x0[1] - x0[0])) < 1e-6 * max(1, x0[1] - x0[0]), "alt+right pans X by a quarter screen")
print("FAILS:", len(fails))
sys.exit(1 if fails else 0)
