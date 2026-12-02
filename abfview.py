#!/usr/bin/env python3
"""
ABF Viewer —— 快速 ABF 查看器（类 Clampfit 浏览体验）

* 只解析文件头 + 内存映射数据：打开任何大小的文件都只要几毫秒
* 多级 min/max 降采样：每次只画屏幕像素数量级的点，缩放/拖动不卡
* 标签页：多个 ABF 同时打开
* Clampfit 式缩放：坐标轴上拖出一段放大、缩放历史、底部缩略图拉条、四根 cursor 量 Δt

依赖: pip3 install pyabf pyqtgraph PySide6
用法: python3 abfview.py [a.abf b.abf ...]   （也可以拖进窗口）
按 H 查看全部快捷键
"""
import functools
import os
import sys
import threading

import numpy as np
import pyabf
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

__version__ = "0.3.0"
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
  F8 / ⇧F8      在当前标签页里换成同文件夹的下一个 / 上一个 ABF（也可 ] / [）
  I             显示完整 ABF 头信息

浏览
  . / ,         下一个 / 上一个 sweep（同 Clampfit，按不按 ⇧ 都行；也可 → / ←）
                连续模式下为左右平移半屏
  Home / End    第一个 / 最后一个 sweep
  Enter         只看当前 sweep ↔ 叠加全部 sweep（也可 O）
  T             sweep 模式 ↔ 连续（拼接）模式
  C             显示 / 隐藏刺激命令波形

缩放（照 Clampfit 的习惯；绘图区上方工具栏有对应按钮）
  在坐标轴上拖出一段     该轴放大到这一段（鼠标是放大镜，拖动时显示选区带）
  ⌘ + 拖动绘图区       区域缩放（Zoom Area）：X、Y 一起放大到框住的范围
  Y 轴栏左下 ▲ ▼        该通道 Y 放大 / 缩小 ×2（以中间为准）
  X 轴左端 ◀ ▶         X 缩小 / 放大 ×2（左端不动）
  双击坐标轴           设置该轴范围
  右键坐标轴 / 绘图区    菜单：自动缩放、满量程、×2、cursor 之间、设置范围…
  ⇧ + 拖动坐标轴       平移该轴      ⌥ + 拖动坐标轴  拉伸 / 压缩 scale
  滚轮                缩放；在坐标轴上滚动只缩放该轴
  拖动通道之间的分隔线   改变各通道的高度
  ⌘Z 或 ⌫  上一视图（撤销缩放 / 平移）    ⇧⌘Z  重做
  Y  全部 Y 自动（可见数据占 90%）   X  X 全程   ⇧A  满量程（X 全程 + Y 采集满量程）
  A  全局适配（X 全程 + Y 自动）    B  X 缩放到 cursor 之间
  ↑ / ↓  X 放大 / 缩小（左端不动）  ⇧↑ / ⇧↓  Y 放大 / 缩小   PgUp / PgDn  Y 上下平移
  F  Y 跟随：翻 sweep / 平移时自动适配 Y
  Z  绘图区普通拖动：平移 ↔ 框选缩放
  右侧面板直接输入 X / Y 范围，回车生效

缩略图（底部，V 显示 / 隐藏）
  拖动蓝框 = 平移     拖动蓝框两边 = 缩放
  在框外拖出一段 = 放大到这一段     单击 = 把视窗移到这里

Cursor
  1 / 2 / 3 / 4  把 cursor 放到鼠标所在的时间点；直接拖动竖线也行
  ⇧ + 单击绘图区   把 cursor 拉到当前视野里（Bring Cursors）
  0 或 K          显示 / 隐藏 cursor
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

    def full_range(self, ch):
        """采集满量程（Clampfit 的 Full Scale）：int16 数据为 ADC 全量程，float 数据为整个文件的 min/max。"""
        g, o = self.gain[ch], self.offset[ch]
        if self.raw.dtype == np.int16:
            a, b = -32768 * g + o, 32767 * g + o
            return float(min(a, b)), float(max(a, b))
        levels = self.pyramid(ch)
        if levels:
            _, mn, mx = levels[-1]
            return float(mn.min()) * g + o, float(mx.max()) * g + o
        s = self.stats(ch, 0, self.npts)
        return (s[1], s[2]) if s else (-1.0, 1.0)

    def ready(self, ch):
        return ch in self._pyr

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
_MAGNIFIER = None


def magnifier_cursor():
    """坐标轴上的放大镜光标（Clampfit 在坐标轴区域也是放大镜）。"""
    global _MAGNIFIER
    if _MAGNIFIER is None:
        pm = QtGui.QPixmap(24, 24)
        pm.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        for color, w in (("white", 4.5), ("black", 2.0)):
            p.setPen(QtGui.QPen(QtGui.QColor(color), w, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawEllipse(QtCore.QRectF(2.5, 2.5, 12, 12))
            p.drawLine(QtCore.QPointF(13, 13), QtCore.QPointF(21, 21))
        p.end()
        _MAGNIFIER = QtGui.QCursor(pm, 8, 8)
    return _MAGNIFIER


class AxisButton(pg.GraphicsObject):
    """坐标轴栏里的小三角按钮（Clampfit 式）：Y 轴 ▲▼ 以中间为准放大 / 缩小，X 轴 ◀▶ 以左端为准。"""

    SIZE = (11, 9)
    POLYS = {"up": [(0, 9), (5.5, 0), (11, 9)], "down": [(0, 0), (5.5, 9), (11, 0)],
             "left": [(9, 0), (0, 5.5), (9, 11)], "right": [(0, 0), (9, 5.5), (0, 11)]}

    def __init__(self, direction, tip, callback, parent):
        super().__init__(parent)
        self._poly = QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in self.POLYS[direction]])
        self._cb = callback
        self._hover = False
        self.setToolTip(tip)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setZValue(10)

    def boundingRect(self):
        return QtCore.QRectF(-2, -2, 15, 15)

    def paint(self, p, *args):
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#2f6fd0" if self._hover else "#8a93a3"))
        p.drawPolygon(self._poly)

    def hoverEvent(self, ev):
        self._hover = not ev.isExit()
        self.update()

    def mouseClickEvent(self, ev):
        if ev.button() == QtCore.Qt.LeftButton:
            ev.accept()
            self._cb()

    def mouseDragEvent(self, ev):
        ev.accept()  # 别让按钮上的拖动变成坐标轴框选


class DragAxis(pg.AxisItem):
    """Clampfit 式坐标轴：鼠标变放大镜，左键沿轴拖出一段 → 该轴缩放到这一段（拖动时图上显示选区带）；
    双击：设置该轴范围；右键：菜单；⇧+拖动：平移；⌥+拖动：橡皮筋拉伸；滚轮：只缩放该轴。"""

    # 由 FileView 注入的回调
    double_clicked = None   # fn(ax, viewbox)
    select_changed = None   # fn(ax, viewbox, lo, hi, finished, valid)
    menu_requested = None   # fn(ax, viewbox, screen_pos)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(magnifier_cursor())
        self._buttons = []

    def add_button(self, direction, tip, callback):
        self._buttons.append(AxisButton(direction, tip, callback, self))
        self._place_buttons()

    def set_buttons_visible(self, on):
        for b in self._buttons:
            b.setVisible(on)

    def resizeEvent(self, ev=None):
        super().resizeEvent(ev)
        self._place_buttons()

    def _place_buttons(self):
        buttons = getattr(self, "_buttons", ())  # 基类构造时就会触发 resizeEvent
        r = self.mapRectFromParent(self.geometry())
        n = len(buttons)
        for i, b in enumerate(buttons):
            if self._ax() == 1:   # Y 轴：坐标轴栏左下角，上下排
                b.setPos(r.left() + 3, r.bottom() - 13 * (n - i) - 1)
            else:                 # X 轴：在坐标轴左端外侧（Y 轴栏下面的角上），左右排
                b.setPos(r.left() - 15 * (n - i) - 4, r.top() + 6)

    def _ax(self):
        return 0 if self.orientation in ("bottom", "top") else 1

    def shape(self):
        # 开了 grid 时 boundingRect 覆盖整个绘图区；鼠标命中只算坐标轴本身，
        # 否则绘图区里的拖动 / 双击都会被坐标轴截走
        path = QtGui.QPainterPath()
        path.addRect(self.mapRectFromParent(self.geometry()))
        return path

    def _in_view(self, vb, scene_pos):
        return vb.sceneBoundingRect().contains(scene_pos)

    def _frac(self, vb, scene_pos):
        r = vb.sceneBoundingRect()
        if self._ax() == 0:
            return (scene_pos.x() - r.left()) / max(r.width(), 1)
        return (r.bottom() - scene_pos.y()) / max(r.height(), 1)

    def mouseDragEvent(self, ev):
        vb = self.linkedView()
        if vb is None or self._in_view(vb, ev.buttonDownScenePos()):
            ev.ignore()
            return
        if ev.button() != QtCore.Qt.LeftButton:
            return super().mouseDragEvent(ev)
        ev.accept()
        ax = self._ax()
        if ev.isStart():
            lo, hi = vb.viewRange()[ax]
            f0 = float(np.clip(self._frac(vb, ev.buttonDownScenePos()), 0, 1))
            mods = ev.modifiers()
            mode = ("pan" if mods & QtCore.Qt.ShiftModifier else
                    "stretch" if mods & QtCore.Qt.AltModifier else "select")
            self._d = dict(mode=mode, lo=lo, hi=hi, f0=f0, v0=lo + f0 * (hi - lo),
                           fa=0.0 if f0 > 0.5 else 1.0, a=lo if f0 > 0.5 else hi)
        d = getattr(self, "_d", None)
        if d is None:
            return
        f = self._frac(vb, ev.scenePos())
        if d["mode"] == "select":
            f = float(np.clip(f, 0, 1))
            v = d["lo"] + f * (d["hi"] - d["lo"])
            p0, p1 = ev.buttonDownScenePos(), ev.scenePos()
            px = abs(p1.x() - p0.x()) if ax == 0 else abs(p1.y() - p0.y())
            if self.select_changed:
                self.select_changed(ax, vb, min(d["v0"], v), max(d["v0"], v), ev.isFinish(), px >= 4)
        else:
            if d["mode"] == "pan":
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
        vb = self.linkedView()
        if vb is None or self._in_view(vb, ev.scenePos()):
            ev.ignore()
            return
        if ev.double() and ev.button() == QtCore.Qt.LeftButton and self.double_clicked:
            ev.accept()
            self.double_clicked(self._ax(), vb)
            return
        if ev.button() == QtCore.Qt.RightButton and self.menu_requested:
            ev.accept()
            self.menu_requested(self._ax(), vb, ev.screenPos().toPoint())
            return
        super().mouseClickEvent(ev)


class DataBox(pg.ViewBox):
    """绘图区：⌘/Ctrl + 拖动 = 区域缩放（Clampfit 的 Zoom Area）；⇧ + 单击 = 把 cursor 拉到视野内；
    右键 = 中文菜单。其他拖动按当前鼠标模式（平移 / 框选）。"""

    shift_clicked = None   # fn()
    menu_requested = None  # fn(viewbox, screen_pos)

    def mouseDragEvent(self, ev, axis=None):
        if ev.isStart():
            self._area = (axis is None and ev.button() == QtCore.Qt.LeftButton and
                          bool(ev.modifiers() & (QtCore.Qt.ControlModifier | QtCore.Qt.MetaModifier)))
        if getattr(self, "_area", False):
            mode = self.state["mouseMode"]
            self.state["mouseMode"] = pg.ViewBox.RectMode
            try:
                super().mouseDragEvent(ev, axis)
            finally:
                self.state["mouseMode"] = mode
            if ev.isFinish():
                self._area = False
            return
        super().mouseDragEvent(ev, axis)

    def showAxRect(self, ax, **kwargs):
        # 框选缩放：严格缩放到框住的范围（pyqtgraph 默认会再留一点边）
        self.setRange(ax.normalized(), padding=0)

    def mouseClickEvent(self, ev):
        if ev.button() == QtCore.Qt.RightButton and self.menu_requested:
            ev.accept()
            self.menu_requested(self, ev.screenPos().toPoint())
            return
        if (ev.button() == QtCore.Qt.LeftButton and ev.modifiers() & QtCore.Qt.ShiftModifier
                and self.shift_clicked):
            ev.accept()
            self.shift_clicked()
            return
        super().mouseClickEvent(ev)


# ============================================================ 缩略图
class OverviewBox(pg.ViewBox):
    """缩略图的 ViewBox：单击 = 把视窗移到这里；拖出一段 = 放大到这一段。
    视窗框（LinearRegionItem）本身的拖动由框自己处理。"""

    def __init__(self, on_click, on_select):
        super().__init__(enableMenu=False)
        self.setMouseEnabled(False, False)
        self._on_click, self._on_select = on_click, on_select

    def mouseClickEvent(self, ev):
        if ev.button() == QtCore.Qt.LeftButton:
            ev.accept()
            self._on_click(self.mapSceneToView(ev.scenePos()).x())
        else:
            ev.ignore()

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() != QtCore.Qt.LeftButton:
            ev.ignore()
            return
        ev.accept()
        a = self.mapSceneToView(ev.buttonDownScenePos()).x()
        b = self.mapSceneToView(ev.scenePos()).x()
        self._on_select(min(a, b), max(a, b), ev.isFinish())

    def wheelEvent(self, ev, axis=None):
        ev.ignore()


class ViewRegion(pg.LinearRegionItem):
    """缩略图上的视窗框：拖框 = 平移；在两边 EDGE_PX 像素内按下 = 拖这一边（缩放）。
    自己判断边缘，不依赖 pyqtgraph 按 hover 选中哪根线，抓边更稳、范围也更宽。"""

    EDGE_PX = 6

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._edge = None
        self.setCursor(QtCore.Qt.OpenHandCursor)
        for ln in self.lines:
            ln.setZValue(1)
            ln.setCursor(QtCore.Qt.SizeHorCursor)

    def mouseDragEvent(self, ev):
        if ev.button() != QtCore.Qt.LeftButton:
            return
        vb = self.getViewBox()
        px = vb.viewPixelSize()[0] if vb is not None else 0.0
        if ev.isStart():
            self._edge = None
            x = ev.buttonDownPos().x()
            lo, hi = self.getRegion()
            d0, d1 = abs(x - lo), abs(x - hi)
            if px > 0 and min(d0, d1) <= self.EDGE_PX * px:
                self._edge = 0 if d0 < d1 else 1
        if self._edge is None:
            return super().mouseDragEvent(ev)
        ev.accept()
        x = ev.pos().x()
        lo, hi = self.getRegion()
        if self._edge == 0:
            lo = min(x, hi - px)
        else:
            hi = max(x, lo + px)
        self.setRegion((lo, hi))
        if ev.isFinish():
            self._edge = None
            self.sigRegionChangeFinished.emit(self)


# ============================================================ 单个文件视图
def view_step(fn):
    """键盘 / 按钮 / 坐标轴框选这类一次性的视图变化：每次单独算一步缩放历史。"""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        if self._action_depth or self._restoring:
            return fn(self, *args, **kwargs)
        before = self._checkpoint()
        self._action_depth += 1
        try:
            return fn(self, *args, **kwargs)
        finally:
            self._action_depth -= 1
            if self._redraw_timer.isActive():  # Y 跟随的适配也算在这一步里
                self._redraw_timer.stop()
                self._redraw_curves()
            self._settle_timer.stop()
            self._stable_view = self._view_tuple()
            if self._stable_view == before and self._hist and self._hist[-1] == before:
                self._hist.pop()
            self._update_hist_actions()
    return wrapper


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
        self.y_follow = st.get("y_follow", False)
        self.show_overview = st.get("show_overview", True)
        self.cursor_pos = dict(st.get("cursor_pos", {}))
        self.mouse_x = None
        self._last_pair = (1, 2)
        self._syncing = False
        self._ov_syncing = False
        self._current_tag = None
        # 缩放历史：一串连续的范围变化（拖动、滚轮）算一步，记录变化之前的视图
        self._hist, self._redo = [], []
        self._stable_view = None
        self._restoring = False
        self._bands = {}  # viewbox -> (plot, x 选区带, y 选区带)
        self._action_depth = 0
        self._settle_timer = QtCore.QTimer(self, singleShot=True, interval=400)
        self._settle_timer.timeout.connect(self._settle_view)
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
            QtCore.QTimer.singleShot(0, self._initial_fit_y)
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
                    y_follow=self.y_follow, show_overview=self.show_overview,
                    x_range=tuple(self.plots[0].vb.viewRange()[0]),
                    y_ranges=[tuple(p.vb.viewRange()[1]) for p in self.plots],
                    splitter=self.plot_split.sizes(), shape=self._shape())

    # ------------------------------------------------------------------ UI
    def _make_plot(self, color=None):
        axes = {"left": DragAxis("left"), "bottom": DragAxis("bottom")}
        for a in axes.values():
            a.double_clicked = self._axis_range_dialog
            a.select_changed = self._axis_select
            a.menu_requested = self._axis_menu
            a.enableAutoSIPrefix(False)
        vb = DataBox()
        vb.shift_clicked = self.bring_cursors
        vb.menu_requested = self._data_menu
        w = pg.PlotWidget(viewBox=vb, axisItems=axes)
        w.setBackground("w")
        p = w.getPlotItem()
        p.showGrid(x=True, y=True, alpha=0.15)
        p.hideButtons()
        p.vb.disableAutoRange()
        p.vb.setMouseMode(pg.ViewBox.RectMode if self.rect_mode else pg.ViewBox.PanMode)
        p.getAxis("left").setWidth(AXIS_WIDTH)
        p.getAxis("left").add_button("up", "Y 放大 ×2（以中间为准）", lambda: self.zoom_y(0.5, vb))
        p.getAxis("left").add_button("down", "Y 缩小 ×2（以中间为准）", lambda: self.zoom_y(2.0, vb))
        p.getAxis("bottom").add_button("left", "X 缩小 ×2（左端不动）", lambda: self.zoom_x(2.0))
        p.getAxis("bottom").add_button("right", "X 放大 ×2（左端不动）", lambda: self.zoom_x(0.5))
        w.setFocusPolicy(QtCore.Qt.NoFocus)
        w.scene().sigMouseMoved.connect(lambda pos, p=p: self._on_mouse(p, pos))
        # 坐标轴框选时显示的半透明选区带
        bands = []
        for orient in ("vertical", "horizontal"):
            b = pg.LinearRegionItem(orientation=orient, movable=False, brush=pg.mkBrush(52, 120, 220, 45),
                                    pen=pg.mkPen(52, 120, 220, 160))
            b.setZValue(25)
            b.setVisible(False)
            p.addItem(b, ignoreBounds=True)
            bands.append(b)
        self._bands[p.vb] = (p, bands[0], bands[1])
        p.vb.sigRangeChanged.connect(lambda *_: self._view_changed())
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

        left = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(2)
        ll.addWidget(self._build_toolbar())
        ll.addWidget(self.plot_split, 1)
        ll.addWidget(self._build_overview())
        hsplit.addWidget(left)

        self.plots[0].vb.sigXRangeChanged.connect(lambda *_: (self._schedule(), self._sync_overview_region()))
        self.plots[0].vb.sigResized.connect(lambda *_: self._schedule())
        self.plots[0].vb.sigRangeChanged.connect(lambda *_: (self._update_delta_labels(), self._sync_range_fields()))
        for p in self.plots[1:]:
            p.vb.sigRangeChanged.connect(lambda *_: self._sync_range_fields())

        hsplit.addWidget(self._build_panel())
        hsplit.setStretchFactor(0, 1)
        hsplit.setStretchFactor(1, 0)
        hsplit.setSizes([1000, 370])
        self._update_x_axes()

    def _build_toolbar(self):
        tb = QtWidgets.QToolBar()
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        tb.setFocusPolicy(QtCore.Qt.NoFocus)
        tb.setStyleSheet("QToolBar { border: none; spacing: 1px; padding: 1px 4px; }"
                         "QToolButton { padding: 2px 7px; }")

        def act(text, tip, fn, checked=None):
            a = QtGui.QAction(text, self)
            a.setToolTip(tip)
            if checked is None:
                a.triggered.connect(lambda *_: fn())
            else:
                a.setCheckable(True)
                a.setChecked(checked)
                a.toggled.connect(fn)
            tb.addAction(a)
            return a

        self.act_undo = act("↶ 上一视图", "撤销缩放 / 平移，回到上一个视图（⌘Z 或 ⌫）", self.undo_view)
        self.act_redo = act("↷", "重做（⇧⌘Z）", self.redo_view)
        tb.addSeparator()
        act("满量程", "Full Scale All Axes：X 全程 + Y 采集满量程（⇧A）", self.full_scale_all)
        act("X 全程", "Full Scale X Axis：X 轴显示整个 sweep / 整个文件（X）", self.fit_x)
        act("Y 自动", "Auto Scale All Y Axes：可见数据占满 Y 轴的 90%（Y）", self.fit_y)
        act("全局适配", "X 全程 + 全部 Y 自动（A）", self.auto_all)
        tb.addSeparator()
        act("X ＋", "X 放大 ×2（↑）", lambda: self.zoom_x(0.5))
        act("X －", "X 缩小 ×2（↓）", lambda: self.zoom_x(2.0))
        act("Y ＋", "Y 放大 ×2（⇧↑）", lambda: self.zoom_y(0.5))
        act("Y －", "Y 缩小 ×2（⇧↓）", lambda: self.zoom_y(2.0))
        act("Cursor 之间", "Zoom Between Cursors：X 缩放到最近用过的一对 cursor 之间（B）", self.zoom_between_cursors)
        tb.addSeparator()
        self.act_follow = act("Y 跟随", "翻 sweep / 平移 / 缩放 X 时自动适配 Y（F）", self._set_y_follow, self.y_follow)
        self.act_rect = act("框选缩放", "绘图区里左键拖动：框选缩放 ↔ 平移（Z）", self._set_rect, self.rect_mode)
        self.act_overview = act("缩略图", "显示 / 隐藏底部缩略图（V）", self._set_overview, self.show_overview)
        self._update_hist_actions()
        return tb

    def _build_overview(self):
        self.ov_box = OverviewBox(self._overview_click, self._overview_select)
        w = pg.PlotWidget(viewBox=self.ov_box)
        w.setBackground("#f3f5f8")
        w.setFixedHeight(66)
        w.setFocusPolicy(QtCore.Qt.NoFocus)
        w.setToolTip("缩略图：拖动蓝框 = 平移，拖动蓝框两边 = 缩放，\n"
                     "在框外拖出一段 = 放大到这段，单击 = 把视窗移到这里")
        p = self.ov_plot = w.getPlotItem()
        p.hideButtons()
        p.setMenuEnabled(False)
        p.hideAxis("bottom")
        ax = p.getAxis("left")
        ax.setWidth(AXIS_WIDTH)
        ax.setStyle(showValues=False, tickLength=0)
        ax.setPen(pg.mkPen("#c8ccd2"))
        ax.setLabel("缩略图")
        self.ov_curve = pg.PlotCurveItem(pen=pg.mkPen("#6b7a90", width=1))
        self.ov_curve.setZValue(-1)
        p.addItem(self.ov_curve)
        self.ov_region = ViewRegion(
            brush=pg.mkBrush(31, 78, 156, 45), hoverBrush=pg.mkBrush(31, 78, 156, 75),
            pen=pg.mkPen("#1f4e9c", width=2), hoverPen=pg.mkPen("#e67e22", width=3), swapMode="block")
        self.ov_region.sigRegionChanged.connect(self._overview_region_changed)
        # 松开鼠标时 pyqtgraph 最后挪一次框却只发 Finished 信号，不接的话主视图会差一截
        self.ov_region.sigRegionChangeFinished.connect(self._overview_region_changed)
        p.addItem(self.ov_region, ignoreBounds=True)
        self._ov_timer = QtCore.QTimer(self, singleShot=True, interval=50)
        self._ov_timer.timeout.connect(self._refresh_overview)
        self.ov_box.sigResized.connect(lambda *_: self._ov_timer.start())
        self.ov_widget = w
        w.setVisible(self.show_overview)
        return w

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
            ax.set_buttons_visible(p is last)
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
        self._redraw_curves()
        self._refresh_overview()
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
        self._refresh_overview()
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

        if self.y_follow:
            for ch in range(d.nch):
                if self.ch_checks[ch].isChecked():
                    self._fit_plot_y(ch)
            if self.show_cmd:
                self._fit_cmd_y()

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
            ln = pg.InfiniteLine(pos=x, angle=90, movable=False, pen=pg.mkPen("#8e44ad", width=1))
            self.ov_plot.addItem(ln, ignoreBounds=True)
            self.tag_items.append((self.ov_plot, ln))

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
        self._last_pair = (1, 2) if k <= 2 else (3, 4)
        for ln in self.cursor_lines[k]:
            if ln is not line:
                ln.setValue(x)
        self._syncing = False
        self._update_delta_labels()
        self._schedule_readout()

    def _set_cursor(self, k, x):
        self.cursor_pos[k] = x
        self._last_pair = (1, 2) if k <= 2 else (3, 4)
        self._syncing = True
        for ln in self.cursor_lines[k]:
            ln.setValue(x)
        self._syncing = False

    def place_cursor(self, k):
        x = self.mouse_x
        if x is None:
            x0, x1 = self.plots[0].vb.viewRange()[0]
            x = (x0 + x1) / 2
        self._set_cursor(k, x)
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
    @view_step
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

    @view_step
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

    @view_step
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
        self.act_rect.toggle()

    def _set_rect(self, on):
        self.rect_mode = on
        for p in self.plots + [self.cmd_plot]:
            p.vb.setMouseMode(pg.ViewBox.RectMode if on else pg.ViewBox.PanMode)
        self.status.emit("绘图区拖动 = 框选缩放" if on else "绘图区拖动 = 平移", 2000)

    def toggle_follow(self):
        self.act_follow.toggle()

    def _set_y_follow(self, on):
        self.y_follow = on
        if on:
            self.fit_y()
        self.status.emit("Y 跟随：开（翻 sweep / 平移时自动适配 Y）" if on else "Y 跟随：关", 2000)

    def toggle_overview(self):
        self.act_overview.toggle()

    def _set_overview(self, on):
        self.show_overview = on
        self.ov_widget.setVisible(on)
        if on:
            self._refresh_overview()

    # ------------------------------------------------------------ 缩略图
    def _overview_channel(self):
        for ch, cb in enumerate(self.ch_checks):
            if cb.isChecked():
                return ch
        return 0

    def _refresh_overview(self):
        if not self.show_overview:
            return
        d = self.data
        ch = self._overview_channel()
        lo, hi = (float(v) for v in self._x_extent())
        s0, n, xoff = self._segments()[0]
        width = max(int(self.ov_box.width()), 200)
        if n > 3_000_000 and not d.ready(ch):
            # 金字塔还没建好：先用抽样凑一个大概的样子，过一会儿再刷新
            step = max(1, n // (2 * width))
            idx = np.arange(s0, s0 + n, step)
            r = (idx - s0) / d.fs + xoff, d.scale(ch, d.raw[idx, ch])
            self._ov_timer.start(300)
        else:
            r = d.envelope(ch, s0, n, xoff, lo, hi, width)
        if r is None or not len(r[1]):
            self.ov_curve.setData([], [])
        else:
            self.ov_curve.setData(r[0], r[1], skipFiniteCheck=True)
            y = np.asarray(r[1])
            if np.isfinite(y).any():
                y0, y1 = float(np.nanmin(y)), float(np.nanmax(y))
                pad = (y1 - y0) * 0.08 or 1.0
                self.ov_box.setYRange(y0 - pad, y1 + pad, padding=0)
        self.ov_box.setXRange(lo, hi, padding=0.005)
        self._sync_overview_region()

    def _sync_overview_region(self):
        if not hasattr(self, "ov_region") or self._ov_syncing:
            return
        x0, x1 = self.plots[0].vb.viewRange()[0]
        self._ov_syncing = True
        self.ov_region.setRegion((x0, x1))
        self._ov_syncing = False

    def _overview_region_changed(self):
        if self._ov_syncing:
            return
        a, b = self.ov_region.getRegion()
        if b > a:
            self._ov_syncing = True
            self.plots[0].setXRange(float(a), float(b), padding=0)
            self._ov_syncing = False

    @view_step
    def _overview_click(self, x):
        x0, x1 = self.plots[0].vb.viewRange()[0]
        if x0 <= x <= x1:
            return
        w = x1 - x0
        self.plots[0].setXRange(x - w / 2, x + w / 2, padding=0)

    def _overview_select(self, a, b, finished):
        lo, hi = self.ov_box.viewRange()[0]
        enough = (b - a) / max(hi - lo, 1e-12) * self.ov_box.width() >= 3
        if not finished:
            if enough:
                self._ov_syncing = True
                self.ov_region.setRegion((a, b))
                self._ov_syncing = False
            return
        if enough:
            self.set_axis_range(0, self.plots[0].vb, a, b)
        self._sync_overview_region()

    # ------------------------------------------------------------ 坐标轴框选 / 菜单
    def _axis_select(self, ax, vb, lo, hi, finished, valid):
        if ax == 0:
            bands = [self._bands[p.vb][1] for p in self._visible_plot_items()]
        else:
            bands = [self._bands[vb][2]]
        for b in bands:
            b.setRegion((lo, hi))
            b.setVisible(valid and not finished)
        if finished and valid and hi > lo:
            self.set_axis_range(ax, vb, lo, hi)

    def _axis_menu(self, ax, vb, pos):
        m = QtWidgets.QMenu(self)
        if ax == 0:
            m.addAction("X 全程 (Full Scale)", self.fit_x)
            m.addAction("放大 ×2", lambda: self.zoom_x(0.5))
            m.addAction("缩小 ×2", lambda: self.zoom_x(2.0))
            m.addAction("缩放到 cursor 之间", self.zoom_between_cursors)
            m.addSeparator()
            m.addAction("设置 X 轴范围…（双击坐标轴）", lambda: self._axis_range_dialog(ax, vb))
            if self.data.sweep_count > 1:
                m.addSeparator()
                a = m.addAction("连续显示 (Continuous)", lambda: self.toggle("cont"))
                a.setCheckable(True)
                a.setChecked(self.continuous)
        else:
            m.addAction("自动缩放 (Auto Scale)", lambda: self._axis_autoscale(ax, vb))
            m.addAction("满量程 (Full Scale)", lambda: self.full_scale_y(vb))
            m.addAction("放大 ×2", lambda: self.zoom_y(0.5, vb))
            m.addAction("缩小 ×2", lambda: self.zoom_y(2.0, vb))
            m.addSeparator()
            m.addAction("设置 Y 轴范围…（双击坐标轴）", lambda: self._axis_range_dialog(ax, vb))
        m.addSeparator()
        a = m.addAction("上一视图（⌘Z）", self.undo_view)
        a.setEnabled(bool(self._hist))
        m.exec(pos)

    def _data_menu(self, vb, pos):
        """绘图区右键菜单（对应 Clampfit 的 Data Area Popup Menu）。"""
        m = QtWidgets.QMenu(self)
        m.addAction("全部 Y 自动 (Auto Scale All Y Axes)", self.fit_y)
        m.addAction("全部满量程 (Full Scale All Axes)", self.full_scale_all)
        m.addAction("X 全程 (Full Scale X Axis)", self.fit_x)
        m.addAction("全局适配（A）", self.auto_all)
        m.addAction("缩放到 cursor 之间", self.zoom_between_cursors)
        a = m.addAction("区域缩放：⌘ + 拖动")
        a.setEnabled(False)
        m.addSeparator()
        if self.data.sweep_count > 1:
            m.addAction("上一个 sweep（,）", lambda: self.step(-1))
            m.addAction("下一个 sweep（.）", lambda: self.step(+1))
        m.addAction("把 cursor 拉到视野内（⇧ + 单击）", self.bring_cursors)
        m.addSeparator()
        a = m.addAction("上一视图（⌘Z）", self.undo_view)
        a.setEnabled(bool(self._hist))
        m.addAction("导出图片…", lambda: self._export(vb))
        m.exec(pos)

    def _export(self, vb):
        scene = vb.scene()
        if scene is not None:
            scene.contextMenuItem = vb
            scene.showExportDialog()

    def _axis_range_dialog(self, ax, vb):
        if ax == 0:
            unit = "s"
        elif vb is self.cmd_plot.vb:
            unit = self.abf.dacUnits[0] if self.abf.dacUnits else ""
        else:
            unit = next(self.abf.adcUnits[ch] for ch, p in enumerate(self.plots) if p.vb is vb)
        lo, hi = vb.viewRange()[ax]
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"{'X' if ax == 0 else 'Y'} 轴范围")
        form = QtWidgets.QFormLayout(dlg)
        e_lo, e_hi = QtWidgets.QLineEdit(f"{lo:.6g}"), QtWidgets.QLineEdit(f"{hi:.6g}")
        for e in (e_lo, e_hi):
            e.setValidator(QtGui.QDoubleValidator())
        form.addRow(f"最小 ({unit})", e_lo)
        form.addRow(f"最大 ({unit})", e_hi)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        try:
            a, b = float(e_lo.text()), float(e_hi.text())
        except ValueError:
            return
        if b > a:
            self.set_axis_range(ax, vb, a, b)

    @view_step
    def set_axis_range(self, ax, vb, lo, hi):
        if ax == 0:
            self.plots[0].setXRange(float(lo), float(hi), padding=0)
        else:
            vb.setYRange(float(lo), float(hi), padding=0)

    # ------------------------------------------------------------ 缩放历史
    def _view_tuple(self):
        return (tuple(self.plots[0].vb.viewRange()[0]),
                tuple(tuple(p.vb.viewRange()[1]) for p in self.plots + [self.cmd_plot]))

    def _view_changed(self):
        if self._restoring:
            return
        if not self._settle_timer.isActive() and self._stable_view is not None:
            if not self._hist or self._hist[-1] != self._stable_view:
                self._hist.append(self._stable_view)
                del self._hist[:-200]
            self._redo.clear()
            self._update_hist_actions()
        self._settle_timer.start()

    def _settle_view(self):
        self._stable_view = self._view_tuple()

    def _checkpoint(self):
        """一次性操作之前：把当前视图记进历史，返回它。"""
        self._settle_timer.stop()
        cur = self._view_tuple()
        if not self._hist or self._hist[-1] != cur:
            self._hist.append(cur)
            del self._hist[:-200]
        self._stable_view = cur
        return cur

    def _initial_fit_y(self):
        self.fit_y()
        self._hist.clear()
        self._update_hist_actions()

    def _apply_view(self, v):
        self._settle_timer.stop()
        self._restoring = True
        try:
            (x0, x1), ys = v
            self.plots[0].setXRange(x0, x1, padding=0)
            for p, (y0, y1) in zip(self.plots + [self.cmd_plot], ys):
                p.setYRange(y0, y1, padding=0)
            self._redraw_timer.stop()
            self._redraw_curves()  # Y 跟随在这里适配，算同一步
        finally:
            self._restoring = False
        self._stable_view = self._view_tuple()
        self._update_hist_actions()

    def _update_hist_actions(self):
        if hasattr(self, "act_undo"):
            self.act_undo.setEnabled(bool(self._hist))
            self.act_redo.setEnabled(bool(self._redo))

    def undo_view(self):
        cur = self._view_tuple()
        while self._hist and self._hist[-1] == cur:
            self._hist.pop()
        if not self._hist:
            self.status.emit("已经是最早的视图", 2000)
            self._update_hist_actions()
            return
        self._redo.append(cur)
        self._apply_view(self._hist.pop())

    def redo_view(self):
        cur = self._view_tuple()
        while self._redo and self._redo[-1] == cur:
            self._redo.pop()
        if not self._redo:
            self._update_hist_actions()
            return
        self._hist.append(cur)
        self._apply_view(self._redo.pop())

    @view_step
    def zoom_x(self, f):
        # 和 Clampfit 默认一样：左端不动
        x0, x1 = self.plots[0].vb.viewRange()[0]
        self.plots[0].setXRange(x0, x0 + (x1 - x0) * f, padding=0)

    @view_step
    def zoom_y(self, f, vb=None):
        for v in ([vb] if vb is not None else [p.vb for p in self.plots]):
            y0, y1 = v.viewRange()[1]
            c, h = (y0 + y1) / 2, (y1 - y0) / 2 * f
            v.setYRange(c - h, c + h, padding=0)

    @view_step
    def pan_y(self, k):
        for p in self._visible_plot_items():
            y0, y1 = p.vb.viewRange()[1]
            d = (y1 - y0) * 0.25 * k
            p.vb.setYRange(y0 + d, y1 + d, padding=0)

    @view_step
    def full_scale_y(self, vb):
        if vb is self.cmd_plot.vb:
            self._fit_cmd_y()
            return
        ch = next(ch for ch, p in enumerate(self.plots) if p.vb is vb)
        vb.setYRange(*self.data.full_range(ch), padding=0)

    @view_step
    def full_scale_all(self):
        self.fit_x()
        for p in self.plots:
            self.full_scale_y(p.vb)
        if self.show_cmd:
            self._fit_cmd_y()

    @view_step
    def zoom_between_cursors(self):
        pairs = [self._last_pair] + [q for q in ((1, 2), (3, 4)) if q != self._last_pair]
        for a, b in pairs:
            pa, pb = self.cursor_pos.get(a), self.cursor_pos.get(b)
            if pa is not None and pb is not None and pa != pb:
                self.plots[0].setXRange(min(pa, pb), max(pa, pb), padding=0)
                return
        self.status.emit("需要先放好一对 cursor（1–2 或 3–4）", 2000)

    def bring_cursors(self):
        """Clampfit 的 Bring Cursors（⇧+单击绘图区）：把已放置的 cursor 均匀摆到当前视野里。"""
        keys = [k for k in sorted(self.cursor_pos) if self.cursor_pos.get(k) is not None] or [1, 2]
        x0, x1 = self.plots[0].vb.viewRange()[0]
        for i, k in enumerate(keys):
            self._set_cursor(k, x0 + (x1 - x0) * (i + 1) / (len(keys) + 1))
        self.cursors_on = True
        self._refresh_cursor_visibility()

    @view_step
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
        pad = (hi - lo) / 0.9 * 0.05 or 1.0  # 和 Clampfit 的 Auto Scale 一样：数据占 Y 轴 90%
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

    @view_step
    def fit_y(self):
        self._redraw_curves()
        for ch in range(self.data.nch):
            self._fit_plot_y(ch)
        if self.show_cmd:
            self._fit_cmd_y()

    @view_step
    def auto_all(self):
        self.fit_x()
        self.fit_y()

    @view_step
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

    @view_step
    def apply_x_range(self):
        try:
            lo, hi = float(self.x_min.text()), float(self.x_max.text())
        except ValueError:
            return
        if hi > lo:
            self.plots[0].setXRange(lo, hi, padding=0)
        self.window().setFocus()

    @view_step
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

    @view_step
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
        for t in (self._redraw_timer, self._readout_timer, self._settle_timer, self._ov_timer):
            t.stop()
        self.data.close()


# ================================================================ 主窗口
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.settings = QtCore.QSettings("jonway", "abfview")
        self.quiet_errors = False  # --selftest：出错打印到终端，不弹模态框卡住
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
        hint = QtWidgets.QLabel("坐标轴上拖出一段 = 放大 · ⌘+拖动 = 区域缩放 · 右键 = 菜单 · ⌘Z 上一视图 · H 帮助")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        self.statusBar().addPermanentWidget(hint)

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
        sc("Shift+A", v("full_scale_all"))
        sc("B", v("zoom_between_cursors"))
        sc("PgUp", v("pan_y", +1))
        sc("PgDown", v("pan_y", -1))
        sc("F5", v("_redraw_curves"))
        # Clampfit 习惯：, / . 上一个 / 下一个 sweep（按不按 Shift 都行），F8 / ⇧F8 换文件，0 显隐 cursor
        for key, k in ((",", -1), (".", +1), ("<", -1), (">", +1)):
            sc(key, v("step", k))
        sc("F8", lambda: self.step_file(+1))
        sc("Shift+F8", lambda: self.step_file(-1))
        sc("0", v("toggle_cursors"))
        sc("Z", v("toggle_rect"))
        sc("F", v("toggle_follow"))
        sc("V", v("toggle_overview"))
        sc(QtGui.QKeySequence.Undo, v("undo_view"))
        sc("Backspace", v("undo_view"))
        sc(QtGui.QKeySequence.Redo, v("redo_view"))
        sc("K", v("toggle_cursors"))
        for k in CURSOR_STYLE:
            sc(str(k), v("place_cursor", k))
        sc("G", v("next_tag", +1))
        sc("Shift+G", v("next_tag", -1))
        sc("Ctrl+Shift+C", v("copy_readout"))

    def keyPressEvent(self, e):
        # Enter 切换只看当前 sweep ↔ 叠加全部（Clampfit 的 Toggle Sweep List）。
        # 不做成 QShortcut，免得抢走范围输入框里的回车
        w = self.view()
        if e.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and w is not None:
            w.toggle("overlay")
            return
        super().keyPressEvent(e)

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
            if self.quiet_errors:
                import traceback
                traceback.print_exc()
            else:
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
    w.quiet_errors = selftest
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
                x_full = tuple(v.plots[0].vb.viewRange()[0])
                v.zoom_x(0.5)
                v.set_axis_range(1, v.plots[0].vb, -1.0, 1.0)
                v.undo_view()
                v.undo_view()
                ok = ok and np.allclose(v.plots[0].vb.viewRange()[0], x_full)
                for which in ("toggle_follow", "toggle_overview"):
                    getattr(v, which)()
                    getattr(v, which)()
                v.place_cursor(3)
                ok = ok and bool(v.readout_text())
            print("SELFTEST OK" if ok else "SELFTEST FAILED", flush=True)
            app.exit(0 if ok else 1)
        QtCore.QTimer.singleShot(500, run)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
