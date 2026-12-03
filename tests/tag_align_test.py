"""N / ⇧N：跳到下一个 / 上一个 tag 并停在同一屏幕位置。
用法：QT_QPA_PLATFORM=offscreen python tests/tag_align_test.py . <有 tag 的 abf>..."""
import os, sys, numpy as np
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ["ABFVIEW_SETTINGS"] = "abfview-test"
sys.path.insert(0, sys.argv[1])
import abfview as av
from PySide6 import QtWidgets, QtTest, QtCore
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
fails = []
def check(c, msg):
    print(("ok  " if c else "FAIL"), msg)
    if not c: fails.append(msg)

w = av.MainWindow(); w.resize(1400, 800); w.show()
act = {a.text(): a for a in w.findChildren(av.QtGui.QAction)}
nxt, prv = act["下一个 tag，停在同一屏幕位置"], act["上一个 tag，停在同一屏幕位置"]
check(nxt.shortcut().toString() == "N" and prv.shortcut().toString() == "Shift+N", "N / Shift+N on menu")
for path in sys.argv[2:]:
    w.open_files([path]); app.processEvents()
    v = w.view(); d = v.data; n = len(v.abf.tagComments)
    print("==", os.path.basename(path), d.sweep_count, "sweeps", n, "tags")
    i = min(3, n - 2)
    v.jump_to_tag(i)
    if not v.continuous and d.sweep_count > 1:
        check(v.sweep == d.tag_pos[i][0], "jump_to_tag sets sweep")
    x0, x1 = v.plots[0].vb.viewRange()[0]
    xi = v._tag_x(i)
    # 把视野放成 tag 在 30% 的位置、宽度为 tag 间距的一半左右
    gap = abs((v._tag_x(i + 1) if v._tag_x(i + 1) is not None else xi + 1) - xi) or 1.0
    W = max(min(gap * 0.6, (x1 - x0)), 1e-3)
    v.plots[0].setXRange(xi - 0.3 * W, xi + 0.7 * W, padding=0); app.processEvents()
    a0, a1 = v.plots[0].vb.viewRange()[0]; off = xi - a0
    v._set_cursor(1, xi + 0.1 * W)           # 视野内
    v._set_cursor(3, a0 - 5 * W)              # 视野外
    c3 = v.cursor_pos[3]
    nxt.trigger(); app.processEvents()
    b0, b1 = v.plots[0].vb.viewRange()[0]
    xj = v._tag_x(i + 1)
    check(v._current_tag == i + 1, f"current tag -> {i + 2}")
    check(xj is not None and abs((xj - b0) - off) < 1e-6 * max(1, abs(xj)), f"tag {i+2} at same screen offset ({(xj - b0) if xj is not None else None:.6g} vs {off:.6g})")
    check(abs((b1 - b0) - (a1 - a0)) < 1e-9 * max(1, b1), "zoom unchanged")
    lo, hi = v._x_extent()
    check(abs(v.cursor_pos[1] - float(np.clip(xj + 0.1 * W, lo, hi))) < 1e-6 * max(1, abs(xj)), "cursor in view moved with tag")
    check(v.cursor_pos[3] == c3, "cursor outside view untouched")
    if not v.continuous and d.sweep_count > 1:
        check(v.sweep == d.tag_pos[i + 1][0], f"sweep follows tag ({v.sweep + 1})")
    prv.trigger(); app.processEvents()
    c0, c1 = v.plots[0].vb.viewRange()[0]
    check(v._current_tag == i and abs(c0 - a0) < 1e-6 * max(1, abs(a0)), "Shift+N returns to the original view")
    # 走到最后一个再往后：停住
    for _ in range(n + 2):
        nxt.trigger()
    check(v._current_tag == n - 1, "stops at last tag")
    # 视野里没有 tag：退回居中跳
    v._current_tag = None
    e0, e1 = v._x_extent()
    v.plots[0].setXRange(e0, e0 + 1e-6, padding=0)
    v.step_tag_aligned(+1)
    check(v._current_tag is not None, "no visible tag -> falls back to centred jump")
    w.close_tab(w.tabs.currentIndex())
print("FAILS:", len(fails))
sys.exit(1 if fails else 0)
