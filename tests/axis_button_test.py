"""坐标轴 ▲▼ ◀▶ 按钮：整个圆角框都能点中，Y 轴按钮在坐标轴栏垂直正中，不和刻度数字重叠。
用法：QT_QPA_PLATFORM=offscreen python tests/axis_button_test.py . <file.abf>"""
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

w = av.MainWindow(); w.resize(1300, 760); w.show()
w.open_files([sys.argv[2]]); QtTest.QTest.qWait(400)
v = w.view()
L = QtCore.Qt.LeftButton

def click(pw, scene_pt):
    vp = pw.viewport()
    pos = pw.mapFromScene(scene_pt)
    for typ, b, bs in ((QtCore.QEvent.MouseMove, QtCore.Qt.NoButton, QtCore.Qt.NoButton),
                       (QtCore.QEvent.MouseButtonPress, L, L), (QtCore.QEvent.MouseButtonRelease, L, QtCore.Qt.NoButton)):
        QtWidgets.QApplication.sendEvent(vp, QtGui.QMouseEvent(typ, QtCore.QPointF(pos), QtCore.QPointF(vp.mapToGlobal(pos)), b, bs, QtCore.Qt.NoModifier))
    QtTest.QTest.qWait(40)

for ch, (pw, p) in enumerate(zip(v.plot_widgets, v.plots)):
    ax = p.getAxis("left")
    up, down = ax._buttons
    r = ax.sceneBoundingRect() if not ax.grid else ax.mapRectToScene(ax.mapRectFromParent(ax.geometry()))
    ur, dr = up.sceneBoundingRect(), down.sceneBoundingRect()
    check(ur.width() >= 22 and ur.height() >= 20, f"ch{ch} button is at least 22×20", f"{ur.width():.0f}×{ur.height():.0f}")
    mid = (ur.top() + dr.bottom()) / 2
    check(abs(mid - r.center().y()) < 2, f"ch{ch} ▲▼ centred on the axis column", f"{mid:.1f} vs {r.center().y():.1f}")
    # 刻度数字的最左端（取 pyqtgraph 实际排好的位置）不能压到按钮；把 Y 范围设成以 -1000 / -12.345 为中心再看
    for c, h in ((-1000.0, 3000.0), (-12.345, 37.0), (0.0, 3.0), (-0.0105, 0.0006), (-12345.0, 3.0)):
        p.vb.setYRange(c - h, c + h, padding=0)
        QtTest.QTest.qWait(30)
        img = QtGui.QImage(10, 10, QtGui.QImage.Format_ARGB32)
        qp = QtGui.QPainter(img)
        specs = ax.generateDrawSpecs(qp)
        qp.end()
        texts = specs[2] if specs else []
        left = min((rect.left() for rect, flags, text in texts), default=1e9)
        btn_right = max(b.mapRectToParent(b.boundingRect()).right() for b in (up, down))
        check(btn_right + 2 <= left, f"ch{ch} buttons clear of tick labels around {c:g}",
              f"button right {btn_right:.0f}, labels from {left:.0f} ({[t for _, _, t in texts][:4]})")
    # 点圆角框的四个角附近（离三角形较远）也要触发
    for name, btn, f in (("up", up, 0.5), ("down", down, 2.0)):
        br = btn.sceneBoundingRect()
        for corner in (br.topLeft() + QtCore.QPointF(2, 2), br.bottomRight() - QtCore.QPointF(2, 2)):
            y0 = p.vb.viewRange()[1]
            click(pw, corner)
            y1 = p.vb.viewRange()[1]
            ratio = (y1[1] - y1[0]) / (y0[1] - y0[0])
            check(abs(ratio - f) < 1e-6, f"ch{ch} {name} corner click zooms ×{1 / f:g}", f"ratio {ratio:.4f}")
last_pw, last = v.plot_widgets[-1], v.plots[-1]
left, right = last.getAxis("bottom")._buttons
check(left.isVisible() and right.isVisible(), "◀▶ visible on the bottom plot")
x0 = v.plots[0].vb.viewRange()[0]
click(last_pw, right.sceneBoundingRect().center())
x1 = v.plots[0].vb.viewRange()[0]
check(np.isclose(x1[0], x0[0]) and np.isclose(x1[1] - x1[0], (x0[1] - x0[0]) * 0.5), "▶ zooms X ×2 keeping the left edge")
print("FAILS:", len(fails))
sys.exit(1 if fails else 0)
