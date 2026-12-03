# 0.4.0 新功能（在 interact_test.py 的命名空间里 exec）
K = QtCore.Qt
d = v.data
L = K.LeftButton


def key(k, mods=K.NoModifier):
    QtTest.QTest.keyClick(w, k, mods)
    QtTest.QTest.qWait(20)


# --- sweep 列表写法
check("parse sweep list", abfview.parse_sweep_list("3,10..13,15", 20) == [2, 9, 10, 11, 12, 14])
check("parse sweep list dash", abfview.parse_sweep_list("1-3, 5", 6) == [0, 1, 2, 4])
check("format sweep list", abfview.format_sweep_list([0, 1, 2, 4, 6, 7]) == "1..3,5,7..8")

# --- 菜单栏
titles = [a.text() for a in w.menuBar().actions()]
check("menubar like Clampfit", titles == ["文件", "编辑", "视图", "分析", "工具", "窗口", "帮助"], f"{titles}")

if d.sweep_count > 2:
    if v.continuous:
        v.toggle("cont")
    v.fit_x()
    v.overlay = False
    v._sync_overlay_box()
    v.sweep_sel[:] = True
    v.set_sweep(0)
    # Enter：一条 → 全部 → 一条（列表就是全部时跳过中间）
    key(K.Key_Return)
    check("Enter -> all sweeps", v.overlay and v.overlay_all and len(v.shown_sweeps()) == d.sweep_count)
    key(K.Key_Return)
    check("Enter -> active only", not v.overlay and v.shown_sweeps() == [v.sweep])
    # 选择 sweep：1,3..（编号从 1 开始）
    sel = np.zeros(d.sweep_count, bool)
    sel[[0, 2]] = True
    v.apply_sweep_selection(sel)
    check("select sweeps shows list", v.shown_sweeps() == [0, 2], f"{v.shown_sweeps()}")
    key(K.Key_Period)
    check(". skips unselected sweep", v.sweep == 2, f"{v.sweep}")
    key(K.Key_Return)
    check("Enter list -> all", v.overlay_all and len(v.shown_sweeps()) == d.sweep_count)
    key(K.Key_Return)
    check("Enter all -> one", not v.overlay)
    key(K.Key_Return)
    check("Enter one -> list", v.overlay and not v.overlay_all and v.shown_sweeps() == [0, 2], f"{v.shown_sweeps()}")
    # ⌫ 隐藏当前 sweep
    v.set_sweep(0)
    key(K.Key_Backspace)
    check("Backspace hides active sweep", not v.sweep_sel[0] and v.sweep == 2, f"sel0={v.sweep_sel[0]} sweep={v.sweep}")
    key(K.Key_Backspace)
    check("cannot hide last sweep", v.sweep_sel.sum() == 1)
    v.show_all_sweeps()
    check("show all sweeps", v.sweep_sel.all() and v.overlay_all and v.overlay)
    # 颜色：当前 sweep 红，其余黑
    check("selected sweep red", v.curves[0].opts["pen"].color().name() == abfview.SEL_COLOR)
    check("other sweeps black", v.ov_curves[0].opts["pen"].color().getRgb()[:3] == (0, 0, 0))

    # 单击选 sweep：找一个和当前 sweep 明显不一样的点
    ch = len(v.plots) - 1
    v.set_active_channel(ch)
    v.fit_y()
    QtTest.QTest.qWait(100)
    r = v.plots[ch].vb.sceneBoundingRect()
    best = None
    x0v, x1v = xr()
    py = v.plots[ch].vb.viewPixelSize()[1]
    for frac in np.linspace(0.05, 0.95, 37):
        x = x0v + frac * (x1v - x0v)
        i = int(round(x * d.fs))
        vals = np.array([d.value(ch, d.sweep_starts[s] + min(i, d.sweep_lens[s] - 1)) for s in range(d.sweep_count)])
        for s in range(1, d.sweep_count):
            others = np.delete(vals, s)
            gap = np.min(np.abs(others - vals[s])) / py
            if best is None or gap > best[0]:
                best = (gap, s, x, vals[s])
    gap, s_t, x_t, y_t = best
    if gap > 10:
        pw_ch = v.plot_widgets[ch]
        sp = v.plots[ch].vb.mapViewToScene(QtCore.QPointF(x_t, y_t))
        click(pw_ch, vp_pos(pw_ch, sp))
        check("click selects sweep", v.sweep == s_t, f"want {s_t} got {v.sweep} (gap {gap:.0f}px)")
        # 点在空白处不改变
        cur = v.sweep
        click(pw_ch, vp_pos(pw_ch, QtCore.QPointF(sp.x(), r.top() + 3)))
        check("click on empty space keeps sweep", v.sweep == cur)
    else:
        print("SKIP click-select (sweeps overlap)")

    # 错开排列
    y_ov0 = np.array(v.ov_curves[ch].getData()[1])
    y_m0 = np.array(v.curves[ch].getData()[1])
    v.apply_distribute(True, "active", 7.0)
    v.fit_x()
    v._redraw_curves()
    y_ov1 = np.array(v.ov_curves[ch].getData()[1])
    y_m1 = np.array(v.curves[ch].getData()[1])
    check("distribute sets offset", v.dist.get(ch) == 7.0)
    shown = v.shown_sweeps()
    v.dist = {}
    v._redraw_curves()
    y_ov0 = np.array(v.ov_curves[ch].getData()[1])
    y_m0 = np.array(v.curves[ch].getData()[1])
    v.dist = {ch: 7.0}
    v._redraw_curves()
    diffs = set(np.round(np.unique((y_ov1 - y_ov0)[np.isfinite(y_ov1)]), 3))
    want = {-7.0 * k for k, s in enumerate(shown) if s != v.sweep}
    check("distribute offsets other sweeps", diffs == want, f"{diffs} vs {want}")
    check("distribute offsets active sweep", np.allclose(y_m1 - y_m0, -7.0 * shown.index(v.sweep)))
    v.apply_distribute(False, "active", 0)
    check("distribute off", not v.dist)

    # 平均
    v.act_average.setChecked(True)
    avg = v.average_trace(ch)
    n = int(min(d.sweep_lens))
    ref = np.mean([d.scaled(ch, int(d.sweep_starts[s]), int(d.sweep_starts[s]) + n) for s in v.shown_sweeps()], axis=0)
    check("average trace correct", np.allclose(avg, ref, atol=1e-3 * (np.ptp(ref) + 1)))
    check("average curve drawn", len(v.avg_curves[ch].getData()[0]) > 10)
    v.act_average.setChecked(False)
    check("average curve cleared", v.avg_curves[ch].getData()[0] is None or len(v.avg_curves[ch].getData()[0]) == 0)

    # 统计：和直接算的对得上
    v.overlay = False
    v._sync_overlay_box()
    v._content_changed()
    v.fit_x()
    lo_x, hi_x = xr()
    v._set_cursor(1, lo_x + 0.2 * (hi_x - lo_x))
    v._set_cursor(2, lo_x + 0.6 * (hi_x - lo_x))
    rows = v.compute_statistics(region=0, base=0, pol="pos", all_ch=False, sweeps=0)
    i0 = int(d.sweep_starts[v.sweep]) + int(round(v.cursor_pos[1] * d.fs))
    i1 = int(d.sweep_starts[v.sweep]) + int(round(v.cursor_pos[2] * d.fs)) + 1
    seg = d.scaled(ch, i0, i1).astype(np.float64)
    col = {c: i for i, c in enumerate(abfview.STAT_COLUMNS)}
    check("stats rows", len(rows) == 1)
    check("stats peak", np.isclose(rows[0][col["峰值"]], seg.max(), rtol=1e-6), f"{rows[0][col['峰值']]} vs {seg.max()}")
    check("stats mean", np.isclose(rows[0][col["平均"]], seg.mean(), rtol=1e-6))
    check("stats min", np.isclose(rows[0][col["最小值"]], seg.min(), rtol=1e-6))
    rows = v.compute_statistics(region=0, base=0, pol="pos", all_ch=True, sweeps=2)
    check("stats all sweeps x channels", len(rows) == d.sweep_count * len(v.plots), f"{len(rows)}")
    w.show_results(rows)
    check("results window filled", w.results.table.rowCount() == len(rows))
    w.results.close()
    w.activateWindow()
    QtTest.QTest.qWaitForWindowActive(w)
    QtTest.QTest.qWait(50)

# 合成数据检查统计公式
fs = 10000.0
t = np.arange(2000) / fs
y = 5 + 10 * np.exp(-((t - 0.1) / 0.01) ** 2)
r = abfview.segment_stats(y, fs, 0.0, base=5.0)
check("segment_stats peak", np.isclose(r["peak"], 10, rtol=1e-3) and np.isclose(r["peak_t"], 0.1, atol=1e-4))
hw_exp = 2 * 0.01 * np.sqrt(np.log(2)) * 1e3
check("segment_stats half width", abs(r["hw"] - hw_exp) < 0.2, f"{r['hw']} vs {hw_exp}")
rise_exp = 0.01 * (np.sqrt(np.log(10)) - np.sqrt(np.log(1 / 0.9))) * 1e3
check("segment_stats rise 10-90", abs(r["rise"] - rise_exp) < 0.2, f"{r['rise']} vs {rise_exp}")
check("segment_stats area", abs(r["area"] - 10 * 0.01 * np.sqrt(np.pi) * 1e3) < 0.5, f"{r['area']}")

# --- 当前通道
if len(v.plots) > 1:
    v.set_active_channel(0)
    key(K.Key_PageDown, K.ShiftModifier)
    check("Shift+PgDn next signal", v.active_ch == 1, f"{v.active_ch}")
    key(K.Key_PageUp, K.ShiftModifier)
    check("Shift+PgUp prev signal", v.active_ch == 0)
    check("active signal bar dark", v.plots[0].getAxis("left")._bar == abfview.BAR_COLORS[1])
    pw1 = v.plot_widgets[1]
    click(pw1, vp_pos(pw1, v.plots[1].vb.sceneBoundingRect().center()))
    check("click plot activates channel", v.active_ch == 1)
    y0v, y1v = v.plots[1].vb.viewRange()[1]
    y00 = v.plots[0].vb.viewRange()[1]
    key(K.Key_Up, K.ShiftModifier)
    check("Shift+Up zooms active channel only", np.isclose(np.diff(v.plots[1].vb.viewRange()[1])[0], (y1v - y0v) / 2)
          and np.allclose(v.plots[0].vb.viewRange()[1], y00))

# --- cursor：数字键选中、方向键移动
v.fit_x()
QtTest.QTest.qWait(100)
x0v, x1v = xr()
v._set_cursor(2, x0v + 0.5 * (x1v - x0v))
v._refresh_cursor_visibility()
key(K.Key_2)
check("2 selects cursor 2", v.active_cursor == 2)
check("selected cursor number red", v.cursor_bar_lines[2].label.color.name() == abfview.SEL_COLOR)
px = v.plots[0].vb.viewPixelSize()[0]
c0 = v.cursor_pos[2]
key(K.Key_Right)
check("Right moves cursor 1 px", np.isclose(v.cursor_pos[2] - c0, px, rtol=1e-3), f"{v.cursor_pos[2] - c0} vs {px}")
c0 = v.cursor_pos[2]
key(K.Key_Left, K.ShiftModifier)
check("Shift+Left moves 20 px", np.isclose(c0 - v.cursor_pos[2], 20 * px, rtol=1e-3))
c0 = v.cursor_pos[2]
key(K.Key_Right, K.ControlModifier)
check("Ctrl/⌘+Right moves one sample", np.isclose(v.cursor_pos[2], (round(c0 * d.fs) + 1) / d.fs))
key(K.Key_Escape)
check("Esc clears cursor focus", v.active_cursor is None)
if d.sweep_count > 1 and not v.continuous:
    s0_ = v.sweep
    v.set_sweep(0)
    key(K.Key_Right)
    check("Right without cursor focus = next sweep", v.sweep == 1 and np.isclose(v.cursor_pos[2], (round(c0 * d.fs) + 1) / d.fs))

# cursor 条：拖三角手柄
bw, bb = v.bar_widget, v.bar_box
v._set_cursor(1, x0v + 0.3 * (x1v - x0v))
v._refresh_cursor_visibility()
QtTest.QTest.qWait(60)
br = bb.sceneBoundingRect()
hx = bb.mapViewToScene(QtCore.QPointF(v.cursor_pos[1], 0.5)).x()
drag(bw, vp_pos(bw, QtCore.QPointF(hx, br.center().y())), vp_pos(bw, QtCore.QPointF(hx + 80, br.center().y())))
moved = v.cursor_pos[1] - (x0v + 0.3 * (x1v - x0v))
check("drag cursor-bar handle moves cursor", np.isclose(moved, 80 * px, rtol=0.1), f"{moved} vs {80 * px}")
check("dragged cursor gets focus", v.active_cursor == 1)
check("other plots follow", np.isclose(v.cursor_lines[1][-1].value(), v.cursor_pos[1]))

# 单击 cursor 竖线 = 选中
v._set_active_cursor(None)
lx = v.plots[-1].vb.mapViewToScene(QtCore.QPointF(v.cursor_pos[2], 0)).x()
click(pw, vp_pos(pw, QtCore.QPointF(lx, vrect().center().y())))
check("click on cursor line focuses it", v.active_cursor == 2, f"{v.active_cursor}")

# Move To / F4
v._do_move(1, "time", False, x0v + 0.1 * (x1v - x0v), True)
check("move cursor to time", np.isclose(v.cursor_pos[1], x0v + 0.1 * (x1v - x0v)))
v._last_move = (1, "sample", 10.0, True)
c0 = v.cursor_pos[1]
key(K.Key_F4)
check("F4 repeats relative move", np.isclose(v.cursor_pos[1], (round(c0 * d.fs) + 10) / d.fs))
key(K.Key_F4, K.ShiftModifier)
check("Shift+F4 reverses", np.isclose(v.cursor_pos[1], (round(c0 * d.fs)) / d.fs))

# 转到 cursor：X 宽度不变
v.zoom_x(0.25)
v.plots[0].setXRange(x1v - 0.25 * (x1v - x0v), x1v, padding=0)
wdt = np.diff(xr())[0]
v.show_cursors([1])
check("go to cursor keeps scale & centers", np.isclose(np.diff(xr())[0], wdt) and np.isclose(np.mean(xr()), v.cursor_pos[1]))

# 数值框
v.set_cursor_boxes(True)
lbl = v.cursor_boxes_items[1][0][1]
check("cursor text box shows value", lbl.isVisible() and "#" in lbl.textItem.toPlainText(), lbl.textItem.toPlainText())
v.set_cursor_boxes(False)
check("cursor text box hidden", not lbl.isVisible())

# 对话框能打开（被替换成不阻塞）
n0 = len(opened)
for fn in (v.go_to_cursor, v.cursor_properties, v.statistics):
    fn()
if d.sweep_count > 1 and not v.continuous:
    v.select_sweeps()
    v.distribute_dialog()
if len(v.abf.tagComments):
    v.go_to_tag()
check("dialogs open", len(opened) > n0, f"{opened[n0:]}")
dlg = abfview.SweepSelectDialog(max(d.sweep_count, 6), np.ones(max(d.sweep_count, 6), bool))
dlg._from_text("2,4..5")
check("sweep dialog parses range", list(np.flatnonzero(dlg.selection())) == [1, 3, 4])

# 右键 cursor 条 = cursor 菜单
br = bb.sceneBoundingRect()
pt = QtCore.QPoint(*map(int, vp_pos(bw, QtCore.QPointF(br.left() + 5, br.center().y()))))
send(bw, QtCore.QEvent.MouseButtonPress, pt, K.RightButton, K.RightButton)
send(bw, QtCore.QEvent.MouseButtonRelease, pt, K.NoButton, K.RightButton)
QtTest.QTest.qWait(30)
check("right-click cursor bar menu", menus and any("Go to Cursor" in t for t in menus[-1]), f"{menus[-1] if menus else None}")

# 复制图像
v.copy_image()
check("copy image", not QtWidgets.QApplication.clipboard().pixmap().isNull())

# Quick I-V
if d.sweep_count > 1:
    if v.continuous:
        v.toggle("cont")
    v.fit_x()
    x0v, x1v = xr()
    v._set_cursor(1, x0v + 0.3 * (x1v - x0v))
    v._set_cursor(2, x0v + 0.5 * (x1v - x0v))
    res = v.compute_iv(ch=0, ykind="mean", yreg=0, xdac=0, xreg=0, all_sweeps=True)
    check("quick IV computed", res is not None and len(res[3]) == d.sweep_count, f"{None if res is None else res[1:3]}")
    if res is not None:
        s_ = 1
        i0 = int(round(v.cursor_pos[1] * d.fs)); i1 = int(round(v.cursor_pos[2] * d.fs))
        ref = d.scaled(0, int(d.sweep_starts[s_]) + i0, int(d.sweep_starts[s_]) + i1 + 1).mean()
        check("quick IV y = mean", np.isclose(res[4][s_], ref, rtol=1e-5), f"{res[4][s_]} vs {ref}")
        c = d.cmd(0, s_)
        check("quick IV x = cmd mean", c is None or np.isclose(res[3][s_], np.mean(c[i0:i1 + 1])))
        g = abfview.GraphWindow(*res)
        g.copy()
        check("graph window copy", QtWidgets.QApplication.clipboard().text().startswith("Sweep"))
    v.quick_iv()
    check("quick IV dialog opens", opened and "Quick" in opened[-1], f"{opened[-1:]}")

# 生成新窗口的分析
import tempfile
nt = w.tabs.count()
src = v
if d.sweep_count > 1:
    if v.continuous:
        v.toggle("cont")
    v.show_all_sweeps()
    dd = v.average_to_window()
    check("average opens new tab", w.tabs.count() == nt + 1 and w.view().data is dd)
    n = int(min(d.sweep_lens))
    ref = np.mean([d.scaled(0, int(d.sweep_starts[s]), int(d.sweep_starts[s]) + n) for s in range(d.sweep_count)], axis=0)
    check("average data", np.allclose(dd.sweep_array(0, 0), ref, atol=1e-3 * (np.ptp(ref) + 1)))
    w.tabs.setCurrentWidget(src)
    dd = v.compute_subtract([0], 1)
    check("subtract control: sweep 1 becomes 0", np.allclose(dd.sweep_array(0, 0), 0, atol=1e-4))
    s1 = d.scaled(0, int(d.sweep_starts[1]), int(d.sweep_starts[1]) + n) - d.scaled(0, 0, n)
    check("subtract control: sweep 2", np.allclose(dd.sweep_array(0, 1), s1, atol=1e-3 * (np.ptp(s1) + 1)))
    w.tabs.setCurrentWidget(src)
dd = v.compute_baseline(2, sweeps=1)
check("baseline: sweep means are 0", all(abs(dd.sweep_array(ch, s).astype(np.float64).mean()) < 1e-3 * (np.ptp(dd.sweep_array(ch, s)) + 1)
                                          for s in range(dd.sweep_count) for ch in range(dd.nch)))
check("baseline keeps shape", dd.sweep_count == d.sweep_count and dd.npts == int(d.sweep_lens.sum()))
w.tabs.setCurrentWidget(src)
dd = v.compute_filter(0, 200.0, sweeps=1)
y0 = d.scaled(0, 0, int(d.sweep_lens[0])).astype(np.float64)
y1 = dd.sweep_array(0, 0).astype(np.float64)
check("lowpass reduces noise", np.std(np.diff(y1)) < 0.7 * np.std(np.diff(y0)) and abs(y1.mean() - y0.mean()) < 0.05 * (np.ptp(y0) + 1e-9),
      f"{np.std(np.diff(y1))} vs {np.std(np.diff(y0))}, mean {y1.mean()} vs {y0.mean()}")
check("derived view opens and draws", w.view().data is dd and len(w.view().curves[0].getData()[0]) > 10)
w.view().fit_y()
w.view().set_sweep(0)
w.tabs.setCurrentWidget(src)
# 阶跃的 10–90 上升时间：Gaussian 滤波器理论值 0.3321 / fc
fs_, fc_ = 50000.0, 500.0
step = np.r_[np.zeros(5000), np.ones(5000)]
r = abfview.segment_stats(abfview.gaussian_lowpass(step, fs_, fc_), fs_, 0.0)
check("gaussian rise time = 0.3321/fc", abs(r["rise"] / 1e3 - 0.3321 / fc_) < 0.03 * 0.3321 / fc_, f"{r['rise']} ms")
check("boxcar", np.allclose(abfview.boxcar(np.arange(10.0), 3)[1:-1], np.arange(1.0, 9.0)))
# ATF / ABF 导出
tmp = tempfile.mkdtemp()
_orig_save = QtWidgets.QFileDialog.getSaveFileName
QtWidgets.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (os.path.join(tmp, "out" + os.path.splitext(a[2])[1]), ""))
v.export_atf()
lines = open(os.path.join(tmp, "out.atf"), encoding="latin-1").read().splitlines()
check("ATF header", lines[0] == "ATF\t1.0" and lines[4].startswith('"Time (s)"'), lines[:5])
row = [float(x) for x in lines[5].split("\t") if x]
check("ATF first row", np.isclose(row[0], 0.0) and np.isclose(row[1], d.value(v.ch_checks.index(next(c for c in v.ch_checks if c.isChecked())), 0), rtol=1e-5))
v.save_abf()
import pyabf
ab = pyabf.ABF(os.path.join(tmp, "out.abf"))
ab.setSweep(0)
s_ref = v._work_sweeps(0)[0]
nref = len(ab.sweepY)
# 存盘的缩放按所有存下来的 sweep 的范围算，误差 ≤ 半个量化步长 ≈ 全文件范围 / 64000
check("saved ABF readable", np.allclose(ab.sweepY, d.scaled(v.active_ch, int(d.sweep_starts[s_ref]), int(d.sweep_starts[s_ref]) + nref), rtol=0, atol=np.ptp(ab.data) / 30000 + 1e-6)
      and ab.sweepCount == len(v._work_sweeps(0)) and ab.sampleRate == int(d.fs), f"{ab.sweepCount} {ab.sampleRate}")
ad = abfview.AbfData(os.path.join(tmp, "out.abf"))
check("saved ABF opens in viewer", ad.sweep_count == ab.sweepCount and np.allclose(ad.value(0, 3), ab.sweepY[3]))
ad.close()
QtWidgets.QFileDialog.getSaveFileName = _orig_save
while w.tabs.count() > nt:
    w.close_tab(w.tabs.count() - 1)
w.tabs.setCurrentWidget(src)
check("derived tabs closed", w.view() is src)

# 拟合
v.fit_x()
x0v, x1v = xr()
v._set_cursor(1, x0v + 0.2 * (x1v - x0v))
v._set_cursor(2, x0v + 0.4 * (x1v - x0v))
rows = v.compute_fit(0, 0, False, 0)
check("fit rows", rows and len(rows) == 1 and np.isfinite(rows[0][FIT_R2 := abfview.FIT_COLUMNS.index("R²")]), f"{rows[:1]}")
check("fit curve drawn", len(v.fit_curves[v.active_ch].getData()[0]) > 3)
check("fit results sheet", "拟合" in w.results.sheets and w.results.sheets["拟合"][0].rowCount() >= 1)
rows = v.compute_fit(2, 0, True, 0)
check("line fit all channels", len(rows) == sum(cb.isChecked() for cb in v.ch_checks))
v.clear_fits()
check("clear fits", not v.fits and (v.fit_curves[0].getData()[0] is None or len(v.fit_curves[0].getData()[0]) == 0))
w.results.close()
w.activateWindow()
QtTest.QTest.qWaitForWindowActive(w)
# 合成数据
tt = np.arange(5000) / 10000.0
p_, _ = abfview.fit_curve(tt, 4 * np.exp(-tt / 0.03) + 1, 0)
check("fit_curve single exp", abs(p_["tau1"] - 30) < 0.1 and abs(p_["A1"] - 4) < 1e-3 and abs(p_["C"] - 1) < 1e-3, f"{p_}")
p_, _ = abfview.fit_curve(tt, 4 * np.exp(-tt / 0.005) + 2 * np.exp(-tt / 0.1) - 1, 1)
check("fit_curve double exp", abs(p_["tau1"] - 5) < 0.1 and abs(p_["tau2"] - 100) < 2, f"{p_}")

# 阈值检测 / 直方图 / 功率谱
for _cls in (abfview.FormDialog,):
    _cls.exec = lambda self, *a: (opened.append(self.windowTitle()), 0)[1]
v.fit_x()
ch = v.active_ch
y_ = d.scaled(ch, int(d.sweep_starts[v.sweep]), int(d.sweep_starts[v.sweep] + d.sweep_lens[v.sweep]))
med = float(np.median(y_)); hi = float(np.max(y_))
thr = med + 0.5 * (hi - med)
res = v.compute_events(thr, med, 1, 0.001, region=0, sweeps=0)
ev_ref = abfview.detect_events(y_, d.fs, thr, med, 1, 0.001)
check("events found", res is not None and len(res[0]) == len(ev_ref) and len(ev_ref) >= 1, f"{len(ev_ref)}")
check("event markers drawn", v.event_marks[ch].getData()[0] is not None and len(v.event_marks[ch].getData()[0]) >= 1)
check("event peak is max above threshold", all(y_[e[1]] >= thr for e in ev_ref))
check("event summary sheet", "事件汇总" in w.results.sheets)
v.clear_fits()
check("clear events", not v.events and len(v.event_marks[ch].getData()[0]) == 0)
edges, counts = v.compute_histogram(50, 0, 0, show=True)
check("histogram counts", counts.sum() == len(y_) and len(edges) == 51)
fq, psd = v.compute_spectrum(8, 0, 0, show=True)
check("spectrum", len(fq) == len(psd) and np.all(psd >= 0) and fq[-1] <= d.fs / 2 + 1e-9)
# Parseval：平稳噪声的 PSD 积分 ≈ 方差（真实数据里有阶跃时 Welch 逐段去均值会丢掉低频，不能直接比）
_noise = np.random.default_rng(0).normal(0, 3.0, 200_000)
_f, _p = abfview.power_spectrum(_noise, d.fs, 8)
check("spectrum ~ variance", 0.9 * 9.0 < np.trapezoid(_p, _f) < 1.1 * 9.0, f"{np.trapezoid(_p, _f)} vs 9")
for g in list(getattr(v, "_graphs", [])):
    g.close()
n0 = len(opened)
v.event_dialog(); v.histogram_dialog(); v.spectrum_dialog(); v.adjust_baseline(); v.filter_dialog(); v.fit_dialog()
check("analysis dialogs open", len(opened) - n0 == 6, f"{opened[n0:]}")
w.results.close()
w.activateWindow()
QtTest.QTest.qWaitForWindowActive(w)

# 多文档区：层叠 / 平铺、F8 换文件、子窗口关闭按钮
nt = w.tabs.count()
here = os.path.dirname(os.path.abspath(d.path))
others = sorted(f for f in os.listdir(here) if f.lower().endswith(".abf") and f != os.path.basename(d.path))[:1]
if others:
    w.open_files([os.path.join(here, others[0])])
    check("second file opened", w.tabs.count() == nt + 1)
    for mode in ("tile", "cascade", "rows", "cols"):
        w.set_window_mode(mode)
        QtTest.QTest.qWait(50)
        vis = [w.tabs.widget(i).isVisible() for i in range(w.tabs.count())]
        check(f"window mode {mode}: all visible", all(vis), f"{vis}")
    w.set_window_mode("tabs")
    w.tabs.setCurrentIndex(w.tabs.count() - 1)
    v2 = w.view()
    p_before = v2.data.path
    w.step_file(+1)
    QtTest.QTest.qWait(50)
    check("F8 replaces file in place", w.tabs.count() == nt + 1 and w.view().data.path != p_before
          and w.view() is w.tabs.widget(w.tabs.count() - 1), f"{w.view().data.path}")
    w.tabs._subs()[-1].close()  # 子窗口自己的关闭按钮
    QtTest.QTest.qWait(50)
    check("subwindow close button closes file", w.tabs.count() == nt)
    w.tabs.setCurrentWidget(src)
    check("back to first file", w.view() is src)
    w.settings.setValue("window_mode", "tabs")

# 显示偏好记住给新文件用、最近打开
v.set_grid(True)
v.set_color_mode("channel")
check("prefs saved", w._prefs().get("show_grid") is True and w._prefs().get("color_mode") == "channel", f"{w._prefs()}")
rec = w.settings.value("recent") or []
check("recent files recorded", d.path in rec, f"{rec[:2]}")
w._fill_recent_menu()
check("recent menu filled", any(a.text() == os.path.basename(d.path) for a in w.recent_menu.actions()))
v.set_grid(False)
v.set_color_mode("clampfit")
v.toggle_cursor_boxes()
check("boxes toolbar synced", v.act_boxes.isChecked() == v.cursor_boxes)
v.toggle_cursor_boxes()

# 打印（输出到 PDF）
from PySide6 import QtPrintSupport
pr = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
pr.setOutputFormat(QtPrintSupport.QPrinter.PdfFormat)
pdf = os.path.join(tempfile.mkdtemp(), "print.pdf")
pr.setOutputFileName(pdf)
w.print_view(pr)
check("print to pdf", os.path.exists(pdf) and os.path.getsize(pdf) > 5000, f"{os.path.getsize(pdf) if os.path.exists(pdf) else 0}")

# 区间太大时拒绝（不弹框：quiet_errors）
w.quiet_errors = True
_lim = abfview.FileView.REGION_LIMIT
abfview.FileView.REGION_LIMIT = 10
v._set_cursor(1, 0.0); v._set_cursor(2, v._x_extent()[1])
check("region too big: stats refused", v.compute_statistics(0, 0, sweeps=0) == [])
check("region too big: fit refused", v.compute_fit(0, 0, False, 0) is None)
check("region too big: events refused", v.compute_events(0, 0, 1, 0.001, 0, 0) is None)
abfview.FileView.REGION_LIMIT = _lim
w.quiet_errors = False

# X 显示单位：episodic 用 ms（同 Clampfit），连续 / 拼接用 s；内部坐标不变
ax_ = v._visible_plot_items()[-1].getAxis("bottom")
if not v.continuous and d.max_sweep_len / d.fs <= 20:
    check("x unit ms for sweeps", v.xunit() == ("ms", 1000.0) and ax_.scale == 1000.0 and "ms" in ax_.labelText, ax_.labelText)
    v.fit_x()
    x0v, x1v = xr()
    v.x_min.setText(f"{x0v * 1000 + 10:g}"); v.x_max.setText(f"{x0v * 1000 + 50:g}")
    v.apply_x_range()
    check("X range field in ms", np.allclose(xr(), (x0v + 0.010, x0v + 0.050)), f"{xr()}")
    v.undo_view()
if d.sweep_count > 1:
    v.toggle("cont")
    check("x unit s when concatenated", v.xunit()[0] == "s" and v._visible_plot_items()[-1].getAxis("bottom").scale == 1.0)
    v.toggle("cont")

# 通道 / 文件运算
nt = w.tabs.count()
if d.nch > 1:
    dd = v.compute_arithmetic(0, v, 1, 0)
    n_ = int(d.sweep_lens[0])
    ref = d.scaled(0, 0, n_).astype(np.float64) - d.scaled(1, 0, n_)
    check("arith channel A-B", dd is not None and dd.nch == 1 and np.allclose(dd.sweep_array(0, 0), ref, atol=1e-3 * (np.ptp(ref) + 1)))
    check("arith view opens", w.view().data is dd and "−" in w.view().names[0], f"{w.view().names}")
    w.close_tab(w.tabs.currentIndex()); w.tabs.setCurrentWidget(src)
dd = v.compute_arithmetic(0, v, 0, 2)
check("arith (A+A)/2 = A", np.allclose(dd.sweep_array(0, 0), d.scaled(0, 0, int(d.sweep_lens[0])), atol=1e-4))
w.close_tab(w.tabs.currentIndex()); w.tabs.setCurrentWidget(src)
check("arith tabs closed", w.tabs.count() == nt and w.view() is src)
n0 = len(opened)
v.arithmetic_dialog()
check("arith dialog opens", len(opened) == n0 + 1)
