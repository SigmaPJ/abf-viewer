#!/usr/bin/env python3
"""
ABF Viewer —— 快速 ABF 查看器（类 Clampfit 浏览体验）

* 只解析文件头 + 内存映射数据：打开任何大小的文件都只要几毫秒
* 多级 min/max 降采样：每次只画屏幕像素数量级的点，缩放/拖动不卡
* 标签页：多个 ABF 同时打开
* 坐标轴拖动改 scale、通道分隔线拖动改高度、四根 cursor 量 Δt

依赖: pip3 install pyabf pyqtgraph PySide6
用法: python3 abfview.py [a.abf b.abf ...]   （也可以拖进窗口）
按 H 查看全部快捷键
"""
import os
import sys
import threading

import numpy as np
import pyabf
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

__version__ = "0.2.0"
APP_NAME = "ABF Viewer"
MODES = {1: "Event-driven (variable)", 2: "Event-driven (fixed)", 3: "Gap-free",
         4: "High-speed oscilloscope", 5: "Episodic"}
TRACE_COLORS = ["#1f4e9c", "#c0392b", "#1e8449", "#7d3c98", "#d35400", "#5d4037"]
CMD_COLORS = ["#555555", "#a04000", "#196f3d", "#6c3483"]
CURSOR_STYLE = {
    1: ("#e67e22", QtCore.Qt.SolidLine),
    2: ("#e67e22", QtCore.Qt.DashLine),
    3: ("#16a085", QtCore.Qt.SolidLine),
    4: ("#16a085", QtCore.Qt.DashLine),
}
AXIS_WIDTH = 74
pg.setConfigOptions(antialias=False, background="w", foreground="k")

HELP_TEXT = """\
文件 / 标签页
  ⌘O            打开（可多选，每个文件一个标签页；也可拖入窗口）
  ⌘W            关闭当前标签页
  ⌘⇧] / ⌘⇧[     下一个 / 上一个标签页（也可 ⌃Tab）  ⌘1…⌘9  第 n 个标签页
  [  /  ]       在当前标签页里换成同文件夹的上一个 / 下一个 ABF
  I             显示完整 ABF 头信息

浏览
  ← / →         上一个 / 下一个 sweep（连续模式下为左右平移半屏）
  Home / End    第一个 / 最后一个 sweep
  T             sweep 模式 ↔ 连续（拼接）模式
  O             叠加显示所有 sweep（灰色）
  C             显示 / 隐藏刺激命令波形

缩放（类 Clampfit）
  在坐标轴上左键拖动   拉伸 / 压缩 scale：抓住的刻度跟着鼠标走，
                     离得远的那一端固定不动
  ⇧ + 拖动坐标轴       平移该轴
  双击坐标轴           该轴自动缩放
  拖动通道之间的分隔线   改变各通道的高度
  滚轮                缩放；在坐标轴上滚动只缩放该轴
  ↑ / ↓             X 放大 / 缩小      ⇧↑ / ⇧↓  Y 放大 / 缩小
  A  全部自动缩放     X  X 轴恢复完整     Y  Y 轴适配可见数据
  Z  切换框选缩放 / 拖动平移
  右侧面板直接输入 X / Y 范围，回车生效

Cursor
  1 / 2 / 3 / 4  把 cursor 放到鼠标所在的时间点；直接拖动竖线也行
  K              显示 / 隐藏 cursor
  ⇧⌘C            复制读数（时间、数值、Δt、ΔY、区间 mean/min/max/峰峰值）

Tag
  G / ⇧G         下一个 / 上一个 tag；双击右侧列表跳转
"""


def fmt(v, digits=5):
    if v is None or not np.isfinite(v):
        return "—"
    return f"{v:.{digits}g}"


def fmt_time(dt):
    ad = abs(dt)
    if ad < 1e-3:
        return f"{dt * 1e6:.1f} µs"
    if ad < 1:
        return f"{dt * 1e3:.3f} ms"
    return f"{dt:.4f} s"


def env_from_array(y, x0, fs, xa, xb, width):
    """内存数组（如命令波形）的可见区间 min/max 降采样。"""
    n = len(y)
    ia = max(0, int((xa - x0) * fs) - 1)
    ib = min(n, int(np.ceil((xb - x0) * fs)) + 2)
    if ib <= ia:
        return None
    seg = y[ia:ib]
    b = int((ib - ia) / (2 * width))
    if b < 4:
        return np.arange(ia, ib) / fs + x0, seg
    m = len(seg) // b
    v = seg[:m * b].reshape(m, b)
    xs = (ia + np.arange(m) * b) / fs + x0
    x = np.empty(2 * m)
    x[0::2], x[1::2] = xs, xs + b / (2 * fs)
    yy = np.empty(2 * m, dtype=np.float32)
    yy[0::2], yy[1::2] = v.min(1), v.max(1)
    return x, yy


# =============================================================== 数据层
class AbfData:
    """只读文件头 + memmap 原始数据，按需缩放；后台建立多级 min/max 金字塔。"""

    BASE_BIN = 8
    LEVEL_FACTOR = 4

    def __init__(self, path):
        self.path = os.path.abspath(path)
        a = self.abf = pyabf.ABF(self.path, loadData=False)
        self.fs = float(a.sampleRate)
        self.nch = a.channelCount
        dtype = np.dtype(a._dtype)
        avail = (os.path.getsize(self.path) - a.dataByteStart) // dtype.itemsize
        total = int(min(a.dataPointCount, avail) // self.nch)
        self.npts = total
        self.raw = np.memmap(self.path, dtype=dtype, mode="r", offset=a.dataByteStart, shape=(total, self.nch))
        if dtype == np.int16:
            self.gain = np.array(a._dataGain, dtype=np.float64)
            self.offset = np.array(a._dataOffset, dtype=np.float64)
        else:
            self.gain = np.ones(self.nch)
            self.offset = np.zeros(self.nch)

        # sweep 边界（支持变长 sweep）
        variable = (a.sweepCount > 1 and hasattr(a, "_synchArraySection")
                    and len(set(a._synchArraySection.lLength)) > 1)
        if variable:
            lens = np.array(a._synchArraySection.lLength, dtype=np.int64) // self.nch
        elif a.sweepCount > 1:
            lens = np.full(a.sweepCount, a.sweepPointCount, dtype=np.int64)
        else:
            lens = np.array([total], dtype=np.int64)
        starts = np.concatenate([[0], np.cumsum(lens)[:-1]])
        keep = starts < total
        self.sweep_starts = starts[keep]
        self.sweep_lens = np.minimum(lens[keep], total - self.sweep_starts)
        self.sweep_count = len(self.sweep_starts)
        self.max_sweep_len = int(self.sweep_lens.max()) if self.sweep_count else 0

        self._pyr = {}
        self._pyr_lock = threading.Lock()
        self._cmd = {}
        if total > 200_000:
            threading.Thread(target=self._build_all, daemon=True).start()

    # ------------------------------------------------------------------
    def close(self):
        try:
            self.raw._mmap.close()
        except Exception:
            pass

    def scale(self, ch, arr):
        return (arr.astype(np.float32) * np.float32(self.gain[ch]) + np.float32(self.offset[ch]))

    def scaled(self, ch, i0, i1):
        return self.scale(ch, self.raw[i0:i1, ch])

    def value(self, ch, i):
        i = int(np.clip(i, 0, self.npts - 1))
        return float(self.raw[i, ch]) * self.gain[ch] + self.offset[ch]

    def stats(self, ch, i0, i1):
        i0, i1 = max(0, i0), min(self.npts, i1)
        if i1 <= i0:
            return None
        seg = self.raw[i0:i1, ch]
        g, o = self.gain[ch], self.offset[ch]
        mean = float(seg.mean(dtype=np.float64)) * g + o
        lo, hi = float(seg.min()) * g + o, float(seg.max()) * g + o
        lo, hi = min(lo, hi), max(lo, hi)
        return mean, lo, hi

    # ------------------------------------------------------------------
    def _build(self, ch):
        col = np.ascontiguousarray(self.raw[:, ch])
        b = self.BASE_BIN
        m = len(col) // b
        levels = []
        if m:
            v = col[:m * b].reshape(m, b)
            mn, mx = v.min(1), v.max(1)
            levels.append((b, mn, mx))
            while len(mn) >= 2 * self.LEVEL_FACTOR:
                f = self.LEVEL_FACTOR
                m = len(mn) // f
                mn, mx = mn[:m * f].reshape(m, f).min(1), mx[:m * f].reshape(m, f).max(1)
                b *= f
                levels.append((b, mn, mx))
        return levels

    def pyramid(self, ch):
        with self._pyr_lock:
            if ch not in self._pyr:
                self._pyr[ch] = self._build(ch)
            return self._pyr[ch]

    def _build_all(self):
        for ch in range(self.nch):
            try:
                self.pyramid(ch)
            except Exception:
                return

    def envelope(self, ch, s0, n, xoff, xa, xb, width):
        """数据区间 [s0, s0+n) 中可见部分 [xa, xb] 的显示数组（x 从 xoff 开始）。"""
        fs = self.fs
        ia = s0 + max(0, int(np.floor((xa - xoff) * fs)) - 1)
        ib = s0 + min(n, int(np.ceil((xb - xoff) * fs)) + 2)
        if ib <= ia:
            return None
        target = (ib - ia) / (2.0 * max(width, 100))
        if target < 2 * self.BASE_BIN:
            return (np.arange(ia, ib) - s0) / fs + xoff, self.scaled(ch, ia, ib)
        levels = self._pyr.get(ch)
        if levels is None and (ib - ia) <= 3_000_000:
            # 金字塔还没建好：直接对可见区间现场求 min/max，不等待
            b = int(target)
            seg = self.raw[ia:ib, ch]
            m = len(seg) // b
            v = seg[:m * b].reshape(m, b)
            return self._interleave(ch, v.min(1), v.max(1), ia + np.arange(m) * b, b, s0, xoff)
        if levels is None:
            levels = self.pyramid(ch)
        lvl = None
        for b, mn, mx in levels:
            if b <= 2 * target:
                lvl = (b, mn, mx)
        if lvl is None:
            return (np.arange(ia, ib) - s0) / fs + xoff, self.scaled(ch, ia, ib)
        b, mn, mx = lvl
        ja = max(ia // b, -(-s0 // b))
        jb = min(ib // b + 1, (s0 + n) // b, len(mn))
        if jb <= ja:
            return (np.arange(ia, ib) - s0) / fs + xoff, self.scaled(ch, ia, ib)
        return self._interleave(ch, mn[ja:jb], mx[ja:jb], np.arange(ja, jb) * b, b, s0, xoff)

    def _interleave(self, ch, mn, mx, starts, b, s0, xoff):
        m = len(mn)
        y = np.empty(2 * m, dtype=np.float32)
        y[0::2] = self.scale(ch, mn)
        y[1::2] = self.scale(ch, mx)
        xs = (starts - s0) / self.fs + xoff
        x = np.empty(2 * m)
        x[0::2], x[1::2] = xs, xs + b / (2 * self.fs)
        return x, y

    def cmd(self, ch, sweep):
        key = (ch, sweep)
        if key not in self._cmd:
            try:
                w = self.abf.stimulusByChannel[ch].stimulusWaveform(sweep)
                self._cmd[key] = np.asarray(w, dtype=np.float32)[:int(self.sweep_lens[sweep])]
            except Exception:
                self._cmd[key] = None
        return self._cmd[key]


# ======================================================== 可拖动坐标轴
class DragAxis(pg.AxisItem):
    """左键拖动坐标轴：橡皮筋式拉伸 scale（抓住的值跟随鼠标，远端固定）；
    Shift+拖动：平移；双击：该轴自动缩放；右键拖动保留 pyqtgraph 默认行为。"""

    autoscale_requested = None  # 由 FileView 注入回调: fn(axis_index, viewbox)

    def _frac(self, vb, scene_pos):
        r = vb.sceneBoundingRect()
        if self.orientation in ("bottom", "top"):
            return (scene_pos.x() - r.left()) / max(r.width(), 1)
        return (r.bottom() - scene_pos.y()) / max(r.height(), 1)

    def mouseDragEvent(self, ev):
        vb = self.linkedView()
        if vb is None or ev.button() != QtCore.Qt.LeftButton:
            return super().mouseDragEvent(ev)
        ev.accept()
        ax = 0 if self.orientation in ("bottom", "top") else 1
        if ev.isStart():
            lo, hi = vb.viewRange()[ax]
            f0 = self._frac(vb, ev.buttonDownScenePos())
            self._d = dict(lo=lo, hi=hi, f0=f0, v0=lo + f0 * (hi - lo),
                           fa=0.0 if f0 > 0.5 else 1.0, a=lo if f0 > 0.5 else hi)
        d = getattr(self, "_d", None)
        if d is None:
            return
        f = self._frac(vb, ev.scenePos())
        if ev.modifiers() & QtCore.Qt.ShiftModifier:
            shift = (f - d["f0"]) * (d["hi"] - d["lo"])
            lo, hi = d["lo"] - shift, d["hi"] - shift
        else:
            sgn = 1.0 if d["f0"] >= d["fa"] else -1.0
            dist = (f - d["fa"]) * sgn
            dist = max(dist, 0.02)
            span = (d["v0"] - d["a"]) / (dist * sgn)
            lo = d["a"] - d["fa"] * span
            hi = lo + span
        if ax == 0:
            vb.setXRange(lo, hi, padding=0)
        else:
            vb.setYRange(lo, hi, padding=0)
        if ev.isFinish():
            self._d = None

    def mouseClickEvent(self, ev):
        if ev.double() and ev.button() == QtCore.Qt.LeftButton and self.autoscale_requested:
            ev.accept()
            self.autoscale_requested(0 if self.orientation in ("bottom", "top") else 1, self.linkedView())
            return
        super().mouseClickEvent(ev)


# ============================================================ 单个文件视图
class FileView(QtWidgets.QWidget):
    status = QtCore.Signal(str, int)

    def __init__(self, data: AbfData, state=None, parent=None):
        super().__init__(parent)
        self.data = data
        self.abf = data.abf
        st = state or {}
        self.sweep = 0
        self.continuous = data.sweep_count <= 1 or (st.get("continuous", False) and data.sweep_count > 1)
        self.overlay = st.get("overlay", False) and data.sweep_count > 1
        self.show_cmd = st.get("show_cmd", False)
        self.cursors_on = st.get("cursors_on", True)
        self.rect_mode = st.get("rect_mode", False)
        self.cursor_pos = dict(st.get("cursor_pos", {}))
        self.mouse_x = None
        self._syncing = False
        self._current_tag = None
        self.names = [("".join(c for c in str(n) if c.isprintable()).strip() or f"IN {i}")
                      for i, n in enumerate(self.abf.adcNames)]
        self.disp = {}  # ch -> (x, y) 当前 sweep 显示数组
        self.disp_overlay = {}

        self._redraw_timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._redraw_timer.timeout.connect(self._redraw_curves)
        self._readout_timer = QtCore.QTimer(self, singleShot=True, interval=30)
        self._readout_timer.timeout.connect(self._update_readout)

        self._build_ui()
        self._content_changed()
        self._init_cursors()

        xr = st.get("x_range")
        yr = st.get("y_ranges")
        same_shape = st.get("shape") == self._shape()
        if same_shape and xr:
            self.plots[0].setXRange(*xr, padding=0)
            for p, r in zip(self.plots, yr or []):
                p.setYRange(*r, padding=0)
        else:
            self.fit_x()
            QtCore.QTimer.singleShot(0, self.fit_y)
        if same_shape and st.get("splitter"):
            self.plot_split.setSizes(st["splitter"])
        else:
            self._default_split()
        self._update_readout()

    def _shape(self):
        return (self.data.nch, self.data.max_sweep_len, self.data.fs)

    def state(self):
        return dict(continuous=self.continuous, overlay=self.overlay, show_cmd=self.show_cmd,
                    cursors_on=self.cursors_on, rect_mode=self.rect_mode, cursor_pos=dict(self.cursor_pos),
                    x_range=tuple(self.plots[0].vb.viewRange()[0]),
                    y_ranges=[tuple(p.vb.viewRange()[1]) for p in self.plots],
                    splitter=self.plot_split.sizes(), shape=self._shape())

    # ------------------------------------------------------------------ UI
    def _make_plot(self, color=None):
        axes = {"left": DragAxis("left"), "bottom": DragAxis("bottom")}
        for a in axes.values():
            a.autoscale_requested = self._axis_autoscale
            a.enableAutoSIPrefix(False)
        w = pg.PlotWidget(axisItems=axes)
        w.setBackground("w")
        p = w.getPlotItem()
        p.showGrid(x=True, y=True, alpha=0.15)
        p.hideButtons()
        p.vb.disableAutoRange()
        p.vb.setMouseMode(pg.ViewBox.RectMode if self.rect_mode else pg.ViewBox.PanMode)
        p.getAxis("left").setWidth(AXIS_WIDTH)
        w.setFocusPolicy(QtCore.Qt.NoFocus)
        w.scene().sigMouseMoved.connect(lambda pos, p=p: self._on_mouse(p, pos))
        return w, p

    def _build_ui(self):
        a, d = self.abf, self.data
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        hsplit = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        outer.addWidget(hsplit)

        self.plot_split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.plot_split.setHandleWidth(7)
        self.plot_split.setStyleSheet("QSplitter::handle { background: #d0d3d8; }"
                                      "QSplitter::handle:hover { background: #8aa4c8; }")
        self.plot_widgets, self.plots, self.curves, self.ov_curves = [], [], [], []
        for ch in range(d.nch):
            w, p = self._make_plot()
            p.getAxis("left").setLabel(f"{self.names[ch]} ({a.adcUnits[ch]})", color=TRACE_COLORS[ch % 6])
            ov = pg.PlotCurveItem(pen=pg.mkPen((150, 150, 150, 110), width=1))
            p.addItem(ov)
            c = pg.PlotCurveItem(pen=pg.mkPen(TRACE_COLORS[ch % 6], width=1))
            c.setZValue(10)
            p.addItem(c)
            if ch > 0:
                p.setXLink(self.plots[0])
            self.plot_widgets.append(w)
            self.plots.append(p)
            self.curves.append(c)
            self.ov_curves.append(ov)
            self.plot_split.addWidget(w)
        cw, self.cmd_plot = self._make_plot()
        self.cmd_widget = cw
        self.cmd_plot.setXLink(self.plots[0])
        self.cmd_plot.getAxis("left").setLabel(f"Cmd ({a.dacUnits[0] if a.dacUnits else ''})")
        self.cmd_curves = []
        for ch in range(d.nch):
            cc = pg.PlotCurveItem(pen=pg.mkPen(CMD_COLORS[ch % 4], width=1))
            self.cmd_plot.addItem(cc)
            self.cmd_curves.append(cc)
        self.plot_split.addWidget(cw)
        for i in range(d.nch):
            self.plot_split.setStretchFactor(i, 3)
        self.plot_split.setStretchFactor(d.nch, 1)
        cw.setVisible(self.show_cmd)
        hsplit.addWidget(self.plot_split)

        self.plots[0].vb.sigXRangeChanged.connect(lambda *_: self._schedule())
        self.plots[0].vb.sigResized.connect(lambda *_: self._schedule())
        self.plots[0].vb.sigRangeChanged.connect(lambda *_: (self._update_delta_labels(), self._sync_range_fields()))
        for p in self.plots[1:]:
            p.vb.sigRangeChanged.connect(lambda *_: self._sync_range_fields())

        hsplit.addWidget(self._build_panel())
        hsplit.setStretchFactor(0, 1)
        hsplit.setStretchFactor(1, 0)
        hsplit.setSizes([1000, 370])
        self._update_x_axes()

    def _build_panel(self):
        a, d = self.abf, self.data
        side = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(side)
        lay.setContentsMargins(6, 6, 6, 6)

        chans = ", ".join(f"{n} ({u})" for n, u in zip(self.names, a.adcUnits))
        mode = MODES.get(getattr(a, "nOperationMode", None), "?")
        info = QtWidgets.QLabel(
            f"<b>{os.path.basename(d.path)}</b><br>"
            f"{a.abfDateTimeString} · ABF {a.abfVersionString}<br>"
            f"协议: {a.protocol}<br>模式: {mode} · {d.fs / 1000:g} kHz<br>"
            f"Sweeps: {d.sweep_count} × {d.max_sweep_len / d.fs:g} s · 总长 {d.npts / d.fs:.3f} s<br>"
            f"通道: {chans}<br>Tags: {len(a.tagComments)}")
        info.setWordWrap(True)
        info.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        info.setStyleSheet("font-size: 11px;")
        lay.addWidget(info)

        g = QtWidgets.QGroupBox("Sweep")
        gl = QtWidgets.QGridLayout(g)
        self.sweep_spin = QtWidgets.QSpinBox()
        self.sweep_spin.setRange(1, max(1, d.sweep_count))
        self.sweep_spin.setFocusPolicy(QtCore.Qt.ClickFocus)
        self.sweep_spin.valueChanged.connect(lambda v: self.set_sweep(v - 1))
        gl.addWidget(self.sweep_spin, 0, 0)
        gl.addWidget(QtWidgets.QLabel(f"/ {d.sweep_count}"), 0, 1)
        self.cb_cont = QtWidgets.QCheckBox("连续模式 (T)")
        self.cb_overlay = QtWidgets.QCheckBox("叠加全部 (O)")
        self.cb_cmd = QtWidgets.QCheckBox("命令波形 (C)")
        for cb, val in ((self.cb_cont, self.continuous), (self.cb_overlay, self.overlay), (self.cb_cmd, self.show_cmd)):
            cb.setChecked(val)
            cb.setFocusPolicy(QtCore.Qt.NoFocus)
        self.cb_cont.setEnabled(d.sweep_count > 1)
        self.cb_overlay.setEnabled(d.sweep_count > 1)
        self.cb_cont.toggled.connect(self._set_continuous)
        self.cb_overlay.toggled.connect(self._set_overlay)
        self.cb_cmd.toggled.connect(self._set_cmd)
        gl.addWidget(self.cb_cont, 1, 0, 1, 2)
        gl.addWidget(self.cb_overlay, 2, 0, 1, 2)
        gl.addWidget(self.cb_cmd, 3, 0, 1, 2)
        lay.addWidget(g)

        g = QtWidgets.QGroupBox("通道")
        cl = QtWidgets.QVBoxLayout(g)
        self.ch_checks = []
        for i, (n, u) in enumerate(zip(self.names, a.adcUnits)):
            cb = QtWidgets.QCheckBox(f"{i}: {n} ({u})")
            cb.setChecked(True)
            cb.setFocusPolicy(QtCore.Qt.NoFocus)
            cb.toggled.connect(self._channel_visibility)
            cl.addWidget(cb)
            self.ch_checks.append(cb)
        lay.addWidget(g)

        g = QtWidgets.QGroupBox("显示范围（回车生效）")
        rl = QtWidgets.QGridLayout(g)
        self.x_min, self.x_max = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        for w in (self.x_min, self.x_max):
            w.setFixedWidth(95)
            w.returnPressed.connect(self.apply_x_range)
        rl.addWidget(QtWidgets.QLabel("X (s)"), 0, 0)
        rl.addWidget(self.x_min, 0, 1)
        rl.addWidget(self.x_max, 0, 2)
        self.y_edits = []
        for i in range(d.nch):
            lo, hi = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
            for w in (lo, hi):
                w.setFixedWidth(95)
                w.returnPressed.connect(lambda i=i: self.apply_y_range(i))
            rl.addWidget(QtWidgets.QLabel(f"Y{i} ({a.adcUnits[i]})"), i + 1, 0)
            rl.addWidget(lo, i + 1, 1)
            rl.addWidget(hi, i + 1, 2)
            self.y_edits.append((lo, hi))
        lay.addWidget(g)

        g = QtWidgets.QGroupBox("Cursor  (1/2/3/4 放置, K 显隐)")
        cl = QtWidgets.QVBoxLayout(g)
        self.cursor_text = QtWidgets.QPlainTextEdit()
        self.cursor_text.setReadOnly(True)
        self.cursor_text.setFocusPolicy(QtCore.Qt.ClickFocus)
        f = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        f.setPointSize(10)
        self.cursor_text.setFont(f)
        self.cursor_text.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.cursor_text.setMinimumHeight(210)
        cl.addWidget(self.cursor_text)
        btn = QtWidgets.QPushButton("复制读数 (⇧⌘C)")
        btn.setFocusPolicy(QtCore.Qt.NoFocus)
        btn.clicked.connect(self.copy_readout)
        cl.addWidget(btn)
        lay.addWidget(g, 2)

        g = QtWidgets.QGroupBox("Tags（双击跳转, G / ⇧G）")
        tl = QtWidgets.QVBoxLayout(g)
        self.tag_list = QtWidgets.QListWidget()
        self.tag_list.setFocusPolicy(QtCore.Qt.ClickFocus)
        for i, (t, c) in enumerate(zip(a.tagTimesSec, a.tagComments)):
            sw = int(np.floor(a.tagSweeps[i])) + 1 if d.sweep_count > 1 else None
            self.tag_list.addItem(f"{i + 1:>2}. {t:9.3f} s" + (f"  (sweep {sw})" if sw else "") + f"   {c}")
        if not a.tagComments:
            self.tag_list.addItem("（无 tag）")
        self.tag_list.itemActivated.connect(lambda it: self.jump_to_tag(self.tag_list.row(it)))
        tl.addWidget(self.tag_list)
        lay.addWidget(g, 1)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(330)
        return scroll

    def _visible_plot_items(self):
        out = [p for p, w in zip(self.plots, self.plot_widgets) if w.isVisibleTo(self)]
        if self.show_cmd:
            out.append(self.cmd_plot)
        return out

    def _update_x_axes(self):
        allp = self.plots + [self.cmd_plot]
        vis = self._visible_plot_items()
        last = vis[-1] if vis else None
        for p in allp:
            ax = p.getAxis("bottom")
            if p is last:
                ax.setStyle(showValues=True)
                ax.setHeight(None)
                ax.setLabel("Time (s)" + ("  [连续]" if self.continuous else ""))
            else:
                ax.setStyle(showValues=False)
                ax.setLabel("")
                ax.setHeight(6)

    def _channel_visibility(self):
        for w, cb in zip(self.plot_widgets, self.ch_checks):
            w.setVisible(cb.isChecked())
        self._update_x_axes()
        self._update_readout()

    # ------------------------------------------------------------ 数据区间
    def _segments(self):
        """返回 [(s0, n, xoff)]：主曲线所画的数据段。"""
        d = self.data
        if self.continuous:
            return [(0, d.npts, 0.0)]
        s = self.sweep
        return [(int(d.sweep_starts[s]), int(d.sweep_lens[s]), 0.0)]

    def _x_extent(self):
        d = self.data
        if self.continuous:
            return 0.0, d.npts / d.fs
        return 0.0, d.sweep_lens[self.sweep] / d.fs

    def _index_at(self, t):
        s0, n, xoff = self._segments()[0]
        return s0 + int(np.clip(round((t - xoff) * self.data.fs), 0, n - 1))

    # ------------------------------------------------------------ 绘制
    def _schedule(self):
        if not self._redraw_timer.isActive():
            self._redraw_timer.start()

    def _content_changed(self):
        """sweep / 模式变化：重画曲线、tag、标题、读数。"""
        self._redraw_curves()
        self._draw_tags()
        self._update_title()
        self._schedule_readout()

    def _redraw_curves(self):
        d = self.data
        vb = self.plots[0].vb
        xa, xb = vb.viewRange()[0]
        width = max(int(vb.width()), 200)
        s0, n, xoff = self._segments()[0]
        for ch in range(d.nch):
            if not self.ch_checks[ch].isChecked():
                continue
            r = d.envelope(ch, s0, n, xoff, xa, xb, width)
            if r is None:
                self.curves[ch].setData([], [])
                self.disp[ch] = (np.array([]), np.array([]))
            else:
                self.curves[ch].setData(r[0], r[1], skipFiniteCheck=True)
                self.disp[ch] = r
            if self.overlay and not self.continuous:
                xs, ys = [], []
                for s in range(d.sweep_count):
                    if s == self.sweep:
                        continue
                    rr = d.envelope(ch, int(d.sweep_starts[s]), int(d.sweep_lens[s]), 0.0, xa, xb, width)
                    if rr is not None:
                        xs += [rr[0], [np.nan]]
                        ys += [rr[1], [np.nan]]
                if xs:
                    X, Y = np.concatenate(xs), np.concatenate(ys).astype(np.float32)
                    self.ov_curves[ch].setData(X, Y, connect="finite")
                    self.disp_overlay[ch] = Y
                else:
                    self.ov_curves[ch].setData([], [])
            else:
                self.ov_curves[ch].setData([], [])
                self.disp_overlay.pop(ch, None)

        if self.show_cmd:
            for ch, cc in enumerate(self.cmd_curves):
                xs, ys = [], []
                if self.continuous:
                    L = d.sweep_starts
                    if d.sweep_count <= 2000:
                        for s in range(d.sweep_count):
                            t0 = L[s] / d.fs
                            if t0 > xb or t0 + d.sweep_lens[s] / d.fs < xa:
                                continue
                            y = d.cmd(ch, s)
                            if y is None:
                                continue
                            seg_px = width * (d.sweep_lens[s] / d.fs) / max(xb - xa, 1e-12)
                            r = env_from_array(y, t0, d.fs, xa, xb, max(seg_px, 20))
                            if r is not None:
                                xs += [r[0], [np.nan]]
                                ys += [r[1], [np.nan]]
                else:
                    y = d.cmd(ch, self.sweep)
                    if y is not None:
                        r = env_from_array(y, 0.0, d.fs, xa, xb, width)
                        if r is not None:
                            xs, ys = [r[0]], [r[1]]
                if xs:
                    cc.setData(np.concatenate(xs), np.concatenate(ys).astype(np.float32), connect="finite")
                else:
                    cc.setData([], [])

    def _update_title(self):
        d = self.data
        name = os.path.basename(d.path)
        if self.continuous:
            t = f"{name}   连续 {d.npts / d.fs:.3f} s"
        else:
            t = f"{name}   sweep {self.sweep + 1} / {d.sweep_count}" + ("   (叠加)" if self.overlay else "")
        self.plots[0].setTitle(t, size="10pt")

    def _tag_x(self, i):
        a, d = self.abf, self.data
        if d.sweep_count <= 1:
            return float(a.tagTimesSec[i])
        ts = a.tagSweeps[i]
        if self.continuous:
            return float(ts * a.sweepLengthSec)
        sw = int(np.floor(ts))
        if sw != self.sweep:
            return None
        return float((ts - sw) * a.sweepLengthSec)

    def _draw_tags(self):
        for p, it in getattr(self, "tag_items", []):
            p.removeItem(it)
        self.tag_items = []
        for i, c in enumerate(self.abf.tagComments):
            x = self._tag_x(i)
            if x is None:
                continue
            for j, p in enumerate(self.plots + [self.cmd_plot]):
                kw = {}
                if j == 0:
                    kw = dict(label=c, labelOpts=dict(position=0.92, color="#8e44ad",
                                                       fill=(255, 255, 255, 200), movable=False))
                ln = pg.InfiniteLine(pos=x, angle=90, movable=False,
                                     pen=pg.mkPen("#8e44ad", width=1, style=QtCore.Qt.DotLine), **kw)
                ln.setZValue(5)
                p.addItem(ln)
                self.tag_items.append((p, ln))

    # ------------------------------------------------------------ cursor
    def _init_cursors(self):
        lo, hi = self._x_extent()
        if any(v is not None and not (lo <= v <= hi) for v in self.cursor_pos.values()):
            self.cursor_pos = {}
        if not self.cursor_pos:
            w = hi - lo
            self.cursor_pos = {1: lo + 0.3 * w, 2: lo + 0.6 * w, 3: None, 4: None}
        self.cursor_lines = {}
        for k, (color, style) in CURSOR_STYLE.items():
            self.cursor_lines[k] = []
            for p in self.plots + [self.cmd_plot]:
                top = p is self.plots[0]
                ln = pg.InfiniteLine(
                    pos=self.cursor_pos.get(k) or 0.0, angle=90, movable=True,
                    pen=pg.mkPen(color, width=1.5, style=style),
                    hoverPen=pg.mkPen(color, width=3, style=style),
                    label=str(k) if top else None,
                    labelOpts=dict(position=0.03, color=color, fill=(255, 255, 255, 220)) if top else None)
                ln.setZValue(20)
                ln.sigPositionChanged.connect(lambda line, k=k: self._cursor_moved(k, line))
                p.addItem(ln, ignoreBounds=True)
                self.cursor_lines[k].append(ln)
        self.delta_labels = []
        for pair, color in (((1, 2), CURSOR_STYLE[1][0]), ((3, 4), CURSOR_STYLE[3][0])):
            ti = pg.TextItem("", color=color, anchor=(0.5, 0), fill=pg.mkBrush(255, 255, 255, 225),
                             border=pg.mkPen(color))
            ti.setZValue(30)
            self.plots[0].addItem(ti, ignoreBounds=True)
            self.delta_labels.append((pair, ti))
        self._refresh_cursor_visibility()

    def _refresh_cursor_visibility(self):
        for k, lines in self.cursor_lines.items():
            vis = self.cursors_on and self.cursor_pos.get(k) is not None
            for ln in lines:
                ln.setVisible(vis)
        self._update_delta_labels()
        self._schedule_readout()

    def _cursor_moved(self, k, line):
        if self._syncing:
            return
        self._syncing = True
        x = line.value()
        self.cursor_pos[k] = x
        for ln in self.cursor_lines[k]:
            if ln is not line:
                ln.setValue(x)
        self._syncing = False
        self._update_delta_labels()
        self._schedule_readout()

    def place_cursor(self, k):
        x = self.mouse_x
        if x is None:
            x0, x1 = self.plots[0].vb.viewRange()[0]
            x = (x0 + x1) / 2
        self.cursor_pos[k] = x
        self._syncing = True
        for ln in self.cursor_lines[k]:
            ln.setValue(x)
        self._syncing = False
        self.cursors_on = True
        self._refresh_cursor_visibility()

    def toggle_cursors(self):
        self.cursors_on = not self.cursors_on
        self._refresh_cursor_visibility()

    def _update_delta_labels(self):
        if not getattr(self, "delta_labels", None):
            return
        (x0, x1), (y0, y1) = self.plots[0].vb.viewRange()
        for (a, b), ti in self.delta_labels:
            pa, pb = self.cursor_pos.get(a), self.cursor_pos.get(b)
            if not self.cursors_on or pa is None or pb is None:
                ti.setVisible(False)
                continue
            ti.setText(f"Δt{a}{b} = {fmt_time(pb - pa)}")
            m = 0.08 * (x1 - x0)
            ti.setPos(float(np.clip((pa + pb) / 2, x0 + m, x1 - m)),
                      y1 - (0.0 if a == 1 else 0.09) * (y1 - y0))
            ti.setVisible(True)

    def _schedule_readout(self):
        self._readout_timer.start()

    def _readout_lines(self):
        a, d = self.abf, self.data
        pos = {k: v for k, v in sorted(self.cursor_pos.items()) if v is not None}
        if not pos:
            return ["（没有放置 cursor，按 1/2/3/4 放置）"]
        chans = [ch for ch in range(d.nch) if self.ch_checks[ch].isChecked()]
        idx = {k: self._index_at(t) for k, t in pos.items()}
        vals = {ch: {k: d.value(ch, i) for k, i in idx.items()} for ch in chans}
        names = {ch: f"{self.names[ch]}({a.adcUnits[ch]})" for ch in chans}
        cw = max([11] + [len(names[ch]) + 2 for ch in chans])
        out = ["     " + f"{'t':>11}" + "".join(f"{names[ch]:>{cw}}" for ch in chans)]
        for k, t in pos.items():
            out.append(f"C{k}   {fmt_time(t):>11}" + "".join(f"{fmt(vals[ch][k]):>{cw}}" for ch in chans))
        pairs = [(p, q) for p, q in ((1, 2), (3, 4)) if p in pos and q in pos]
        if pairs:
            out.append("")
        for p, q in pairs:
            dt = pos[q] - pos[p]
            out.append(f"Δt{p}{q} {fmt_time(dt):>11}" +
                       "".join(f"{fmt(vals[ch][q] - vals[ch][p]):>{cw}}" for ch in chans))
            if dt:
                out.append(f"      1/Δt{p}{q} = {1 / abs(dt):.4g} Hz")
        for ch in chans:
            first = True
            for p, q in pairs:
                i0, i1 = sorted((idx[p], idx[q]))
                s = d.stats(ch, i0, i1 + 1)
                if s is None:
                    continue
                if first:
                    out += ["", f"[{self.names[ch]} {a.adcUnits[ch]}]"]
                    first = False
                mean, lo, hi = s
                out.append(f" {p}–{q}  mean {fmt(mean)}   p-p {fmt(hi - lo)}")
                out.append(f"       min {fmt(lo)}   max {fmt(hi)}")
        return out

    def _update_readout(self):
        self.cursor_text.setPlainText("\n".join(self._readout_lines()))

    def readout_text(self):
        self._update_readout()
        where = "连续" if self.continuous else f"sweep {self.sweep + 1}"
        return f"{os.path.basename(self.data.path)}  {where}\n" + self.cursor_text.toPlainText()

    def copy_readout(self):
        QtWidgets.QApplication.clipboard().setText(self.readout_text())
        self.status.emit("Cursor 读数已复制", 2000)

    # ------------------------------------------------------------ 操作
    def set_sweep(self, s):
        d = self.data
        s = int(np.clip(s, 0, d.sweep_count - 1))
        if self.continuous and d.sweep_count > 1:
            t0 = d.sweep_starts[s] / d.fs
            self.plots[0].setXRange(t0, t0 + d.sweep_lens[s] / d.fs, padding=0)
        self.sweep = s
        if not self.continuous:
            self._content_changed()
        self.sweep_spin.blockSignals(True)
        self.sweep_spin.setValue(s + 1)
        self.sweep_spin.blockSignals(False)

    def step(self, k):
        if self.continuous:
            x0, x1 = self.plots[0].vb.viewRange()[0]
            w = (x1 - x0) * 0.5 * k
            self.plots[0].setXRange(x0 + w, x1 + w, padding=0)
        else:
            self.set_sweep(self.sweep + k)

    def first_sweep(self):
        self.set_sweep(0)

    def last_sweep(self):
        self.set_sweep(self.data.sweep_count - 1)

    def _set_continuous(self, on):
        d = self.data
        self.continuous = on
        self._update_x_axes()
        if on:
            t0 = d.sweep_starts[self.sweep] / d.fs
            self.plots[0].setXRange(t0, t0 + d.sweep_lens[self.sweep] / d.fs, padding=0)
        else:
            self.plots[0].setXRange(*self._x_extent(), padding=0)
        self._content_changed()

    def _set_overlay(self, on):
        self.overlay = on
        self._content_changed()

    def _default_split(self):
        n = self.data.nch
        self.plot_split.setSizes([300] * n + [120 if self.show_cmd else 0])

    def _set_cmd(self, on):
        self.show_cmd = on
        self.cmd_widget.setVisible(on)
        if on and self.plot_split.sizes()[-1] < 60:
            sizes = self.plot_split.sizes()
            total = sum(sizes)
            sizes = [int(v * 0.82) for v in sizes[:-1]] + [int(total * 0.18)]
            self.plot_split.setSizes(sizes)
        self._update_x_axes()
        self._redraw_curves()
        if on:
            QtCore.QTimer.singleShot(0, self._fit_cmd_y)

    def toggle(self, which):
        cb = {"cont": self.cb_cont, "overlay": self.cb_overlay, "cmd": self.cb_cmd}[which]
        if cb.isEnabled():
            cb.toggle()

    def toggle_rect(self):
        self.rect_mode = not self.rect_mode
        for p in self.plots + [self.cmd_plot]:
            p.vb.setMouseMode(pg.ViewBox.RectMode if self.rect_mode else pg.ViewBox.PanMode)
        self.status.emit("框选缩放模式" if self.rect_mode else "拖动平移模式", 2000)

    def zoom_x(self, f):
        x0, x1 = self.plots[0].vb.viewRange()[0]
        c, h = (x0 + x1) / 2, (x1 - x0) / 2 * f
        self.plots[0].setXRange(c - h, c + h, padding=0)

    def zoom_y(self, f):
        for p in self.plots:
            y0, y1 = p.vb.viewRange()[1]
            c, h = (y0 + y1) / 2, (y1 - y0) / 2 * f
            p.setYRange(c - h, c + h, padding=0)

    def fit_x(self):
        self.plots[0].setXRange(*self._x_extent(), padding=0)

    def _fit_plot_y(self, ch):
        if ch not in self.disp:
            return
        ys = [self.disp[ch][1]]
        if ch in self.disp_overlay:
            ys.append(self.disp_overlay[ch])
        y = np.concatenate([np.asarray(v, dtype=np.float32) for v in ys if len(v)]) if any(len(v) for v in ys) else None
        if y is None or not np.isfinite(y).any():
            return
        lo, hi = float(np.nanmin(y)), float(np.nanmax(y))
        pad = (hi - lo) * 0.05 or 1.0
        self.plots[ch].setYRange(lo - pad, hi + pad, padding=0)

    def _fit_cmd_y(self):
        ys = [c.getData()[1] for c in self.cmd_curves if c.getData()[1] is not None and len(c.getData()[1])]
        if not ys:
            return
        y = np.concatenate(ys)
        if not np.isfinite(y).any():
            return
        lo, hi = float(np.nanmin(y)), float(np.nanmax(y))
        pad = (hi - lo) * 0.1 or 1.0
        self.cmd_plot.setYRange(lo - pad, hi + pad, padding=0)

    def fit_y(self):
        self._redraw_curves()
        for ch in range(self.data.nch):
            self._fit_plot_y(ch)
        if self.show_cmd:
            self._fit_cmd_y()

    def auto_all(self):
        self.fit_x()
        self.fit_y()

    def _axis_autoscale(self, ax, vb):
        if ax == 0:
            self.fit_x()
            return
        if vb is self.cmd_plot.vb:
            self._fit_cmd_y()
            return
        for ch, p in enumerate(self.plots):
            if p.vb is vb:
                self._redraw_curves()
                self._fit_plot_y(ch)

    def apply_x_range(self):
        try:
            lo, hi = float(self.x_min.text()), float(self.x_max.text())
        except ValueError:
            return
        if hi > lo:
            self.plots[0].setXRange(lo, hi, padding=0)
        self.window().setFocus()

    def apply_y_range(self, ch):
        lo_e, hi_e = self.y_edits[ch]
        try:
            lo, hi = float(lo_e.text()), float(hi_e.text())
        except ValueError:
            return
        if hi > lo:
            self.plots[ch].setYRange(lo, hi, padding=0)
        self.window().setFocus()

    def _sync_range_fields(self):
        x0, x1 = self.plots[0].vb.viewRange()[0]
        if not (self.x_min.hasFocus() or self.x_max.hasFocus()):
            self.x_min.setText(f"{x0:.6g}")
            self.x_max.setText(f"{x1:.6g}")
        for p, (lo_e, hi_e) in zip(self.plots, self.y_edits):
            if not (lo_e.hasFocus() or hi_e.hasFocus()):
                y0, y1 = p.vb.viewRange()[1]
                lo_e.setText(f"{y0:.6g}")
                hi_e.setText(f"{y1:.6g}")

    def jump_to_tag(self, i):
        a = self.abf
        if i >= len(a.tagComments):
            return
        x0, x1 = self.plots[0].vb.viewRange()[0]
        w = x1 - x0
        if not self.continuous and self.data.sweep_count > 1:
            self.set_sweep(int(np.floor(a.tagSweeps[i])))
        x = self._tag_x(i)
        if x is None:
            return
        self.plots[0].setXRange(x - w / 2, x + w / 2, padding=0)
        self._current_tag = i
        self.tag_list.setCurrentRow(i)
        self.status.emit(f"Tag {i + 1}: {a.tagComments[i]}  @ {a.tagTimesSec[i]:.3f} s", 4000)

    def next_tag(self, k):
        n = len(self.abf.tagComments)
        if not n:
            self.status.emit("这个文件没有 tag", 2000)
            return
        cur = self._current_tag if self._current_tag is not None else (-1 if k > 0 else n)
        self.jump_to_tag(int(np.clip(cur + k, 0, n - 1)))

    def _on_mouse(self, p, pos):
        if not p.sceneBoundingRect().contains(pos):
            return
        mp = p.vb.mapSceneToView(pos)
        self.mouse_x = mp.x()
        if p in self.plots:
            ch = self.plots.index(p)
            u = self.abf.adcUnits[ch]
            v = self.data.value(ch, self._index_at(mp.x()))
            self.status.emit(f"t = {mp.x():.6g} s    鼠标 Y = {mp.y():.5g} {u}    数据 = {fmt(v)} {u}", 0)
        else:
            self.status.emit(f"t = {mp.x():.6g} s    Cmd = {mp.y():.5g}", 0)

    def show_header(self):
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"ABF Header — {os.path.basename(self.data.path)}")
        dlg.resize(700, 800)
        lay = QtWidgets.QVBoxLayout(dlg)
        t = QtWidgets.QPlainTextEdit(self.abf.headerText)
        t.setReadOnly(True)
        t.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
        lay.addWidget(t)
        dlg.show()

    def close_data(self):
        self._redraw_timer.stop()
        self._readout_timer.stop()
        self.data.close()


# ================================================================ 主窗口
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.settings = QtCore.QSettings("jonway", "abfview")
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setElideMode(QtCore.Qt.ElideMiddle)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)

        self.placeholder = QtWidgets.QLabel("⌘O 打开 ABF（可多选）或把文件拖进来\n\n按 H 查看快捷键")
        self.placeholder.setAlignment(QtCore.Qt.AlignCenter)
        self.placeholder.setStyleSheet("color: #888; font-size: 16px;")
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)
        self.setAcceptDrops(True)
        self._build_shortcuts()

        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1450, 880)

    def view(self):
        return self.tabs.currentWidget()

    def _build_shortcuts(self):
        def sc(key, fn):
            s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            s.setContext(QtCore.Qt.WindowShortcut)
            s.activated.connect(fn)

        def v(method, *args):
            def f():
                w = self.view()
                if w is not None:
                    getattr(w, method)(*args)
            return f

        sc(QtGui.QKeySequence.Open, self.open_dialog)
        sc(QtGui.QKeySequence.Close, lambda: self.close_tab(self.tabs.currentIndex()))
        sc(QtGui.QKeySequence.NextChild, lambda: self._cycle_tab(+1))
        sc(QtGui.QKeySequence.PreviousChild, lambda: self._cycle_tab(-1))
        if sys.platform == "darwin":
            sc("Meta+Tab", lambda: self._cycle_tab(+1))
            sc("Meta+Shift+Tab", lambda: self._cycle_tab(-1))
        for i in range(1, 10):
            sc(f"Ctrl+{i}", lambda i=i: self.tabs.setCurrentIndex(min(i, self.tabs.count()) - 1))
        sc("[", lambda: self.step_file(-1))
        sc("]", lambda: self.step_file(+1))
        sc("I", v("show_header"))
        sc("H", self.show_help)
        sc("Left", v("step", -1))
        sc("Right", v("step", +1))
        sc("Home", v("first_sweep"))
        sc("End", v("last_sweep"))
        sc("T", v("toggle", "cont"))
        sc("O", v("toggle", "overlay"))
        sc("C", v("toggle", "cmd"))
        sc("Up", v("zoom_x", 0.5))
        sc("Down", v("zoom_x", 2.0))
        sc("Shift+Up", v("zoom_y", 0.5))
        sc("Shift+Down", v("zoom_y", 2.0))
        sc("A", v("auto_all"))
        sc("X", v("fit_x"))
        sc("Y", v("fit_y"))
        sc("Z", v("toggle_rect"))
        sc("K", v("toggle_cursors"))
        for k in CURSOR_STYLE:
            sc(str(k), v("place_cursor", k))
        sc("G", v("next_tag", +1))
        sc("Shift+G", v("next_tag", -1))
        sc("Ctrl+Shift+C", v("copy_readout"))

    # ------------------------------------------------------------ 文件
    def open_dialog(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "打开 ABF", start, "ABF files (*.abf *.ABF);;All files (*)")
        if paths:
            self.open_files(paths)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def _make_view(self, path, state=None):
        try:
            data = AbfData(path)
            view = FileView(data, state=state)
        except Exception as ex:
            QtWidgets.QMessageBox.critical(self, "无法打开", f"{path}\n\n{ex}")
            return None
        view.status.connect(lambda msg, ms: self.statusBar().showMessage(msg, ms))
        self.settings.setValue("last_dir", os.path.dirname(os.path.abspath(path)))
        return view

    def open_files(self, paths):
        last = None
        for path in paths:
            path = os.path.abspath(path)
            if os.path.isdir(path) or not os.path.exists(path):
                continue
            for i in range(self.tabs.count()):
                if self.tabs.widget(i).data.path == path:
                    last = i
                    break
            else:
                view = self._make_view(path)
                if view is None:
                    continue
                last = self.tabs.addTab(view, os.path.basename(path))
                self.tabs.setTabToolTip(last, path)
        if last is not None:
            self.stack.setCurrentWidget(self.tabs)
            self.tabs.setCurrentIndex(last)
            self.setFocus()

    def step_file(self, k):
        cur = self.view()
        if cur is None:
            return
        folder = os.path.dirname(cur.data.path)
        files = sorted(f for f in os.listdir(folder) if f.lower().endswith(".abf"))
        try:
            i = files.index(os.path.basename(cur.data.path))
        except ValueError:
            return
        j = i + k
        if not 0 <= j < len(files):
            self.statusBar().showMessage("已经是文件夹里的第一个 / 最后一个文件", 2000)
            return
        path = os.path.join(folder, files[j])
        for t in range(self.tabs.count()):
            if self.tabs.widget(t).data.path == path:
                self.tabs.setCurrentIndex(t)
                return
        view = self._make_view(path, state=cur.state())
        if view is None:
            return
        idx = self.tabs.currentIndex()
        self.tabs.insertTab(idx, view, files[j])
        self.tabs.setTabToolTip(idx, path)
        self.tabs.setCurrentIndex(idx)
        self.tabs.removeTab(idx + 1)
        cur.close_data()
        cur.deleteLater()
        self.setFocus()

    def close_tab(self, i):
        if i < 0:
            return
        w = self.tabs.widget(i)
        self.tabs.removeTab(i)
        w.close_data()
        w.deleteLater()
        if self.tabs.count() == 0:
            self.stack.setCurrentWidget(self.placeholder)
            self.setWindowTitle(APP_NAME)

    def _cycle_tab(self, k):
        n = self.tabs.count()
        if n:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + k) % n)

    def _tab_changed(self, i):
        w = self.tabs.widget(i)
        if w is not None:
            self.setWindowTitle(f"{os.path.basename(w.data.path)} — {APP_NAME}")
            self.statusBar().clearMessage()
            self.setFocus()

    def show_help(self):
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("快捷键")
        box.setText(f"<pre style='font-size:12px'>{HELP_TEXT}</pre>")
        box.exec()

    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry())
        while self.tabs.count():
            self.close_tab(0)
        super().closeEvent(e)


class App(QtWidgets.QApplication):
    """macOS：接收 Finder 双击 / 打开方式 发来的文件（已运行时打开为新标签页）。"""

    def __init__(self, argv):
        super().__init__(argv)
        self.window = None
        self.pending = []

    def event(self, e):
        if e.type() == QtCore.QEvent.FileOpen:
            if self.window is not None:
                self.window.open_files([e.file()])
                self.window.raise_()
                self.window.activateWindow()
            else:
                self.pending.append(e.file())
            return True
        return super().event(e)


def main():
    app = App(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    selftest = "--selftest" in sys.argv
    w = MainWindow()
    app.window = w
    files = [a for a in sys.argv[1:] if not a.startswith("-") and os.path.isfile(a)]
    w.show()
    if files or app.pending:
        w.open_files(files + app.pending)
    w.raise_()
    if selftest:
        # 打包后的冒烟测试：打开文件、切换各种模式、然后退出
        def run():
            ok = w.tabs.count() == len(files)
            for i in range(w.tabs.count()):
                w.tabs.setCurrentIndex(i)
                v = w.view()
                for which in ("cont", "overlay", "cmd"):
                    v.toggle(which)
                    v.toggle(which)
                v.auto_all()
                v.place_cursor(3)
                ok = ok and bool(v.readout_text())
            print("SELFTEST OK" if ok else "SELFTEST FAILED", flush=True)
            app.exit(0 if ok else 1)
        QtCore.QTimer.singleShot(500, run)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
