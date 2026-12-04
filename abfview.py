#!/usr/bin/env python3
"""
Gigaseal —— Mac 上快速查看 ABF（膜片钳 / 电生理）数据，操作习惯照着 Clampfit 做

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
import re
import sys
import threading
import types

import numpy as np
import pyabf
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtPrintSupport, QtWidgets

__version__ = "0.4.5"
APP_NAME = "Gigaseal"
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
AXIS_WIDTH = 104  # 信号栏 + ▲▼ 按钮（22 px）+ 7 个字符的刻度数字
SEL_COLOR = "#e00000"               # Clampfit：选中（当前）的 sweep 是红的
OTHER_PEN = (0, 0, 0)               # 其余 sweep 黑色（不透明：半透明折线在线段重叠处会变成虚线状）
BAR_COLORS = ("#e2e2e2", "#6d7889")  # 信号栏：普通 / 当前通道（Clampfit 里当前信号的栏是深灰）
CURSOR_BAR_BG = "#d6d6d6"
TAG_TYPES = {0: "Time", 1: "Comment", 2: "External", 3: "Voice", 4: "New file", 5: "Annotation"}
pg.setConfigOptions(antialias=False, background="w", foreground="k")

HELP_TEXT = """\
菜单栏和 Clampfit 一样：文件 / 编辑 / 视图 / 分析 / 工具 / 窗口 / 帮助，所有命令和快捷键都在里面。

文件 / 窗口
  ⌘O            打开（可多选，每个文件一个标签页；也可拖入窗口）
  ⌘W            关闭当前文件
  F8 / ⇧F8      换成同文件夹的下一个 / 上一个 ABF（也可 ] / [）
  ⌘⇧] / ⌘⇧[     下一个 / 上一个窗口（也可 ⌃Tab、⌘F6 / ⇧⌘F6）  ⌘1…⌘9  第 n 个窗口
  I 或 ⌥↩       文件头信息      ⌘E  导出图片      ⌘C  复制图像（贴进 PPT / Word）
  P             显示 / 隐藏右侧信息面板
  窗口菜单        标签页 / 层叠 / 平铺 / 上下排列 / 左右排列（几个文件并排对比）

Sweep（照 Clampfit）
  . / ,         下一个 / 上一个 sweep（按不按 ⇧ 都行）；连续 / 拼接显示时左右平移半屏
  ← / →         同上（没有选中 cursor 的时候）
  Home / End    第一个 / 最后一个 sweep
  Enter         切换 sweep 列表：只看当前 → 选中的 → 全部
  O             叠加多条 sweep 开 / 关
  单击曲线       选中那条 sweep（变红，其余黑色）
  ⌫ / Del       隐藏当前 sweep          ⌘⇧S  选择 sweep（3,10..13,15 这种写法）
  T             sweep 显示 ↔ 连续显示（视图 ▸ 数据显示里选“连续”或“拼接”）
                连续 (Continuous)：按真实时间排，sweep 之间留空；拼接 (Concatenated)：首尾相接
  视图 ▸ 错开排列   叠加的 sweep 上下错开（Distribute Traces）
  C             刺激命令波形

通道
  ⇧PgUp / ⇧PgDn  上一个 / 下一个通道（当前通道的信号栏是深灰色）；单击某个通道也会选中它
  键盘的 Y 缩放 / 平移都只作用于当前通道

缩放（绘图区上方工具栏有对应按钮）
  在坐标轴上拖出一段     该轴放大到这一段（鼠标是放大镜）
  ⌘ + 拖动绘图区       区域缩放（Zoom Area）
  Y 轴栏正中 ▲ ▼        该通道 Y 放大 / 缩小 ×2（以中间为准）
  X 轴左端 ◀ ▶         X 缩小 / 放大 ×2（左端不动）
  双击坐标轴           设置该轴范围；双击绘图区 = 窗口属性
  右键坐标轴 / 绘图区    菜单
  ⇧ + 拖动坐标轴       平移该轴      ⌥ + 拖动坐标轴  拉伸 / 压缩
  滚轮 / 触控板        平移：上下滚 = Y（鼠标所在的通道），左右滚或 ⇧+滚轮 = X；在坐标轴上滚动只平移该轴
  ⌘ + 滚轮            缩放（在坐标轴上只缩放该轴）
  按住空格 + 拖动      平移（手形光标；框选模式下也是平移）；不按空格直接拖动绘图区也是平移
  ⌘Z  上一视图    ⇧⌘Z  重做
  Y  全部 Y 自动（数据占 90%）   X  X 全程   ⇧A  满量程   A  全局适配   B  缩放到 cursor 之间
  ↑ / ↓  X 放大 / 缩小    ⇧↑ / ⇧↓  当前通道 Y 放大 / 缩小
  ⌥↑ / ⌥↓ 或 PgUp / PgDn  当前通道 Y 上下平移    ⌥← / ⌥→  X 左右平移（每次 1/4 屏）
  F  Y 跟随     Z  绘图区拖动 = 框选缩放     V  缩略图

缩略图（底部）
  拖动蓝框 = 平移     拖动蓝框两边 = 缩放     框外拖出一段 = 放大到这段     单击 = 移过去

Cursor（顶部灰条里是 cursor 的三角手柄和编号）
  1 / 2 / 3 / 4  选中 cursor（编号变红）；还没放或不在视野里就放到鼠标处
  ⌥1…⌥4         把 cursor 放到鼠标处
  ← / →          选中的 cursor 移 1 像素   ⇧← / ⇧→  移 20 像素   ⌘← / ⌘→  移 1 个样点
  Esc            取消选中（← → 恢复翻 sweep）
  拖竖线 / 拖手柄    移动 cursor      双击 cursor = Cursor 属性（按时间 / 样点 / tag 移动）
  F4 / ⇧F4       重复 / 反向重复上一次相对移动
  ⇧ + 单击绘图区   把 cursor 拉到视野里（Bring Cursors）
  0 或 K          显示 / 隐藏 cursor 竖线     右键 cursor = cursor 菜单（数值框、转到 cursor…）
  F9 / ⇧F9       cursor 读数追加 / 覆盖到结果窗口（Append / Write Cursors）   ⇧⌘C  复制读数

分析
  ⌘⇧T            统计（cursor 之间的峰值、面积、上升时间、半高宽、斜率…），结果进结果窗口
  ⌘⇧F            拟合（单指数 / 双指数 / 直线，蓝色曲线），⌘⇧I  Quick I-V
  ⌘⇧E            阈值检测（事件 / 动作电位计数，蓝色三角标峰），分析 ▸ 全点直方图、功率谱
  分析 ▸ …→ 新窗口   平均、基线校正、滤波、减对照、通道 / 文件运算 A − B（原文件不动）
  文件 ▸ 导出 ATF / 存成 ABF（⌘S）
  分析 ▸ 平均      叠加显示的 sweep 的平均（绿色），文件 ▸ 存平均为 CSV

Tag
  G / ⇧G         下一个 / 上一个 tag（居中）     ⌘⇧G  转到 tag…（列表）
  N / ⇧N         下一个 / 上一个 tag，停在当前 tag 的屏幕位置（缩放不变，视野里的 cursor 跟着移），逐个比较刺激后的波形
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


def parse_sweep_list(text, n):
    """Clampfit 的 sweep 列表写法：3,10..13,15（也接受 10-13）。返回从 0 开始的 sweep 序号。"""
    out = set()
    for part in text.replace(" ", "").replace("，", ",").split(","):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:(?:\.\.|-|–)(\d+))?", part)
        if not m:
            raise ValueError(part)
        a, b = sorted((int(m[1]), int(m[2] or m[1])))
        out.update(range(max(a, 1), min(b, n) + 1))
    return sorted(i - 1 for i in out)


def format_sweep_list(idx):
    """parse_sweep_list 的反过来：[0,1,2,4] -> "1..3,5"。"""
    parts, idx = [], sorted(int(i) + 1 for i in idx)
    i = 0
    while i < len(idx):
        j = i
        while j + 1 < len(idx) and idx[j + 1] == idx[j] + 1:
            j += 1
        parts.append(str(idx[i]) if i == j else f"{idx[i]}..{idx[j]}")
        i = j + 1
    return ",".join(parts)


def env_from_array(y, x0, fs, xa, xb, width):
    """内存数组（如命令波形、平均）的可见区间 min/max 降采样（每像素一个 bin，同 AbfData.envelope）。"""
    n = len(y)
    ia = max(0, int((xa - x0) * fs) - 1)
    ib = min(n, int(np.ceil((xb - x0) * fs)) + 2)
    if ib <= ia:
        return None
    seg = y[ia:ib]
    spp = (ib - ia) / max(width, 1)
    if spp <= 1.5:
        return np.arange(ia, ib) / fs + x0, seg
    b = int(np.ceil(spp))
    m = -(-len(seg) // b)
    pad = m * b - len(seg)
    if pad:
        seg = np.concatenate([seg, np.repeat(seg[-1:], pad)])
    v = seg.reshape(m, b)
    x = np.repeat((ia + np.arange(m) * b) / fs + x0, 2)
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
        self._init_timing(self._acq_starts())

        self._pyr = {}
        self._pyr_lock = threading.Lock()
        self._cmd = {}
        self._closed = False
        self._thread = None
        if total > 200_000:
            self._thread = threading.Thread(target=self._build_all, daemon=True)
            self._thread.start()

    # ------------------------------------------------------------------
    def _acq_starts(self):
        """各 sweep 在采集时钟上的开始时间（s），来自 synch array；读不到返回 None。"""
        a = self.abf
        if self.sweep_count <= 1:
            return None
        try:
            if a.abfVersion["major"] == 1:
                h = a._headerV1
                if not h.lSynchArrayPtr or h.lSynchArraySize < self.sweep_count:
                    return None
                arr = np.fromfile(self.path, dtype="<i4", count=2 * h.lSynchArraySize, offset=h.lSynchArrayPtr * 512)
                st, unit = arr[0::2].astype(np.float64), h.fSynchTimeUnit
            else:
                st, unit = np.asarray(a._synchArraySection.lStart, dtype=np.float64), a._protocolSection.fSynchTimeUnit
        except Exception:
            return None
        if len(st) < self.sweep_count:
            return None
        return st[:self.sweep_count] * (unit * 1e-6 if unit else 1.0 / (self.fs * self.nch))

    def _init_timing(self, acq):
        """连续显示（Clampfit 的 Continuous）用：sweep_times = 各 sweep 的真实开始时间（第一条为 0），
        tag_pos = 每个 tag 落在哪条 sweep、离 sweep 开头多少秒。
        pyabf 的 tagSweeps 是 tag 时间 ÷ sweep 长度，sweep 之间有空档时会算错 sweep，这里按 synch 的开始时间找。
        开始时间缺失或不合理（倒退、和前一条重叠）就当作首尾相接。"""
        lens = self.sweep_lens / self.fs
        cum = np.concatenate([[0.0], np.cumsum(lens)[:-1]])
        if acq is not None and (len(acq) != self.sweep_count or not np.all(np.isfinite(acq))
                                or np.any(np.diff(acq) < lens[:-1] - 2 / self.fs)):
            acq = None
        self.acq0 = float(acq[0]) if acq is not None else 0.0
        self.sweep_times = cum if acq is None else acq - acq[0]
        self.has_gaps = bool(np.any(self.sweep_times - cum > 2 / self.fs))
        base = cum if acq is None else acq  # tag 时间和 synch 是同一个时钟
        self.tag_pos = []
        for T in getattr(self.abf, "tagTimesSec", None) or []:
            if self.sweep_count <= 1:
                self.tag_pos.append((0, float(T)))
                continue
            k = int(np.clip(np.searchsorted(base, T, "right") - 1, 0, self.sweep_count - 1))
            # 落在空档里：归到离得近的那条（前一条的末尾或后一条的开头）
            if k + 1 < self.sweep_count and T - base[k] > lens[k] and base[k + 1] - T < T - base[k] - lens[k]:
                k += 1
            self.tag_pos.append((k, float(T - base[k])))

    def close(self):
        # 后台线程还在读 memmap 的时候不能关，否则线程里直接段错误（关标签页 / F8 连按时会碰到）；
        # 交给线程读完当前通道后自己关
        self._closed = True
        t = getattr(self, "_thread", None)
        if t is not None and t.is_alive():
            return
        self._close_mmap()

    def _close_mmap(self):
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

    QUICK_STATS = 4_000_000

    def quick_stats(self, ch, i0, i1):
        """读数用的区间统计：区间很大时 min / max 用金字塔（准确到 bin），平均用 ~50 万个均匀抽样估计。
        返回 (mean, min, max, 是否近似)。"""
        i0, i1 = max(0, i0), min(self.npts, i1)
        if i1 - i0 <= self.QUICK_STATS:
            s = self.stats(ch, i0, i1)
            return None if s is None else (*s, False)
        g, o = self.gain[ch], self.offset[ch]
        idx = np.linspace(i0, i1 - 1, 500_000).astype(np.int64)
        mean = float(self.raw[idx, ch].mean(dtype=np.float64)) * g + o
        levels = self._pyr.get(ch)
        if levels:
            b, mn, mx = levels[min(len(levels) - 1, 2)]
            ja, jb = i0 // b, max(i0 // b + 1, i1 // b)
            lo, hi = float(mn[ja:jb].min()) * g + o, float(mx[ja:jb].max()) * g + o
        else:
            v = self.raw[idx, ch]
            lo, hi = float(v.min()) * g + o, float(v.max()) * g + o
        return mean, min(lo, hi), max(lo, hi), True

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
            if self._closed:
                break
            try:
                self.pyramid(ch)
            except Exception:
                break
        if self._closed:
            self._close_mmap()

    def envelope(self, ch, s0, n, xoff, xa, xb, width, block=True):
        """数据区间 [s0, s0+n) 中可见部分 [xa, xb] 的显示数组（x 从 xoff 开始）。
        每个屏幕像素一个（或略宽的）bin，给出 min、max 两个点，x 相同 → 每列一笔竖线。bin 不能比 1 像素窄：
        非抗锯齿的细线会把不到 1 像素长的线段丢掉，平直的地方就成了虚线。
        block=False：金字塔还没建好、可见区间又很大时不等它，先返回抽样的近似（self.approx 置 True）。"""
        self.approx = False
        fs = self.fs
        ia = s0 + max(0, int(np.floor((xa - xoff) * fs)) - 1)
        ib = s0 + min(n, int(np.ceil((xb - xoff) * fs)) + 2)
        if ib <= ia:
            return None
        spp = (ib - ia) / max(width, 100)  # 每像素样点数
        if spp <= 1.5:
            return (np.arange(ia, ib) - s0) / fs + xoff, self.scaled(ch, ia, ib)
        levels = self._pyr.get(ch)
        if spp < 2 * self.BASE_BIN or (levels is None and ib - ia <= 3_000_000):
            # 样点不多（或金字塔还没建好但区间不大）：直接对可见区间求 min/max，不等待
            b = int(np.ceil(spp))
            seg = self.raw[ia:ib, ch]
            m = -(-len(seg) // b)
            pad = m * b - len(seg)
            if pad:
                seg = np.concatenate([seg, np.repeat(seg[-1:], pad)])
            v = seg.reshape(m, b)
            return self._interleave(ch, v.min(1), v.max(1), ia + np.arange(m) * b, s0, xoff)
        if levels is None and not block:
            # 大文件刚打开：每个像素只抽 1 个样点先凑合着画（外接硬盘上冷读一次随机读要 ~0.4 ms，不能多抽）
            self.approx = True
            idx = np.minimum((ia + np.arange(int(np.ceil((ib - ia) / spp))) * spp).astype(np.int64), ib - 1)
            v = self.raw[idx, ch]
            return self._interleave(ch, v, v, idx, s0, xoff)
        if levels is None:
            levels = self.pyramid(ch)
        lvl = None
        for b, mn, mx in levels:
            if b <= spp:
                lvl = (b, mn, mx)
        if lvl is None:
            return (np.arange(ia, ib) - s0) / fs + xoff, self.scaled(ch, ia, ib)
        b, mn, mx = lvl
        ja = max(ia // b, -(-s0 // b))
        jb = min(ib // b + 1, (s0 + n) // b, len(mn))
        if jb <= ja:
            return (np.arange(ia, ib) - s0) / fs + xoff, self.scaled(ch, ia, ib)
        mn, mx = mn[ja:jb], mx[ja:jb]
        k = int(np.ceil(spp / b))  # 把这一级的 bin 再 k 个并一个，凑到 ≥ 1 像素
        if k > 1:
            m = -(-len(mn) // k)
            pad = m * k - len(mn)
            if pad:
                mn = np.concatenate([mn, np.repeat(mn[-1:], pad)])
                mx = np.concatenate([mx, np.repeat(mx[-1:], pad)])
            mn, mx = mn.reshape(m, k).min(1), mx.reshape(m, k).max(1)
        return self._interleave(ch, mn, mx, (ja + np.arange(len(mn)) * k) * b, s0, xoff)

    def _interleave(self, ch, mn, mx, starts, s0, xoff):
        m = len(mn)
        y = np.empty(2 * m, dtype=np.float32)
        y[0::2] = self.scale(ch, mn)
        y[1::2] = self.scale(ch, mx)
        x = np.repeat((np.asarray(starts) - s0) / self.fs + xoff, 2)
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


class DerivedData(AbfData):
    """分析结果（平均、基线校正、滤波、减对照）：数据放在内存里（float32），接口和 AbfData 一样，
    在新标签页里打开，原文件不动（Clampfit 的这些命令会直接改数据，这里更保守）。"""

    HEADER_ATTRS = ("adcNames", "adcUnits", "dacUnits", "tagComments", "tagTimesSec", "tagSweeps",
                    "sweepLengthSec", "abfDateTimeString", "abfVersionString", "protocol", "nOperationMode",
                    "_tagSection")

    def __init__(self, src, raw, lens, label, cmd_map=None, keep_tags=True, chans=None, names=None):
        """chans：结果只含原文件的这些通道（默认全部）；names：结果各通道的名字（默认沿用原名）。"""
        self.source = src
        self.label = label
        self.path = f"{src.path} [{label}]"
        a = self.abf = types.SimpleNamespace(**{k: getattr(src.abf, k, None) for k in self.HEADER_ATTRS})
        self._chans = list(chans) if chans is not None else list(range(src.nch))
        a.adcNames = list(names) if names is not None else [src.abf.adcNames[c] for c in self._chans]
        a.adcUnits = [src.abf.adcUnits[c] for c in self._chans]
        self.fs, self.nch = src.fs, len(self._chans)
        self.raw = np.ascontiguousarray(raw, dtype=np.float32)
        self.npts = len(self.raw)
        self.gain, self.offset = np.ones(self.nch), np.zeros(self.nch)
        self.sweep_lens = np.asarray(lens, dtype=np.int64)
        self.sweep_starts = np.concatenate([[0], np.cumsum(self.sweep_lens)[:-1]]).astype(np.int64)
        self.sweep_count = len(self.sweep_lens)
        self.max_sweep_len = int(self.sweep_lens.max())
        a.sweepLengthSec = self.max_sweep_len / self.fs
        if not keep_tags:
            a.tagComments, a.tagTimesSec, a.tagSweeps, a._tagSection = [], [], [], None
        # 每条结果 sweep 对应原文件的哪条：都对得上就沿用原文件的真实开始时间（连续显示时留出空档）
        self._cmd_map = cmd_map or {}
        src_idx = [self._cmd_map.get(i) for i in range(self.sweep_count)]
        acq = None
        if self.sweep_count > 1 and all(k is not None for k in src_idx):
            acq = src.sweep_times[src_idx] + src.acq0
        self._init_timing(acq)
        a.headerText = f"{label}（由 {os.path.basename(src.path)} 计算，未保存）\n\n" + getattr(src.abf, "headerText", "")
        self._pyr, self._pyr_lock, self._cmd = {}, threading.Lock(), {}
        self._closed, self._thread = False, None
        if self.npts > 200_000:
            self._thread = threading.Thread(target=self._build_all, daemon=True)
            self._thread.start()

    def _close_mmap(self):
        pass  # 数据在内存里

    def cmd(self, ch, sweep):
        s = self._cmd_map.get(sweep)
        return None if s is None or ch >= len(self._chans) else self.source.cmd(self._chans[ch], s)

    def sweep_array(self, ch, s):
        s0 = int(self.sweep_starts[s])
        return self.raw[s0:s0 + int(self.sweep_lens[s]), ch]


def gaussian_lowpass(y, fs, fc):
    """Gaussian 低通（和 Clampfit / Colquhoun 的定义一样：σ = 0.1325 / fc）。长核用 FFT 卷积。"""
    sigma = 0.1325 / fc * fs
    if sigma < 0.3:
        return np.asarray(y, dtype=np.float32)
    half = int(np.ceil(4 * sigma))
    k = np.exp(-0.5 * (np.arange(-half, half + 1) / sigma) ** 2)
    k /= k.sum()
    y = np.asarray(y, dtype=np.float64)
    yp = np.concatenate([np.full(half, y[0]), y, np.full(half, y[-1])])  # 两端按端点值延伸，避免边缘塌下去
    if len(k) < 64:
        out = np.convolve(yp, k, mode="valid")
    else:
        n = len(yp) + len(k) - 1
        nfft = 1 << (n - 1).bit_length()
        out = np.fft.irfft(np.fft.rfft(yp, nfft) * np.fft.rfft(k, nfft), nfft)[len(k) - 1:len(yp)]
    return out.astype(np.float32)


def boxcar(y, n):
    """滑动平均（Clampfit 的 Boxcar），n 个点。"""
    n = max(1, int(n))
    if n == 1:
        return np.asarray(y, dtype=np.float32)
    y = np.asarray(y, dtype=np.float64)
    h = n // 2
    yp = np.concatenate([np.full(h, y[0]), y, np.full(n - 1 - h, y[-1])])
    c = np.concatenate([[0.0], np.cumsum(yp)])
    return ((c[n:] - c[:-n]) / n).astype(np.float32)


def write_abf1(path, sweeps, fs, units="pA"):
    """写单通道 ABF1（episodic，int16）。头部字段位置照 pyabf.abfWriter.writeABF1（MIT）；
    不同的是缩放系数和偏移按数据范围算（误差 ≈ 范围 / 60000，pyabf 那个按 10 的幂取，精度可能差 10 倍），
    头部留足 16 块并把 telegraph 关掉，数据用 numpy 一次写出。sweeps: (sweep 数, 每条点数)。"""
    import struct
    sweeps = np.asarray(sweeps, dtype=np.float64)
    count, per = sweeps.shape
    total = count * per
    lo, hi = (float(sweeps.min()), float(sweeps.max())) if total else (0.0, 0.0)
    offset = (lo + hi) / 2
    gain = max((hi - lo) / 2 / 32000, 1e-12)              # 每个 LSB 代表多少单位
    adc_range, resolution = 10.0, 2 ** 15
    scale = adc_range / resolution / gain                  # pyabf：gain = range / resolution / scale
    blocks = 16
    head = bytearray(blocks * 512)
    struct.pack_into("4s", head, 0, b"ABF ")
    struct.pack_into("f", head, 4, 1.83)
    struct.pack_into("h", head, 8, 5)            # nOperationMode：episodic
    struct.pack_into("i", head, 10, total)       # lActualAcqLength
    struct.pack_into("i", head, 16, count)       # lActualEpisodes
    struct.pack_into("i", head, 40, blocks)      # lDataSectionPtr（以 512 字节块计）
    struct.pack_into("h", head, 100, 0)          # nDataFormat：0 = int16
    struct.pack_into("h", head, 120, 1)          # nADCNumChannels
    struct.pack_into("f", head, 122, 1e6 / fs)   # fADCSampleInterval (µs)
    struct.pack_into("i", head, 138, per)        # lNumSamplesPerEpisode
    struct.pack_into("i", head, 252, resolution)  # lADCResolution
    struct.pack_into("f", head, 244, adc_range)  # fADCRange
    unit = units.encode("latin-1", "replace")[:8].ljust(8)
    for i in range(16):
        struct.pack_into("f", head, 922 + i * 4, scale)    # fInstrumentScaleFactor
        struct.pack_into("f", head, 986 + i * 4, offset)   # fInstrumentOffset
        struct.pack_into("f", head, 1050 + i * 4, 1.0)     # fSignalGain
        struct.pack_into("f", head, 730 + i * 4, 1.0)      # fADCProgrammableGain
        struct.pack_into("8s", head, 602 + i * 8, unit)
        struct.pack_into("h", head, 4512 + i * 2, 0)       # nTelegraphEnable
    # 用写进文件的 float32 系数反算，保证读回来的缩放和这里一致
    g32 = np.float32(adc_range) / np.float32(resolution) / np.float32(scale)
    raw = np.clip(np.round((sweeps - np.float32(offset)) / g32), -32768, 32767).astype("<i2")
    with open(path, "wb") as f:
        f.write(head)
        f.write(raw.tobytes())
        f.write(bytes((-total * 2) % 512))


def write_atf(path, columns, titles, comment=""):
    """Axon Text File（ATF 1.0，Clampfit 能直接打开）。columns: 等长的一组数组。"""
    with open(path, "w", encoding="latin-1", errors="replace", newline="\r\n") as f:
        f.write("ATF\t1.0\n")
        f.write(f"2\t{len(columns)}\n")
        f.write('"AcquisitionMode=Episodic Stimulation"\n')
        f.write(f'"Comment={comment}"\n')
        f.write("\t".join(f'"{t}"' for t in titles) + "\n")
        arr = np.column_stack(columns)
        for row in arr:
            f.write("\t".join("" if not np.isfinite(v) else f"{v:.7g}" for v in row) + "\n")


# ======================================================== cursor 之间的统计
STAT_COLUMNS = ["文件", "Sweep", "通道", "单位", "区间起 (s)", "区间止 (s)", "基线", "峰值", "峰值时间 (s)",
                "反向峰", "平均", "标准差", "面积 (单位·ms)", "上升时间 10–90 (ms)", "半高宽 (ms)",
                "最大上升斜率 (单位/ms)", "最大衰减斜率 (单位/ms)", "最大值", "最小值"]


def segment_stats(y, fs, t0, base=0.0, polarity="pos"):
    """一段数据的 Clampfit 式统计。峰值、面积、斜率都相对基线；时间从 sweep 开头算。"""
    y = np.asarray(y, dtype=np.float64)
    n = len(y)
    if n == 0:
        return None
    yb = y - base
    if polarity == "neg":
        ip = int(np.argmin(yb))
    elif polarity == "abs":
        ip = int(np.argmax(np.abs(yb)))
    else:
        ip = int(np.argmax(yb))
    peak = float(yb[ip])
    sign = 1.0 if peak >= 0 else -1.0
    ia = int(np.argmin(yb)) if sign > 0 else int(np.argmax(yb))
    z = yb * sign  # 峰朝上
    amp = abs(peak)
    rise = hw = np.nan
    if amp > 0 and ip > 0:
        pre = z[:ip + 1]
        a10 = np.flatnonzero(pre >= 0.1 * amp)
        a90 = np.flatnonzero(pre >= 0.9 * amp)
        if len(a10) and len(a90):
            rise = (a90[0] - a10[0]) / fs * 1e3
    if amp > 0:
        below_l = np.flatnonzero(z[:ip] < 0.5 * amp)
        below_r = np.flatnonzero(z[ip:] < 0.5 * amp)
        if len(below_l) and len(below_r):
            hw = ((ip + below_r[0]) - (below_l[-1] + 1)) / fs * 1e3
    dz = np.diff(z) * fs / 1e3 if n > 1 else np.array([np.nan])
    up = float(np.max(dz[:max(ip, 1)])) * sign if n > 1 else np.nan
    down = float(np.min(dz[ip:])) * sign if n > 1 and ip < n - 1 else np.nan
    area = float(np.sum((yb[1:] + yb[:-1]) / 2)) / fs * 1e3 if n > 1 else 0.0
    return dict(base=base, peak=peak, peak_t=t0 + ip / fs, anti=float(yb[ia]), mean=float(y.mean()),
                sd=float(y.std(ddof=1)) if n > 1 else 0.0, area=area, rise=rise, hw=hw, up=up, down=down,
                max=float(y.max()), min=float(y.min()))


# ======================================================== 曲线拟合（Clampfit 的 Analyze ▸ Fit，常用的几种）
CURSOR_COLUMNS = ["文件", "Sweep", "通道", "单位", "t1 (s)", "y1", "t2 (s)", "y2", "t3 (s)", "y3", "t4 (s)", "y4",
                  "Δt12 (s)", "Δy12", "Δt34 (s)", "Δy34"]
FIT_COLUMNS = ["文件", "Sweep", "通道", "函数", "区间起 (s)", "区间止 (s)", "A1", "τ1 (ms)", "A2", "τ2 (ms)",
               "C（稳态）", "斜率 (单位/s)", "截距", "加权 τ (ms)", "SSE", "R²"]
FIT_FUNCS = ("单指数 A·e^(−t/τ) + C", "双指数 A1·e^(−t/τ1) + A2·e^(−t/τ2) + C", "直线 a·t + b")


def _nelder_mead(f, x0, step=0.5, iters=300, tol=1e-10):
    """很小的 Nelder–Mead（不想为这个引入 scipy）。"""
    n = len(x0)
    pts = [np.asarray(x0, float)] + [np.asarray(x0, float) + step * np.eye(n)[i] for i in range(n)]
    vals = [f(p) for p in pts]
    for _ in range(iters):
        order = np.argsort(vals)
        pts, vals = [pts[i] for i in order], [vals[i] for i in order]
        if abs(vals[-1] - vals[0]) <= tol * (abs(vals[0]) + 1e-30):
            break
        c = np.mean(pts[:-1], axis=0)
        xr = c + (c - pts[-1])
        fr = f(xr)
        if fr < vals[0]:
            xe = c + 2 * (c - pts[-1])
            fe = f(xe)
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = c + 0.5 * (pts[-1] - c)
            fc = f(xc)
            if fc < vals[-1]:
                pts[-1], vals[-1] = xc, fc
            else:
                pts = [pts[0]] + [pts[0] + 0.5 * (p - pts[0]) for p in pts[1:]]
                vals = [vals[0]] + [f(p) for p in pts[1:]]
    i = int(np.argmin(vals))
    return pts[i], vals[i]


def fit_curve(t, y, func=0):
    """拟合 y(t)，t 从区间起点算起（同 Clampfit）。指数拟合用 variable projection：
    τ 固定时 A、C 是线性最小二乘，只需要搜 log τ。返回 (参数 dict, 拟合曲线)。"""
    t = np.asarray(t, dtype=np.float64)
    t = t - t[0]
    y = np.asarray(y, dtype=np.float64)
    if func == 2:
        a, b = np.polyfit(t, y, 1)
        yf = a * t + b
        p = dict(slope=a, intercept=b)
    else:
        T = max(t[-1], 1e-9)
        dt = T / max(len(t) - 1, 1)
        sub = slice(None, None, max(1, len(t) // 4000))  # 搜 τ 时用抽样，最后在全部点上解

        def solve(taus, ts, ys):
            M = np.column_stack([np.exp(-ts / tau) for tau in taus] + [np.ones_like(ts)])
            coef, *_ = np.linalg.lstsq(M, ys, rcond=None)
            r = ys - M @ coef
            return float(r @ r), coef

        lo, hi = np.log(max(dt / 2, 1e-9)), np.log(T * 20)
        ts, ys = t[sub], y[sub]
        if func == 0:
            grid = np.linspace(lo, hi, 80)
            k = int(np.argmin([solve([np.exp(g)], ts, ys)[0] for g in grid]))
            best, _ = _nelder_mead(lambda x: solve([np.exp(np.clip(x[0], lo, hi))], ts, ys)[0], [grid[k]], step=0.1)
            taus = [float(np.exp(np.clip(best[0], lo, hi)))]
        else:
            grid = np.linspace(lo, hi, 24)
            cand = [(solve([np.exp(g1), np.exp(g2)], ts, ys)[0], g1, g2)
                    for i, g1 in enumerate(grid) for g2 in grid[i + 1:]]
            _, g1, g2 = min(cand)
            best, _ = _nelder_mead(lambda x: solve(np.exp(np.clip(x, lo, hi)), ts, ys)[0], [g1, g2], step=0.3)
            taus = sorted(float(v) for v in np.exp(np.clip(best, lo, hi)))
        _, coef = solve(taus, t, y)
        M = np.column_stack([np.exp(-t / tau) for tau in taus] + [np.ones_like(t)])
        yf = M @ coef
        p = dict(A1=coef[0], tau1=taus[0] * 1e3, C=coef[-1])
        if func == 1:
            p.update(A2=coef[1], tau2=taus[1] * 1e3)
            w = abs(coef[0]) + abs(coef[1])
            p["tau_w"] = (abs(coef[0]) * taus[0] + abs(coef[1]) * taus[1]) / w * 1e3 if w else np.nan
    r = y - yf
    sse = float(r @ r)
    sst = float(((y - y.mean()) ** 2).sum())
    p.update(sse=sse, r2=1 - sse / sst if sst > 0 else np.nan)
    return p, yf


# ======================================================== 事件检测 / 直方图 / 功率谱
EVENT_COLUMNS = ["文件", "Sweep", "通道", "事件 #", "越过阈值 (s)", "峰值时间 (s)", "峰值", "幅度（相对基线）",
                 "半高宽 (ms)", "距上一个 (ms)"]
EVENT_SUM_COLUMNS = ["文件", "Sweep", "通道", "事件数", "时长 (s)", "频率 (Hz)", "平均幅度", "平均半高宽 (ms)",
                     "平均间隔 (ms)"]


def detect_events(y, fs, threshold, baseline, direction=1, min_gap=0.001):
    """Clampfit Threshold Search 的简化版：信号越过阈值算一个事件，回到阈值以下结束；
    两个事件起点间隔小于 min_gap（秒）时后一个并进前一个。返回 [(起点, 峰值点, 半高宽点数)]（样点序号）。"""
    z = (np.asarray(y, dtype=np.float64) - baseline) * direction
    th = (threshold - baseline) * direction
    above = z >= th
    starts = np.flatnonzero(above[1:] & ~above[:-1]) + 1
    ends = np.flatnonzero(~above[1:] & above[:-1]) + 1
    gap = max(1, int(round(min_gap * fs)))
    out, last = [], -10 ** 12
    for st in starts:
        if st - last < gap:
            continue
        k = np.searchsorted(ends, st)
        en = int(ends[k]) if k < len(ends) else len(z)
        pk = st + int(np.argmax(z[st:en]))
        half = z[pk] / 2
        l = pk
        while l > 0 and z[l - 1] >= half:
            l -= 1
        r = pk
        while r < len(z) - 1 and z[r + 1] >= half:
            r += 1
        out.append((int(st), int(pk), int(r - l + 1)))
        last = st
    return out


def power_spectrum(y, fs, nseg=32):
    """Welch 法功率谱密度（Hann 窗、50% 重叠），单位²/Hz。"""
    y = np.asarray(y, dtype=np.float64)
    y = y - y.mean()
    n = len(y)
    L = max(16, 1 << int(np.floor(np.log2(max(n // max(nseg // 2, 1), 16)))))
    L = min(L, 1 << int(np.floor(np.log2(n)))) if n >= 16 else n
    win = np.hanning(L)
    step = L // 2
    segs = [y[i:i + L] for i in range(0, n - L + 1, step)] or [np.pad(y, (0, L - n))]
    acc = np.zeros(L // 2 + 1)
    for sg in segs:
        acc += np.abs(np.fft.rfft((sg - sg.mean()) * win)) ** 2
    psd = acc / len(segs) / (fs * (win ** 2).sum())
    psd[1:-1] *= 2
    return np.fft.rfftfreq(L, 1 / fs), psd


# ======================================================== 工具栏图标（自己画的，不用任何外部素材）
_ICONS = {}


def _icon_painter(name, p):
    """在 18×18 的格子里画图标。"""
    ink, red, blue, grey = QtGui.QColor("#2b2b2b"), QtGui.QColor(SEL_COLOR), QtGui.QColor("#2f6fd0"), QtGui.QColor("#9aa1ab")
    P = QtCore.QPointF

    def pen(c=ink, w=1.4, style=QtCore.Qt.SolidLine):
        p.setPen(QtGui.QPen(c, w, style, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        p.setBrush(QtCore.Qt.NoBrush)

    def poly(pts, c=ink, fill=True):
        p.setPen(QtGui.QPen(c, 1.0) if not fill else QtCore.Qt.NoPen)
        p.setBrush(c if fill else QtCore.Qt.NoBrush)
        p.drawPolygon(QtGui.QPolygonF([P(*q) for q in pts]))

    def line(*pts, c=ink, w=1.4, style=QtCore.Qt.SolidLine):
        pen(c, w, style)
        p.drawPolyline(QtGui.QPolygonF([P(*q) for q in pts]))

    def wave(y, c=ink, x0=2, x1=16, amp=2.5, w=1.3):
        pts = [(x, y - amp * np.sin((x - x0) / (x1 - x0) * 2 * np.pi) * (1 if (x - x0) < 9 else 0.4))
               for x in np.linspace(x0, x1, 15)]
        line(*pts, c=c, w=w)

    def arrow_h(y, a, b, c=ink):  # 双向水平箭头
        line((a + 2, y), (b - 2, y), c=c)
        poly([(a, y), (a + 3, y - 2.5), (a + 3, y + 2.5)], c)
        poly([(b, y), (b - 3, y - 2.5), (b - 3, y + 2.5)], c)

    def arrow_v(x, a, b, c=ink):
        line((x, a + 2), (x, b - 2), c=c)
        poly([(x, a), (x - 2.5, a + 3), (x + 2.5, a + 3)], c)
        poly([(x, b), (x - 2.5, b - 3), (x + 2.5, b - 3)], c)

    def glass(sign, letter):
        pen(ink, 1.6)
        p.drawEllipse(QtCore.QRectF(1.5, 1.5, 10, 10))
        line((10, 10), (15.5, 15.5), w=2.2)
        line((4, 6.5), (9, 6.5), w=1.5)
        if sign > 0:
            line((6.5, 4), (6.5, 9), w=1.5)
        f = p.font()
        f.setPixelSize(8)
        f.setBold(True)
        p.setFont(f)
        p.setPen(blue)
        p.drawText(QtCore.QRectF(11, 0, 7, 9), QtCore.Qt.AlignCenter, letter)

    if name in ("undo", "redo"):
        s = 1 if name == "undo" else -1
        path = QtGui.QPainterPath()
        cx = 9
        path.moveTo(cx - s * 4, 7)
        path.cubicTo(cx + s * 6, 5, cx + s * 7, 14, cx - s * 1, 14)
        pen(w=1.6)
        p.drawPath(path)
        poly([(cx - s * 7, 7), (cx - s * 3, 3.5), (cx - s * 3, 10.5)])
    elif name == "fit_y":
        arrow_v(4, 1, 17, blue)
        wave(9, x0=7, x1=17, amp=4)
    elif name == "fit_x":
        line((1.5, 3), (1.5, 15))
        line((16.5, 3), (16.5, 15))
        arrow_h(9, 2.5, 15.5, blue)
    elif name == "full_scale":
        pen(grey, 1.2)
        p.drawRect(QtCore.QRectF(4.5, 4.5, 9, 9))
        for (x, y, dx, dy) in ((1, 1, 1, 1), (17, 1, -1, 1), (1, 17, 1, -1), (17, 17, -1, -1)):
            line((x + 3.5 * dx, y + 3.5 * dy), (x, y), c=blue, w=1.4)
            poly([(x, y), (x + 3.5 * dx, y), (x, y + 3.5 * dy)], blue)
    elif name == "auto_all":
        pen(grey, 1.2)
        p.drawRect(QtCore.QRectF(1.5, 1.5, 15, 15))
        wave(9, x0=3, x1=15, amp=4.5)
    elif name == "between":
        line((3, 1), (3, 17), c=QtGui.QColor("#e67e22"), w=1.6)
        line((15, 1), (15, 17), c=QtGui.QColor("#e67e22"), w=1.6, style=QtCore.Qt.DashLine)
        arrow_h(9, 4, 14, blue)
    elif name in ("x_in", "x_out", "y_in", "y_out"):
        glass(1 if name.endswith("in") else -1, name[0].upper())
    elif name in ("prev", "next"):
        s = 1 if name == "next" else -1
        cx = 9
        poly([(cx - s * 4, 3), (cx + s * 4, 9), (cx - s * 4, 15)])
        line((cx + s * 6, 3), (cx + s * 6, 15), w=2)
    elif name == "sweep_list":
        wave(5, c=ink, amp=2)
        wave(9.5, c=ink, amp=2)
        wave(14, c=red, amp=2, w=1.7)
    elif name == "select":
        for i, y in enumerate((4, 9, 14)):
            line((8, y), (17, y), c=ink if i != 1 else grey)
            if i != 1:
                line((1.5, y), (3.5, y + 2), (6.5, y - 2.5), c=blue, w=1.6)
    elif name == "hide":
        wave(9, c=grey, amp=3)
        line((11, 10), (17, 16), c=red, w=2)
        line((17, 10), (11, 16), c=red, w=2)
    elif name == "distribute":
        for i, y in enumerate((4, 9, 14)):
            wave(y, c=red if i == 0 else ink, x0=2 + i * 0, x1=16, amp=1.8)
        arrow_v(17, 2, 16, blue)
    elif name in ("sig_prev", "sig_next"):
        pen(grey, 1.2)
        p.drawRect(QtCore.QRectF(1.5, 1.5, 10, 6.5))
        p.drawRect(QtCore.QRectF(1.5, 10, 10, 6.5))
        p.fillRect(QtCore.QRectF(1.5, 1.5 if name == "sig_prev" else 10, 3, 6.5), QtGui.QColor(BAR_COLORS[1]))
        if name == "sig_prev":
            poly([(15, 3), (12.5, 8), (17.5, 8)], blue)
        else:
            poly([(15, 15), (12.5, 10), (17.5, 10)], blue)
    elif name == "boxes":
        line((5, 1), (5, 17), c=QtGui.QColor("#e67e22"), w=1.6)
        pen(ink, 1.1)
        p.setBrush(QtGui.QColor("white"))
        p.drawRect(QtCore.QRectF(6.5, 3.5, 10, 7))
        line((8.5, 6), (14.5, 6), w=1)
        line((8.5, 8.5), (12.5, 8.5), w=1)
    elif name == "bring":
        pen(grey, 1.2)
        p.drawRect(QtCore.QRectF(5.5, 1.5, 11, 15))
        line((9, 3), (9, 15), c=QtGui.QColor("#e67e22"), w=1.6)
        line((1, 9), (6, 9), c=blue, w=1.6)
        poly([(7.5, 9), (4.5, 6.5), (4.5, 11.5)], blue)
    elif name == "follow":
        wave(9, x0=6, x1=17, amp=4)
        arrow_v(3, 2, 16, blue)
        line((1, 2), (5, 2), c=blue, w=1)
        line((1, 16), (5, 16), c=blue, w=1)
    elif name == "rect":
        pen(blue, 1.3, QtCore.Qt.DashLine)
        p.drawRect(QtCore.QRectF(1.5, 3.5, 12, 9))
        line((10, 10), (16.5, 16.5), w=2)
    elif name == "overview":
        pen(grey, 1.2)
        p.drawRect(QtCore.QRectF(1.5, 6.5, 15, 6))
        wave(9.5, x0=2.5, x1=15.5, amp=1.6, w=1)
        p.fillRect(QtCore.QRectF(6, 6.5, 5, 6), QtGui.QColor(47, 111, 208, 90))
        line((6, 5.5), (6, 13.5), c=blue, w=1.5)
        line((11, 5.5), (11, 13.5), c=blue, w=1.5)
    elif name == "panel":
        pen(ink, 1.2)
        p.drawRect(QtCore.QRectF(1.5, 2.5, 15, 13))
        p.fillRect(QtCore.QRectF(11, 3, 5, 12), QtGui.QColor("#c9d3e0"))
        line((11, 2.5), (11, 15.5), w=1.2)
    elif name == "stats":
        for i, h in enumerate((6, 11, 8, 14)):
            p.fillRect(QtCore.QRectF(2 + i * 4, 17 - h, 3, h), blue if i != 3 else red)
    elif name == "fit":
        xs = np.linspace(2, 16, 8)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(ink)
        for x in xs:
            yv = 3 + 11 * (1 - np.exp(-(x - 2) / 3.5)) + (0.9 if int(x) % 2 else -0.9)
            p.drawEllipse(QtCore.QPointF(x, 18 - yv), 1.1, 1.1)
        line(*[(x, 18 - (3 + 11 * (1 - np.exp(-(x - 2) / 3.5)))) for x in np.linspace(2, 16, 20)], c=blue, w=1.6)
    elif name == "average":
        wave(6, c=grey, amp=3)
        wave(12, c=grey, amp=2)
        wave(9, c=red, amp=2.5, w=1.8)
    elif name == "props":
        pen(ink, 1.2)
        p.drawRect(QtCore.QRectF(1.5, 2.5, 15, 13))
        p.fillRect(QtCore.QRectF(2, 3, 14, 3), QtGui.QColor("#6d7889"))
        wave(11, x0=3, x1=15, amp=2.5, w=1.1)


def make_icon(name):
    if name not in _ICONS:
        pm = QtGui.QPixmap(36, 36)
        pm.setDevicePixelRatio(2)
        pm.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        _icon_painter(name, p)
        p.end()
        _ICONS[name] = QtGui.QIcon(pm)
    return _ICONS[name]


class AxisButton(pg.GraphicsObject):
    """坐标轴栏里的三角按钮（Clampfit 式）：Y 轴 ▲▼ 以中间为准放大 / 缩小，X 轴 ◀▶ 以左端为准。
    整个圆角小方块（W×H）都能点，比三角形本身大一圈，好点中；悬停时变蓝。"""

    W, H = 22, 20
    POLYS = {"up": [(5, 14.5), (11, 5.5), (17, 14.5)], "down": [(5, 5.5), (11, 14.5), (17, 5.5)],
             "left": [(14.5, 4), (6.5, 10), (14.5, 16)], "right": [(7.5, 4), (15.5, 10), (7.5, 16)]}

    def __init__(self, direction, tip, callback, parent):
        super().__init__(parent)
        self._poly = QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in self.POLYS[direction]])
        self._cb = callback
        self._hover = False
        self.setToolTip(tip)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setZValue(10)

    def boundingRect(self):
        return QtCore.QRectF(0, 0, self.W, self.H)

    def paint(self, p, *args):
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        box = QtCore.QRectF(0.5, 0.5, self.W - 1, self.H - 1)
        p.setPen(QtGui.QPen(QtGui.QColor("#2f6fd0" if self._hover else "#c5ccd6"), 1))
        p.setBrush(QtGui.QColor("#dbe7fb" if self._hover else "#f3f5f8"))
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#2f6fd0" if self._hover else "#5b6573"))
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


ZOOM_MODS = QtCore.Qt.ControlModifier | QtCore.Qt.MetaModifier  # ⌘ / Ctrl + 滚轮 = 缩放


def wheel_pan(vb, ev, axis=None):
    """滚轮 / 触控板平移（不缩放）：上下滚 = Y 平移，左右滚（或 ⇧+滚轮）= X 平移。
    触控板按像素走（图跟着手指），鼠标滚轮每格移 10%。axis = 0 / 1：只动 X / Y（在坐标轴上滚动），
    这时上下滚也用来平移这一个方向（在 X 轴上往下滚 = 往后看）。"""
    W, H = max(vb.width(), 1.0), max(vb.height(), 1.0)
    pd = ev.pixelDelta()
    if not pd.isNull():
        fh, fv = -pd.x() / W, pd.y() / H
    else:
        n = ev.delta() / 120 * 0.1
        horizontal = (ev.orientation() == QtCore.Qt.Horizontal
                      or bool(ev.modifiers() & QtCore.Qt.ShiftModifier))
        fh, fv = (-n, 0.0) if horizontal else (0.0, n)
    (x0, x1), (y0, y1) = vb.viewRange()
    if axis == 0:
        fh, fv = (fh or -fv), 0.0
    elif axis == 1:
        fh, fv = 0.0, (fv or -fh)
    if fh:
        vb.setXRange(x0 + fh * (x1 - x0), x1 + fh * (x1 - x0), padding=0)
    if fv:
        vb.setYRange(y0 + fv * (y1 - y0), y1 + fv * (y1 - y0), padding=0)
    ev.accept()


class DragAxis(pg.AxisItem):
    """Clampfit 式坐标轴：鼠标变放大镜，左键沿轴拖出一段 → 该轴缩放到这一段（拖动时图上显示选区带）；
    双击：设置该轴范围；右键：菜单；⇧+拖动：平移；⌥+拖动：橡皮筋拉伸；滚轮：沿该轴平移，⌘+滚轮：只缩放该轴。"""

    # 由 FileView 注入的回调
    double_clicked = None   # fn(ax, viewbox)
    select_changed = None   # fn(ax, viewbox, lo, hi, finished, valid)
    menu_requested = None   # fn(ax, viewbox, screen_pos)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(magnifier_cursor())
        self._buttons = []
        self._bar = None

    def wheelEvent(self, ev):
        vb = self.linkedView()
        if vb is None:
            ev.ignore()
        elif ev.modifiers() & ZOOM_MODS:
            super().wheelEvent(ev)
        else:
            wheel_pan(vb, ev, 0 if self.orientation in ("top", "bottom") else 1)

    def set_bar(self, color):
        """Y 轴最左边的信号栏底色（Clampfit 的 Signal Properties 栏；None = 不画）。"""
        self._bar = color
        self.update()

    def _bar_width(self):
        return self.label.boundingRect().height() + 2

    def paint(self, p, *args):
        if self._bar and self._ax() == 1:
            r = self.mapRectFromParent(self.geometry())
            p.fillRect(QtCore.QRectF(r.left(), r.top(), self._bar_width(), r.height()), QtGui.QColor(self._bar))
        super().paint(p, *args)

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
        n, gap = len(buttons), 4
        W, H = AxisButton.W, AxisButton.H
        top = r.center().y() - (n * H + (n - 1) * gap) / 2
        for i, b in enumerate(buttons):
            if self._ax() == 1:   # Y 轴：信号栏右边、坐标轴栏的垂直正中，上下排
                b.setPos(r.left() + self._bar_width() + 2, top + i * (H + gap))
            else:                 # X 轴：在坐标轴左端外侧（Y 轴栏下面的角上），左右排
                b.setPos(r.left() - (W + gap) * (n - i) - 4, r.top() + 4)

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
    右键 = 中文菜单。其他拖动按当前鼠标模式（平移 / 框选）；按住空格拖动一律平移。
    滚轮 / 触控板 = 平移（上下 = Y，左右 = X），⌘ + 滚轮 = 缩放。平移时光标是手形。"""

    shift_clicked = None   # fn()
    menu_requested = None  # fn(viewbox, screen_pos)
    left_clicked = None    # fn(viewbox, scene_pos)：单击选中 sweep
    double_clicked = None  # fn(viewbox)

    space_pan = False      # 按住空格（MainWindow 的事件过滤器设置）
    _hand = None           # 现在套在整个程序上的手形光标："open" / "closed" / None
    _dragging = False

    @staticmethod
    def set_hand(kind):
        """张开的手 = 按住空格、可以拖；握拳 = 正在拖着平移。用 override cursor，坐标轴的放大镜等也一起盖住。"""
        shape = {"open": QtCore.Qt.OpenHandCursor, "closed": QtCore.Qt.ClosedHandCursor}.get(kind)
        if DataBox._hand is None and shape is not None:
            QtWidgets.QApplication.setOverrideCursor(shape)
        elif DataBox._hand is not None and shape is not None:
            QtWidgets.QApplication.changeOverrideCursor(shape)
        elif DataBox._hand is not None:
            QtWidgets.QApplication.restoreOverrideCursor()
        DataBox._hand = kind

    @staticmethod
    def set_space(on):
        DataBox.space_pan = on
        if not DataBox._dragging:
            DataBox.set_hand("open" if on else None)

    def wheelEvent(self, ev, axis=None):
        if ev.modifiers() & ZOOM_MODS:
            super().wheelEvent(ev, axis)
        else:
            wheel_pan(self, ev, axis)

    def mouseDragEvent(self, ev, axis=None):
        if ev.isStart():
            self._area = (axis is None and ev.button() == QtCore.Qt.LeftButton and not DataBox.space_pan and
                          bool(ev.modifiers() & (QtCore.Qt.ControlModifier | QtCore.Qt.MetaModifier)))
            self._pan = (not self._area and ev.button() == QtCore.Qt.LeftButton and
                         (DataBox.space_pan or self.state["mouseMode"] == pg.ViewBox.PanMode))
            if self._pan:
                DataBox._dragging = True
                DataBox.set_hand("closed")
        if getattr(self, "_pan", False):
            mode = self.state["mouseMode"]
            self.state["mouseMode"] = pg.ViewBox.PanMode
            try:
                super().mouseDragEvent(ev, axis)
            finally:
                self.state["mouseMode"] = mode
                if ev.isFinish():
                    self._pan = False
                    DataBox._dragging = False
                    DataBox.set_hand("open" if DataBox.space_pan else None)
            return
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
        if ev.button() == QtCore.Qt.LeftButton and not ev.modifiers():
            ev.accept()
            if ev.double():
                if self.double_clicked:
                    self.double_clicked(self)
            elif self.left_clicked:
                self.left_clicked(self, ev.scenePos())
            return
        super().mouseClickEvent(ev)


class VLines(pg.GraphicsObject):
    """一组贯穿上下的竖线（拼接显示里 sweep 之间的分隔线），只画视野里的。"""

    def __init__(self, pen):
        super().__init__()
        self._x = np.empty(0)
        self._pen = pen

    def set_x(self, xs):
        self._x = np.asarray(xs, dtype=float)
        self.prepareGeometryChange()
        self.update()

    def viewTransformChanged(self):
        super().viewTransformChanged()
        self.prepareGeometryChange()

    def boundingRect(self):
        r = self.viewRect()
        return QtCore.QRectF() if r is None else r

    def paint(self, p, *args):
        r = self.viewRect()
        if r is None or not len(self._x):
            return
        xs = self._x[(self._x >= r.left()) & (self._x <= r.right())]
        if len(xs) > 3000:  # 太密了画出来也是一片灰
            return
        p.setPen(self._pen)
        for x in xs:
            p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))


class TagMarks(VLines):
    """所有 tag 的竖线画在一个对象里（有的文件上千个 tag，一个 tag 一个 InfiniteLine 会让打开慢好几秒）。
    视野里的 tag 不多时在顶部写注释；当前 tag 换颜色（同 Clampfit）。"""

    MAX_LABELS = 40

    def __init__(self, labels=True):
        super().__init__(pg.mkPen("#8e44ad", width=1, style=QtCore.Qt.DotLine))
        self._labels = labels
        self._text = []
        self._cur = None

    def set_tags(self, xs, texts, current=None):
        self._text = list(texts)
        self._cur = current
        self.set_x(xs)

    def paint(self, p, *args):
        r = self.viewRect()
        if r is None or not len(self._x):
            return
        vis = np.flatnonzero((self._x >= r.left()) & (self._x <= r.right()))
        if len(vis) > 3000:
            return
        for i in vis:
            cur = i == self._cur
            p.setPen(pg.mkPen("#e67e22" if cur else "#8e44ad", width=2 if cur else 1,
                              style=QtCore.Qt.SolidLine if cur else QtCore.Qt.DotLine))
            p.drawLine(QtCore.QPointF(self._x[i], r.top()), QtCore.QPointF(self._x[i], r.bottom()))
        if not self._labels or len(vis) > self.MAX_LABELS:
            return
        tr = p.transform()
        p.save()
        p.resetTransform()
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        fm = QtGui.QFontMetrics(f)
        top = min(tr.map(QtCore.QPointF(0, r.top())).y(), tr.map(QtCore.QPointF(0, r.bottom())).y())
        for k, i in enumerate(vis):
            text = str(self._text[i]) if i < len(self._text) else ""
            if not text:
                continue
            pt = tr.map(QtCore.QPointF(self._x[i], 0))
            box = QtCore.QRectF(pt.x() + 2, top + 4 + (k % 3) * (fm.height() + 3), fm.horizontalAdvance(text) + 6,
                                fm.height() + 2)
            p.fillRect(box, QtGui.QColor(255, 255, 255, 215))
            p.setPen(QtGui.QColor("#e67e22" if i == self._cur else "#8e44ad"))
            p.drawText(box, QtCore.Qt.AlignCenter, text)
        p.restore()


class CursorBarBox(pg.ViewBox):
    """绘图区上方的灰色 cursor 条：cursor 的三角手柄和编号在这里；右键 = cursor 菜单，双击 = cursor 属性。"""

    menu_requested = None   # fn(screen_pos)
    double_clicked = None   # fn()

    def __init__(self):
        super().__init__(enableMenu=False)
        self.setMouseEnabled(False, False)

    def mouseClickEvent(self, ev):
        if ev.button() == QtCore.Qt.RightButton and self.menu_requested:
            ev.accept()
            self.menu_requested(ev.screenPos().toPoint())
        elif ev.button() == QtCore.Qt.LeftButton and ev.double() and self.double_clicked:
            ev.accept()
            self.double_clicked()
        else:
            ev.ignore()

    def mouseDragEvent(self, ev, axis=None):
        ev.ignore()

    def wheelEvent(self, ev, axis=None):
        ev.ignore()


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


# ============================================================ 对话框
def _button_box(dlg, layout):
    bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    layout.addWidget(bb) if isinstance(layout, QtWidgets.QBoxLayout) else layout.addRow(bb)
    return bb


class SweepSelectDialog(QtWidgets.QDialog):
    """Clampfit 的 View ▸ Select Sweeps：列表里拖选 / ⇧ / ⌘ 多选，或者直接输入 3,10..13,15。"""

    def __init__(self, n, sel, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择 sweep (Select Sweeps)")
        self.n = n
        lay = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.list.addItems([f"Sweep {i + 1}" for i in range(n)])
        self.list.setMinimumHeight(260)
        row.addWidget(self.list, 1)
        col = QtWidgets.QVBoxLayout()
        for text, fn in (("全选", lambda: np.ones(n, bool)), ("全不选", lambda: np.zeros(n, bool)),
                         ("反选", lambda: ~self.selection()),
                         ("奇数", lambda: np.arange(n) % 2 == 0), ("偶数", lambda: np.arange(n) % 2 == 1)):
            b = QtWidgets.QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda *_, fn=fn: self._set(fn()))
            col.addWidget(b)
        col.addStretch(1)
        row.addLayout(col)
        lay.addLayout(row)
        form = QtWidgets.QFormLayout()
        self.edit = QtWidgets.QLineEdit()
        self.edit.setPlaceholderText("例如 3,10..13,15")
        self.edit.textEdited.connect(self._from_text)
        form.addRow("范围", self.edit)
        lay.addLayout(form)
        self.msg = QtWidgets.QLabel("编号从 1 开始；逗号分隔，连续的一段用 .. 连起来")
        self.msg.setStyleSheet("color: #777; font-size: 11px;")
        lay.addWidget(self.msg)
        _button_box(self, lay)
        self.list.itemSelectionChanged.connect(self._to_text)
        self._set(np.asarray(sel, bool))

    def selection(self):
        out = np.zeros(self.n, bool)
        for it in self.list.selectedItems():
            out[self.list.row(it)] = True
        return out

    def _set(self, sel):
        self.list.blockSignals(True)
        self.list.clearSelection()
        for i in np.flatnonzero(sel):
            self.list.item(int(i)).setSelected(True)
        self.list.blockSignals(False)
        self._to_text()

    def _to_text(self):
        self.edit.setText(format_sweep_list(np.flatnonzero(self.selection())))
        self.msg.setText(f"已选 {int(self.selection().sum())} / {self.n} 条")

    def _from_text(self, text):
        try:
            idx = parse_sweep_list(text, self.n)
        except ValueError as ex:
            self.msg.setText(f"看不懂：{ex}")
            return
        sel = np.zeros(self.n, bool)
        sel[idx] = True
        self.list.blockSignals(True)
        self.list.clearSelection()
        for i in idx:
            self.list.item(i).setSelected(True)
        self.list.blockSignals(False)
        self.msg.setText(f"已选 {len(idx)} / {self.n} 条")


class DistributeDialog(QtWidgets.QDialog):
    """Clampfit 的 View ▸ Distribute Traces：把叠加的 sweep 上下错开（只影响显示）。"""

    def __init__(self, on, value, unit, name, parent=None):
        super().__init__(parent)
        self.setWindowTitle("错开排列 (Distribute Traces)")
        self.unit = unit
        form = QtWidgets.QFormLayout(self)
        self.cb = QtWidgets.QCheckBox("上下错开 (Vertical Separation)")
        self.cb.setChecked(True)
        form.addRow(self.cb)
        self.r_active = QtWidgets.QRadioButton(f"当前通道（{name}）")
        self.r_all = QtWidgets.QRadioButton("全部通道")
        self.r_active.setChecked(True)
        box = QtWidgets.QVBoxLayout()
        box.addWidget(self.r_active)
        box.addWidget(self.r_all)
        form.addRow("应用于", box)
        self.value = QtWidgets.QLineEdit(f"{value:g}")
        self.value.setValidator(QtGui.QDoubleValidator(0, 1e12, 6))
        self.unit_label = QtWidgets.QLabel(unit)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.value)
        row.addWidget(self.unit_label)
        form.addRow("间距", row)
        self._last = {"active": f"{value:g}", "all": "10"}
        self.r_active.toggled.connect(self._scope_changed)
        hint = QtWidgets.QLabel("当前通道：间距用该通道的单位；全部通道：间距是各通道可见 Y 范围的百分比。\n"
                                "取消勾选 = 关闭错开。")
        hint.setStyleSheet("color: #777; font-size: 11px;")
        form.addRow(hint)
        _button_box(self, form)

    def _scope_changed(self, active):
        old, new = ("all", "active") if active else ("active", "all")
        self._last[old] = self.value.text()
        self.value.setText(self._last[new])
        self.unit_label.setText(self.unit if active else "%")

    def result_values(self):
        try:
            v = float(self.value.text())
        except ValueError:
            v = 0.0
        return self.cb.isChecked(), "active" if self.r_active.isChecked() else "all", v


class CursorDialog(QtWidgets.QDialog):
    """Clampfit 的 Cursor Properties ▸ Move To：按时间 / 样点号 / tag 移动 cursor（绝对或相对）。
    相对移动做过一次之后，F4 重复、⇧F4 反方向。"""

    KINDS = ("time", "sample", "tag")

    def __init__(self, view, k, parent=None):
        super().__init__(parent)
        self.view = view
        self.setWindowTitle("Cursor 属性 (Cursor Properties)")
        form = QtWidgets.QFormLayout(self)
        self.which = QtWidgets.QComboBox()
        self.which.addItems([f"Cursor {i}" for i in CURSOR_STYLE])
        self.which.setCurrentIndex((k or 1) - 1)
        self.which.currentIndexChanged.connect(self._fill)
        form.addRow("Cursor", self.which)
        grid = QtWidgets.QGridLayout()
        self.radios, self.edits, self.modes = {}, {}, {}
        ntag = len(view.abf.tagComments)
        self.xu, self.xk = view.xunit()
        for row, (kind, text) in enumerate(zip(self.KINDS, (f"时间 ({self.xu})", "样点号", "Tag 编号"))):
            r = QtWidgets.QRadioButton(text)
            e = QtWidgets.QLineEdit()
            e.setValidator(QtGui.QDoubleValidator() if kind == "time" else QtGui.QIntValidator())
            e.textEdited.connect(lambda *_, r=r: r.setChecked(True))
            m = QtWidgets.QComboBox()
            m.addItems(["绝对", "相对"])
            m.currentIndexChanged.connect(lambda i, kind=kind: self._mode_changed(kind, i))
            if kind == "tag" and not ntag:
                for wdg in (r, e, m):
                    wdg.setEnabled(False)
            grid.addWidget(r, row, 0)
            grid.addWidget(e, row, 1)
            grid.addWidget(m, row, 2)
            self.radios[kind], self.edits[kind], self.modes[kind] = r, e, m
        self.radios["time"].setChecked(True)
        box = QtWidgets.QGroupBox("移动到 (Move To)")
        box.setLayout(grid)
        form.addRow(box)
        self.keep = QtWidgets.QCheckBox("保持在视野内 (Keep cursor in view)")
        self.keep.setChecked(True)
        form.addRow(self.keep)
        hint = QtWidgets.QLabel("相对移动之后可以按 F4 重复、⇧F4 反方向；样点号从这条 sweep 的开头算（从 0 开始）")
        hint.setStyleSheet("color: #777; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)
        _button_box(self, form)
        self._fill()

    def cursor(self):
        return self.which.currentIndex() + 1

    def _fill(self):
        v, k = self.view, self.cursor()
        x = v.cursor_pos.get(k)
        x = x if x is not None else sum(v.plots[0].vb.viewRange()[0]) / 2
        for kind in self.KINDS:
            self.modes[kind].blockSignals(True)
            self.modes[kind].setCurrentIndex(0)
            self.modes[kind].blockSignals(False)
        self.edits["time"].setText(f"{x * self.xk:.6g}")
        self.edits["sample"].setText(str(int(round(x * v.data.fs))))
        self.edits["tag"].setText(str(v._cursor_tag.get(k, 0) + 1))

    def _mode_changed(self, kind, i):
        self.radios[kind].setChecked(True)
        if i == 1:
            self.edits[kind].setText("1" if kind == "tag" else "0")
        else:
            self._fill()

    def move(self):
        kind = next(k for k, r in self.radios.items() if r.isChecked())
        try:
            amount = float(self.edits[kind].text())
        except ValueError:
            return None
        if kind == "time":
            amount /= self.xk  # 内部用秒
        return self.cursor(), kind, self.modes[kind].currentIndex() == 1, amount, self.keep.isChecked()


class ListPickDialog(QtWidgets.QDialog):
    """通用的"从表里挑一行 / 几行"对话框（转到 cursor、转到 tag）。"""

    def __init__(self, title, headers, rows, multi=False, copy=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 360)
        lay = QtWidgets.QVBoxLayout(self)
        t = self.table = QtWidgets.QTableWidget(len(rows), len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        t.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection if multi
                           else QtWidgets.QAbstractItemView.SingleSelection)
        for i, row in enumerate(rows):
            for j, val in enumerate(row):
                t.setItem(i, j, QtWidgets.QTableWidgetItem(str(val)))
        t.horizontalHeader().setStretchLastSection(True)
        t.resizeColumnsToContents()
        t.itemDoubleClicked.connect(lambda *_: self.accept())
        if rows:
            t.selectRow(0)
        lay.addWidget(t)
        if copy:
            b = QtWidgets.QPushButton("复制到剪贴板")
            b.setAutoDefault(False)
            b.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(
                "\t".join(headers) + "\n" + "\n".join("\t".join(map(str, r)) for r in rows)))
            lay.addWidget(b)
        _button_box(self, lay)

    def rows(self):
        return sorted({ix.row() for ix in self.table.selectionModel().selectedRows()})


class StatsDialog(QtWidgets.QDialog):
    """Clampfit 的 Analyze ▸ Statistics（简化版）：选区间、基线、峰的方向、通道和 sweep。"""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.setWindowTitle("统计 (Statistics)")
        form = QtWidgets.QFormLayout(self)
        placed = {k for k, v in view.cursor_pos.items() if v is not None}
        self.region = QtWidgets.QComboBox()
        self.region.addItems(["Cursor 1–2", "Cursor 3–4", "当前视野"])
        self.region.setCurrentIndex(0 if {1, 2} <= placed else 1 if {3, 4} <= placed else 2)
        if view._last_pair == (3, 4) and {3, 4} <= placed:
            self.region.setCurrentIndex(1)
        form.addRow("统计区间", self.region)
        self.base = QtWidgets.QComboBox()
        self.base.addItems(["不减基线", "Cursor 3–4 平均", "Cursor 1–2 平均", "固定值"])
        if {3, 4} <= placed and self.region.currentIndex() == 0:
            self.base.setCurrentIndex(1)
        self.base_val = QtWidgets.QLineEdit("0")
        self.base_val.setValidator(QtGui.QDoubleValidator())
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.base, 1)
        row.addWidget(self.base_val)
        form.addRow("基线", row)
        self.pol = QtWidgets.QComboBox()
        self.pol.addItems(["正向峰（最大值）", "负向峰（最小值）", "绝对值最大"])
        form.addRow("峰的方向", self.pol)
        self.chans = QtWidgets.QComboBox()
        self.chans.addItems([f"当前通道（{view.names[view.active_ch]}）", "全部显示的通道"])
        form.addRow("通道", self.chans)
        self.sweeps = QtWidgets.QComboBox()
        if view.continuous:
            self.sweeps.addItems(["整段（拼接 / 连续显示）"])
        else:
            self.sweeps.addItems(["当前 sweep", f"显示中的 sweep（{len(view.shown_sweeps())} 条）",
                                  f"全部 sweep（{view.data.sweep_count} 条）"])
            self.sweeps.setCurrentIndex(1 if len(view.shown_sweeps()) > 1 else 0)
        form.addRow("Sweep", self.sweeps)
        _button_box(self, form)

    def options(self):
        return dict(region=self.region.currentIndex(), base=self.base.currentIndex(),
                    base_val=float(self.base_val.text() or 0), pol=("pos", "neg", "abs")[self.pol.currentIndex()],
                    all_ch=self.chans.currentIndex() == 1, sweeps=self.sweeps.currentIndex())


class ResultsWindow(QtWidgets.QWidget):
    """结果窗口（Clampfit 的 Results 窗口）：分页（统计、拟合…），每次分析往后追加；复制、存 CSV、清空。"""

    def __init__(self, parent=None):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle("结果 (Results)")
        self.resize(1100, 380)
        lay = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setTabPosition(QtWidgets.QTabWidget.South)  # Clampfit 的结果表页签在下面
        lay.addWidget(self.tabs)
        self.sheets = {}  # 名字 -> (table, columns)
        row = QtWidgets.QHBoxLayout()
        for text, fn in (("复制全部", self.copy_all), ("复制选中行", self.copy_selected), ("存成 CSV…", self.save_csv),
                         ("清空这一页", lambda: self.table.setRowCount(0) if self.table else None)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda *_, fn=fn: fn())
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        QtGui.QShortcut(QtGui.QKeySequence.Copy, self, self.copy_selected)

    @property
    def table(self):
        return self.tabs.currentWidget()

    def _columns(self):
        for t, cols in self.sheets.values():
            if t is self.table:
                return cols
        return []

    def add_rows(self, rows, sheet="统计", columns=STAT_COLUMNS, replace=0):
        """replace > 0：先删掉这一页最后 replace 行（Write Cursors 覆盖上一次写的那几行）。"""
        if sheet not in self.sheets:
            t = QtWidgets.QTableWidget(0, len(columns))
            t.setHorizontalHeaderLabels(columns)
            t.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
            t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
            t.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
            self.sheets[sheet] = (t, list(columns))
            self.tabs.addTab(t, sheet)
        t = self.sheets[sheet][0]
        self.tabs.setCurrentWidget(t)
        for _ in range(min(replace, t.rowCount())):
            t.removeRow(t.rowCount() - 1)
        for r in rows:
            i = t.rowCount()
            t.insertRow(i)
            for j, v in enumerate(r):
                it = QtWidgets.QTableWidgetItem(v if isinstance(v, str) else fmt(v, 6) if isinstance(v, float) else str(v))
                if not isinstance(v, str):
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                t.setItem(i, j, it)
        t.resizeColumnsToContents()
        t.scrollToBottom()

    def _text(self, rows, sep="\t"):
        cols, t = self._columns(), self.table
        out = [sep.join(cols)]
        for i in rows:
            out.append(sep.join(t.item(i, j).text() if t.item(i, j) else "" for j in range(len(cols))))
        return "\n".join(out)

    def copy_all(self):
        if self.table:
            QtWidgets.QApplication.clipboard().setText(self._text(range(self.table.rowCount())))

    def copy_selected(self):
        if not self.table:
            return
        rows = sorted({ix.row() for ix in self.table.selectionModel().selectedRows()}) or range(self.table.rowCount())
        QtWidgets.QApplication.clipboard().setText(self._text(rows))

    def save_csv(self):
        if not self.table:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "存成 CSV", "results.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(self._text(range(self.table.rowCount()), sep=",").replace("—", ""))


class QuickIVDialog(QtWidgets.QDialog):
    """Clampfit 的 Quick Graph ▸ I-V：每条 sweep 一个点，Y = 信号在 cursor 之间的峰值 / 平均…，
    X = 命令波形在 cursor 之间的平均（或 sweep 编号）。"""

    Y_KINDS = (("峰值（绝对值最大）", "abs"), ("正向峰", "pos"), ("负向峰", "neg"), ("平均", "mean"),
               ("最大值", "max"), ("最小值", "min"))

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quick I-V (Quick Graph)")
        form = QtWidgets.QFormLayout(self)
        self.chan = QtWidgets.QComboBox()
        self.chan.addItems([view._axis_text(ch) for ch in range(view.data.nch)])
        self.chan.setCurrentIndex(view.active_ch)
        form.addRow("Y 信号", self.chan)
        self.ykind = QtWidgets.QComboBox()
        self.ykind.addItems([t for t, _ in self.Y_KINDS])
        form.addRow("Y 取值", self.ykind)
        self.yreg = QtWidgets.QComboBox()
        self.yreg.addItems(["Cursor 1–2", "Cursor 3–4"])
        form.addRow("Y 区间", self.yreg)
        self.base = QtWidgets.QComboBox()
        self.base.addItems(["不减基线", "减 Cursor 3–4 平均", "减 Cursor 1–2 平均"])
        form.addRow("基线", self.base)
        self.xkind = QtWidgets.QComboBox()
        units = view.abf.dacUnits or [""]
        self.xkind.addItems([f"命令波形 DAC {i}（{units[i] if i < len(units) else ''}）在 X 区间的平均"
                             for i in range(view.data.nch)] + ["Sweep 编号"])
        form.addRow("X 取值", self.xkind)
        self.xreg = QtWidgets.QComboBox()
        self.xreg.addItems(["Cursor 1–2", "Cursor 3–4"])
        form.addRow("X 区间", self.xreg)
        self.sweeps = QtWidgets.QComboBox()
        self.sweeps.addItems([f"显示中的 sweep（{len(view.shown_sweeps())} 条）", f"全部 sweep（{view.data.sweep_count} 条）"])
        form.addRow("Sweep", self.sweeps)
        _button_box(self, form)

    def options(self):
        return dict(ch=self.chan.currentIndex(), ykind=self.Y_KINDS[self.ykind.currentIndex()][1],
                    yreg=self.yreg.currentIndex(), base=self.base.currentIndex(),
                    xdac=None if self.xkind.currentIndex() == self.xkind.count() - 1 else self.xkind.currentIndex(),
                    xreg=self.xreg.currentIndex(), all_sweeps=self.sweeps.currentIndex() == 1)


class GraphWindow(QtWidgets.QWidget):
    """简单的图表窗口（Clampfit 的 Graph 窗口）：可以复制数据 / 存 CSV / 导出图片。
    style: "points" 点 + 连线（I-V），"line" 折线（功率谱），"hist" 直方图（x 是 len(y)+1 个边界）。"""

    def __init__(self, title, xlabel, ylabel, x, y, labels=None, parent=None, style="points", logx=False,
                 logy=False, label_name="Sweep"):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle(title)
        self.resize(640, 520)
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        self.style = style
        self.data = (xlabel, ylabel, x, y, list(labels) if labels is not None else None, label_name)
        lay = QtWidgets.QVBoxLayout(self)
        w = self.plot = pg.PlotWidget()
        w.setBackground("w")
        p = w.getPlotItem()
        p.showGrid(x=True, y=True, alpha=0.2)
        p.setLabel("bottom", xlabel)
        p.setLabel("left", ylabel)
        p.setLogMode(x=logx, y=logy)
        if style == "points":
            p.addLine(x=0, pen=pg.mkPen("#999999"))
            p.addLine(y=0, pen=pg.mkPen("#999999"))
            p.plot(x, y, pen=pg.mkPen("#000000", width=1.5), symbol="s", symbolSize=7,
                   symbolBrush=SEL_COLOR, symbolPen=pg.mkPen("#000000"))
        elif style == "hist":
            p.plot(x, y, stepMode="center", fillLevel=0, pen=pg.mkPen("#000000", width=1),
                   brush=pg.mkBrush(224, 0, 0, 90))
        else:
            p.plot(x, y, pen=pg.mkPen("#000000", width=1.2))
        lay.addWidget(w)
        row = QtWidgets.QHBoxLayout()
        for text, fn in (("复制数据", self.copy), ("存成 CSV…", self.save_csv), ("导出图片…", self.export)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda *_, fn=fn: fn())
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

    def _text(self, sep="\t"):
        xl, yl, x, y, lab, ln = self.data
        if self.style == "hist":
            head = [f"{xl} 下界", f"{xl} 上界", yl]
            rows = [[f"{x[i]:.6g}", f"{x[i + 1]:.6g}", f"{y[i]:.6g}"] for i in range(len(y))]
        else:
            head = ([ln] if lab is not None else []) + [xl, yl]
            rows = [([str(lab[i])] if lab is not None else []) + [f"{x[i]:.6g}", f"{y[i]:.6g}"] for i in range(len(y))]
        return "\n".join(sep.join(r) for r in [head] + rows)

    def copy(self):
        QtWidgets.QApplication.clipboard().setText(self._text())

    def save_csv(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "存成 CSV", "graph.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(self._text(","))

    def export(self):
        scene = self.plot.scene()
        scene.contextMenuItem = self.plot.getPlotItem().vb
        scene.showExportDialog()


class FormDialog(QtWidgets.QDialog):
    """小表单：fields = [(key, label, widget)]，values() 取回 {key: 值}。"""

    def __init__(self, title, fields, note="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        form = QtWidgets.QFormLayout(self)
        self.fields = {}
        for key, label, wdg in fields:
            form.addRow(label, wdg)
            self.fields[key] = wdg
        if note:
            lab = QtWidgets.QLabel(note)
            lab.setWordWrap(True)
            lab.setStyleSheet("color: #777; font-size: 11px;")
            form.addRow(lab)
        _button_box(self, form)

    def values(self):
        out = {}
        for k, w in self.fields.items():
            if isinstance(w, QtWidgets.QComboBox):
                out[k] = w.currentIndex()
            elif isinstance(w, QtWidgets.QAbstractSpinBox):
                out[k] = w.value()
            elif isinstance(w, QtWidgets.QCheckBox):
                out[k] = w.isChecked()
            else:
                try:
                    out[k] = float(w.text())
                except ValueError:
                    out[k] = None
        return out


def _combo(items, index=0):
    c = QtWidgets.QComboBox()
    c.addItems(items)
    c.setCurrentIndex(index)
    return c


def _num(value, lo=-1e12, hi=1e12):
    e = QtWidgets.QLineEdit(f"{value:g}")
    e.setValidator(QtGui.QDoubleValidator(lo, hi, 9))
    return e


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
    show_panel_default = True  # 主窗口按设置改（默认隐藏右侧面板）
    status = QtCore.Signal(str, int)
    info = QtCore.Signal(str)  # 状态栏右下角：sweep / 通道信息（Clampfit 也放在右下角）
    prefs_changed = QtCore.Signal()  # 配色 / 网格 / 数值框等显示偏好变了，主窗口记下来给新文件用

    def __init__(self, data: AbfData, state=None, parent=None):
        super().__init__(parent)
        self.data = data
        self.abf = data.abf
        st = state or {}
        self.sweep = 0
        self.continuous = data.sweep_count <= 1 or (st.get("continuous", False) and data.sweep_count > 1)
        # 连续显示的两种（Clampfit 的 View > Data Display）：True = Continuous，按真实时间排、sweep 之间留空；
        # False = Concatenated，sweep 首尾相接。sweep 之间本来就没有空档的文件两种一样
        self.cont_real = st.get("cont_real", True)
        # 同 Clampfit：episodic 文件一打开就叠加显示全部 sweep（当前 sweep 红、其余黑）
        self.overlay = st.get("overlay", True) and data.sweep_count > 1
        self.show_cmd = st.get("show_cmd", False)
        self.cursors_on = st.get("cursors_on", True)
        self.rect_mode = st.get("rect_mode", False)
        self.y_follow = st.get("y_follow", False)
        self.show_overview = st.get("show_overview", True)
        self.cursor_pos = dict(st.get("cursor_pos", {}))
        n = data.sweep_count
        sel = st.get("sweep_sel")
        # Select Sweeps 选中的 sweep；overlay_all = 叠加时无视选择、显示全部（Enter 在三者之间切换）
        self.sweep_sel = np.array(sel, dtype=bool) if sel is not None and len(sel) == n else np.ones(n, dtype=bool)
        if not self.sweep_sel.any():
            self.sweep_sel[:] = True
        self.overlay_all = st.get("overlay_all", True)
        self.active_ch = int(np.clip(st.get("active_ch", 0), 0, data.nch - 1))
        self.dist = {int(k): float(v) for k, v in (st.get("dist") or {}).items() if 0 <= int(k) < data.nch}
        self.cursor_boxes = st.get("cursor_boxes", True)
        self.color_mode = st.get("color_mode", "clampfit")
        self.show_grid = st.get("show_grid", False)
        self.active_cursor = None   # 有焦点的 cursor：方向键移动它
        self._last_move = None      # F4 重复的相对移动 (cursor, kind, amount)
        self._cursor_tag = {}       # cursor -> 上次移到的 tag
        self._pen_key = None
        self.show_average = False
        self.fits = {}  # (通道, sweep 或 None) -> (t, 拟合曲线)
        self.events = {}  # (通道, sweep 或 None) -> (峰值时间, 峰值)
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
        self._seps = []   # 各绘图区里的 sweep 分隔线（拼接显示）
        self._action_depth = 0
        self._settle_timer = QtCore.QTimer(self, singleShot=True, interval=400)
        self._settle_timer.timeout.connect(self._settle_view)
        self.names = [("".join(c for c in str(n) if c.isprintable()).strip() or f"IN {i}")
                      for i, n in enumerate(self.abf.adcNames)]
        self.disp = {}  # ch -> (x, y) 当前 sweep 显示数组
        self.disp_overlay = {}

        self._redraw_timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._redraw_timer.timeout.connect(self._redraw_curves)
        self._approx_timer = QtCore.QTimer(self, singleShot=True, interval=300)
        self._approx_timer.timeout.connect(self._redraw_curves)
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
        return dict(continuous=self.continuous, cont_real=self.cont_real, overlay=self.overlay, show_cmd=self.show_cmd,
                    cursors_on=self.cursors_on, rect_mode=self.rect_mode, cursor_pos=dict(self.cursor_pos),
                    y_follow=self.y_follow, show_overview=self.show_overview,
                    sweep_sel=self.sweep_sel.tolist(), overlay_all=self.overlay_all, active_ch=self.active_ch,
                    dist=dict(self.dist), cursor_boxes=self.cursor_boxes, color_mode=self.color_mode,
                    show_grid=self.show_grid,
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
        vb.left_clicked = self._data_click
        vb.double_clicked = lambda vb: self.window_properties()
        w = pg.PlotWidget(viewBox=vb, axisItems=axes)
        w.setBackground("w")
        p = w.getPlotItem()
        p.showGrid(x=self.show_grid, y=self.show_grid, alpha=0.15)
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
        w.scene().sigMouseClicked.connect(lambda ev, p=p: self._plot_clicked(p))
        sep = VLines(pg.mkPen("#7a7a7a", width=1, style=QtCore.Qt.DashLine))
        sep.setZValue(4)
        p.addItem(sep, ignoreBounds=True)
        self._seps.append(sep)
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
        self.plot_widgets, self.plots, self.curves, self.ov_curves, self.avg_curves = [], [], [], [], []
        self.fit_curves, self.event_marks = [], []
        for ch in range(d.nch):
            w, p = self._make_plot()
            ov = pg.PlotCurveItem(pen=pg.mkPen((150, 150, 150, 110), width=1))
            p.addItem(ov)
            c = pg.PlotCurveItem(pen=pg.mkPen(TRACE_COLORS[ch % 6], width=1))
            c.setZValue(10)
            p.addItem(c)
            avg = pg.PlotCurveItem(pen=pg.mkPen("#0a9d3c", width=2))
            avg.setZValue(12)
            p.addItem(avg)
            self.avg_curves.append(avg)
            fc = pg.PlotCurveItem(pen=pg.mkPen("#1f6fe0", width=2))
            fc.setZValue(13)
            p.addItem(fc)
            self.fit_curves.append(fc)
            em = pg.ScatterPlotItem(symbol="t", size=9, brush=pg.mkBrush("#1f6fe0"), pen=pg.mkPen("#0b3d91"))
            em.setZValue(14)
            p.addItem(em)
            self.event_marks.append(em)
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
        self.plot_area = QtWidgets.QWidget()
        pl = QtWidgets.QVBoxLayout(self.plot_area)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        pl.addWidget(self._build_cursor_bar())
        pl.addWidget(self.plot_split, 1)
        ll.addWidget(self.plot_area, 1)
        ll.addWidget(self._build_overview())
        hsplit.addWidget(left)

        self.plots[0].vb.sigXRangeChanged.connect(lambda *_: (self._schedule(), self._sync_overview_region()))
        self.plots[0].vb.sigResized.connect(lambda *_: self._schedule())
        self.plots[0].vb.sigRangeChanged.connect(lambda *_: (self._update_delta_labels(), self._sync_range_fields()))
        for p in self.plots[1:]:
            p.vb.sigRangeChanged.connect(lambda *_: self._sync_range_fields())

        self.panel = self._build_panel()
        self.panel.setVisible(FileView.show_panel_default)
        hsplit.addWidget(self.panel)
        hsplit.setStretchFactor(0, 1)
        hsplit.setStretchFactor(1, 0)
        hsplit.setSizes([1000, 370])
        self._update_x_axes()
        self._update_signal_bars()

    def _build_cursor_bar(self):
        box = self.bar_box = CursorBarBox()
        box.menu_requested = lambda pos: self._cursor_menu(self.active_cursor, pos)
        box.double_clicked = lambda: self.cursor_properties(self.active_cursor)
        w = pg.PlotWidget(viewBox=box)
        w.setBackground(CURSOR_BAR_BG)
        w.setFixedHeight(22)
        w.setFocusPolicy(QtCore.Qt.NoFocus)
        w.setToolTip("Cursor 条：拖三角手柄移动 cursor，单击选中（编号变红后可用方向键微调），\n"
                     "双击 = cursor 属性，右键 = cursor 菜单")
        p = self.bar_plot = w.getPlotItem()
        p.hideButtons()
        p.setMenuEnabled(False)
        p.hideAxis("bottom")
        ax = p.getAxis("left")
        ax.setWidth(AXIS_WIDTH)
        ax.setStyle(showValues=False, tickLength=0)
        ax.setPen(pg.mkPen(CURSOR_BAR_BG))
        p.layout.setContentsMargins(0, 0, 0, 0)
        box.setYRange(0, 1, padding=0)
        p.setXLink(self.plots[0])
        self.bar_widget = w
        return w

    def _axis_text(self, ch):
        return f"{self.names[ch]} ({self.abf.adcUnits[ch]})"

    def _update_signal_bars(self):
        """当前通道的信号栏变深（Clampfit 习惯），其余浅灰。"""
        vis = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
        for ch, p in enumerate(self.plots):
            ax = p.getAxis("left")
            active = ch == self.active_ch and len(vis) > 1
            if self.color_mode == "clampfit":
                color = "#ffffff" if active else "#000000"
            else:
                color = "#ffffff" if active else TRACE_COLORS[ch % 6]
            ax.setLabel(self._axis_text(ch), color=color)
            ax.set_bar(BAR_COLORS[1] if active else BAR_COLORS[0])
        ax = self.cmd_plot.getAxis("left")
        ax.set_bar(BAR_COLORS[0])

    def _build_toolbar(self):
        """分析窗口工具栏：和 Clampfit 一样只放图标，鼠标停上去看说明。"""
        tb = QtWidgets.QToolBar()
        tb.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        tb.setIconSize(QtCore.QSize(18, 18))
        tb.setFocusPolicy(QtCore.Qt.NoFocus)
        tb.setStyleSheet("QToolBar { border: none; border-bottom: 1px solid #c8c8c8; spacing: 1px; padding: 1px 4px;"
                         " background: #ececec; } QToolButton { padding: 2px; }"
                         " QToolButton:checked { background: #c9d6ea; border: 1px solid #8aa4c8; border-radius: 3px; }")

        def act(icon, tip, fn, checked=None):
            a = QtGui.QAction(make_icon(icon), tip.split("：")[0].split("（")[0], self)
            a.setToolTip(tip)
            a.setStatusTip(tip)
            if checked is None:
                a.triggered.connect(lambda *_: fn())
            else:
                a.setCheckable(True)
                a.setChecked(checked)
                a.toggled.connect(fn)
            tb.addAction(a)
            return a

        multi = self.data.sweep_count > 1
        act("props", "窗口属性：颜色、网格、坐标范围…（双击绘图区）", self.window_properties)
        tb.addSeparator()
        self.act_undo = act("undo", "上一视图：撤销缩放 / 平移（⌘Z）", self.undo_view)
        self.act_redo = act("redo", "重做视图（⇧⌘Z）", self.redo_view)
        tb.addSeparator()
        act("fit_y", "Auto Scale All Y Axes：全部 Y 自动，可见数据占 90%（Y）", self.fit_y)
        act("full_scale", "Full Scale All Axes：X 全程 + Y 采集满量程（⇧A）", self.full_scale_all)
        act("fit_x", "Full Scale X Axis：X 轴显示整个 sweep / 整个文件（X）", self.fit_x)
        act("auto_all", "全局适配：X 全程 + 全部 Y 自动（A）", self.auto_all)
        act("between", "Zoom Between Cursors：X 缩放到最近用过的一对 cursor 之间（B）", self.zoom_between_cursors)
        tb.addSeparator()
        act("x_in", "X 放大 ×2，左端不动（↑）", lambda: self.zoom_x(0.5))
        act("x_out", "X 缩小 ×2，左端不动（↓）", lambda: self.zoom_x(2.0))
        act("y_in", "当前通道 Y 放大 ×2，以中间为准（⇧↑）", lambda: self.zoom_y(0.5))
        act("y_out", "当前通道 Y 缩小 ×2，以中间为准（⇧↓）", lambda: self.zoom_y(2.0))
        tb.addSeparator()
        for icon, tip, fn in (("prev", "上一个 sweep（,）", lambda: self.step(-1)),
                              ("next", "下一个 sweep（.）", lambda: self.step(+1)),
                              ("sweep_list", "Toggle Sweep List：只看当前 / 选中的 / 全部 sweep（Enter）", self.toggle_sweep_list),
                              ("select", "Select Sweeps：选择要显示的 sweep…", self.select_sweeps),
                              ("hide", "Hide Sweep：隐藏当前 sweep（⌫）", self.hide_sweep),
                              ("distribute", "Distribute Traces：叠加的 sweep 上下错开…", self.distribute_dialog)):
            act(icon, tip, fn).setEnabled(multi)
        tb.addSeparator()
        for icon, tip, k in (("sig_prev", "上一个通道（⇧PgUp）", -1), ("sig_next", "下一个通道（⇧PgDn）", +1)):
            act(icon, tip, lambda k=k: self.cycle_signal(k)).setEnabled(self.data.nch > 1)
        tb.addSeparator()
        self.act_boxes = act("boxes", "Cursor 数值框：在 cursor 旁边显示时间、样点号和数值", self.set_cursor_boxes,
                             self.cursor_boxes)
        act("bring", "Bring Cursors：把 cursor 拉到视野内（⇧ + 单击绘图区）", self.bring_cursors)
        tb.addSeparator()
        act("stats", "Statistics：cursor 之间的统计（峰值、面积、上升时间…）（⌘⇧T）", self.statistics)
        act("fit", "Fit：在 cursor 之间拟合单 / 双指数或直线（⌘⇧F）", self.fit_dialog)
        self.act_average = act("average", "Average Traces：叠加显示的 sweep 的平均（绿色）", self._set_average, False)
        self.act_average.setEnabled(multi)
        tb.addSeparator()
        self.act_follow = act("follow", "Y 跟随：翻 sweep / 平移 / 缩放 X 时自动适配 Y（F）", self._set_y_follow, self.y_follow)
        self.act_rect = act("rect", "框选缩放：绘图区里左键拖动 = 框选缩放，否则平移（Z）", self._set_rect, self.rect_mode)
        self.act_overview = act("overview", "缩略图：显示 / 隐藏底部缩略图拉条（V）", self._set_overview, self.show_overview)
        act("panel", "信息面板：显示 / 隐藏右侧面板（P）",
            lambda: self.window().toggle_panel() if hasattr(self.window(), "toggle_panel") else None)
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
        ax.setLabel("缩略图", color="#555555")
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
        self.cb_cont = QtWidgets.QCheckBox("连续显示 (T)")
        self.cb_overlay = QtWidgets.QCheckBox("叠加多条 sweep (O / Enter)")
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
        self.sweep_info = QtWidgets.QLabel()
        self.sweep_info.setStyleSheet("color: #555; font-size: 11px;")
        self.sweep_info.setWordWrap(True)
        gl.addWidget(self.sweep_info, 4, 0, 1, 2)
        row = QtWidgets.QHBoxLayout()
        for text, fn in (("选择 sweep…", self.select_sweeps), ("隐藏当前 ⌫", self.hide_sweep),
                         ("显示全部", self.show_all_sweeps)):
            b = QtWidgets.QPushButton(text)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.setEnabled(d.sweep_count > 1)
            b.clicked.connect(lambda *_, fn=fn: fn())
            row.addWidget(b)
        gl.addLayout(row, 5, 0, 1, 2)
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
        self.x_unit_label = QtWidgets.QLabel(f"X ({self.xunit()[0]})")
        rl.addWidget(self.x_unit_label, 0, 0)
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
            sw = d.tag_pos[i][0] + 1 if d.sweep_count > 1 else None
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
        u, k = self.xunit()
        if hasattr(self, "x_unit_label"):
            self.x_unit_label.setText(f"X ({u})")
            self._sync_range_fields()
        for p in allp:
            ax = p.getAxis("bottom")
            ax.set_buttons_visible(p is last)
            ax.setScale(k)  # 数据坐标一直是秒，只是刻度按 ms 显示
            if p is last:
                ax.setStyle(showValues=True)
                ax.setHeight(None)
                ax.setLabel(f"Time ({u})" + (f"  [{self.display_mode_name()}]" if self.continuous and self.data.sweep_count > 1 else ""))
            else:
                ax.setStyle(showValues=False)
                ax.setLabel("")
                ax.setHeight(6)

    def xunit(self):
        """X 显示单位（同 Clampfit）：sweep 显示、sweep 不超过 20 s 时用 ms，连续 / 拼接或长 sweep 用 s。
        内部坐标一直是秒。返回 (单位, 秒→单位的倍数)。"""
        if not self.continuous and self.data.max_sweep_len / self.data.fs <= 20:
            return "ms", 1000.0
        return "s", 1.0

    def _channel_visibility(self):
        for w, cb in zip(self.plot_widgets, self.ch_checks):
            w.setVisible(cb.isChecked())
        if not self.ch_checks[self.active_ch].isChecked():
            vis = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
            if vis:
                self.active_ch = vis[0]
        self._update_signal_bars()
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
            xs = self._sweep_x()
            return 0.0, float(xs[-1] + d.sweep_lens[-1] / d.fs)
        return 0.0, d.sweep_lens[self.sweep] / d.fs

    def display_mode(self):
        """'sweeps' / 'continuous'（按真实时间，留空档）/ 'concat'（首尾相接）。"""
        if not self.continuous:
            return "sweeps"
        return "continuous" if self.cont_real or self.data.sweep_count <= 1 else "concat"

    def display_mode_name(self):
        return {"sweeps": "Sweep", "continuous": "连续", "concat": "拼接"}[self.display_mode()]

    def _real_time(self):
        """连续显示、按真实时间排，而且 sweep 之间确实有空档（没有空档时和拼接一样，走简单的路）。"""
        return self.continuous and self.cont_real and self.data.has_gaps

    def _sweep_x(self):
        """连续显示时各 sweep 开头的横坐标（秒）。"""
        d = self.data
        return d.sweep_times if self._real_time() else d.sweep_starts / d.fs

    def _t2i(self, t):
        """连续显示：横坐标 → 全文件样点号。落在 sweep 之间的空档里时取前一条 sweep 的最后一点。"""
        d = self.data
        xs = self._sweep_x()
        k = int(np.clip(np.searchsorted(xs, t, "right") - 1, 0, d.sweep_count - 1))
        return int(d.sweep_starts[k] + np.clip(round((t - xs[k]) * d.fs), 0, d.sweep_lens[k] - 1))

    def _i2t(self, i):
        """连续显示：全文件样点号（可以是数组）→ 横坐标。"""
        d = self.data
        i = np.asarray(i)
        k = np.clip(np.searchsorted(d.sweep_starts, i, "right") - 1, 0, d.sweep_count - 1)
        return self._sweep_x()[k] + (i - d.sweep_starts[k]) / d.fs

    def _t_index(self, t, s0, n):
        """横坐标 t → 样点号（绝对）。sweep 显示时 t 是 sweep [s0, s0+n) 里的时间；连续显示按 _t2i 换算。"""
        if self.continuous:
            return self._t2i(t)
        return s0 + int(np.clip(round(t * self.data.fs), 0, n - 1))

    def _index_t(self, i, s0):
        """样点号（绝对，可以是数组）→ 横坐标，_t_index 的反过程。"""
        if self.continuous:
            return self._i2t(i)
        return (np.asarray(i) - s0) / self.data.fs

    def _cont_envelope(self, ch, xa, xb, width, block=False):
        """连续显示的显示数组。按真实时间排时每条可见的 sweep 各取一段，中间用 NaN 断开（空档不连线）。"""
        d = self.data
        if not self._real_time():
            r = d.envelope(ch, 0, d.npts, 0.0, xa, xb, width, block=block)
            return r, d.approx
        xs, lens = d.sweep_times, d.sweep_lens / d.fs
        vis = np.flatnonzero((xs <= xb) & (xs + lens >= xa))
        px = width / max(xb - xa, 1e-12)
        X, Y, approx = [], [], False
        for k in vis:
            w = max(int(lens[k] * px), 1)
            r = d.envelope(ch, int(d.sweep_starts[k]), int(d.sweep_lens[k]), float(xs[k]), xa, xb, w, block=block)
            approx = approx or d.approx
            if r is not None:
                X += [r[0], [np.nan]]
                Y += [r[1], [np.nan]]
        if not X:
            return None, approx
        return (np.concatenate(X), np.concatenate(Y).astype(np.float32)), approx

    def shown_sweeps(self):
        """正在显示的 sweep（Clampfit 的 Toggle Sweep List：只看当前 / Select Sweeps 选中的 / 全部）。"""
        if self.continuous or not self.overlay:
            return [self.sweep]
        if self.overlay_all:
            return list(range(self.data.sweep_count))
        return [int(s) for s in np.flatnonzero(self.sweep_sel)]

    def _nav_sweeps(self):
        """, / . 能走到的 sweep：叠加全部时是全部，否则是选中的那些。"""
        if self.overlay and self.overlay_all:
            return np.arange(self.data.sweep_count)
        return np.flatnonzero(self.sweep_sel)

    def _multi(self):
        return not self.continuous and len(self.shown_sweeps()) > 1

    def _offsets(self, ch, shown):
        """Distribute Traces：第 i 条显示的 sweep 往下错开 i × 间距（第一条在最上面）。"""
        dd = self.dist.get(ch)
        if not dd or len(shown) < 2 or self.continuous:
            return {}
        return {s: -i * dd for i, s in enumerate(shown)}

    def _index_at(self, t):
        s0, n, xoff = self._segments()[0]
        return self._t_index(t - xoff, s0, n)

    # ------------------------------------------------------------ 绘制
    def _schedule(self):
        if not self._redraw_timer.isActive():
            self._redraw_timer.start()

    def _content_changed(self):
        """sweep / 模式变化：重画曲线、tag、标题、读数。"""
        d = self.data
        seps = self._sweep_x()[1:] if self.continuous and d.sweep_count > 1 and not self._real_time() else []
        for sep in self._seps:
            sep.set_x(seps)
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
        shown = self.shown_sweeps()
        multi = not self.continuous and len(shown) > 1
        self._apply_pens()
        for ch in range(d.nch):
            if not self.ch_checks[ch].isChecked():
                continue
            off = self._offsets(ch, shown) if multi else {}
            if self.continuous:
                r, approx = self._cont_envelope(ch, xa, xb, width)
            else:
                r = d.envelope(ch, s0, n, xoff, xa, xb, width, block=False)
                approx = d.approx
            if approx:  # 大文件刚打开、金字塔还在后台建：先画抽样的样子，过一会儿再画准确的
                self._approx_timer.start()
            if r is None:
                self.curves[ch].setData([], [])
                self.disp[ch] = (np.array([]), np.array([]))
            else:
                if off.get(self.sweep):
                    r = (r[0], r[1] + np.float32(off[self.sweep]))
                self.curves[ch].setData(r[0], r[1], connect="finite" if self._real_time() else "all",
                                        skipFiniteCheck=not self._real_time())
                self.disp[ch] = r
            if multi:
                xs, ys = [], []
                for s in shown:
                    if s == self.sweep:
                        continue
                    rr = d.envelope(ch, int(d.sweep_starts[s]), int(d.sweep_lens[s]), 0.0, xa, xb, width)
                    if rr is not None:
                        xs += [rr[0], [np.nan]]
                        ys += [rr[1] + np.float32(off.get(s, 0.0)), [np.nan]]
                if xs:
                    X, Y = np.concatenate(xs), np.concatenate(ys).astype(np.float32)
                    self.ov_curves[ch].setData(X, Y, connect="finite")
                    self.disp_overlay[ch] = Y
                else:
                    self.ov_curves[ch].setData([], [])
            else:
                self.ov_curves[ch].setData([], [])
                self.disp_overlay.pop(ch, None)
            fx, fy = [], []
            for s in ([None] if self.continuous else shown):
                f = self.fits.get((ch, s))
                if f is not None:
                    fx += [f[0], [np.nan]]
                    fy += [f[1] + np.float32(off.get(s, 0.0)), [np.nan]]
            if fx:
                self.fit_curves[ch].setData(np.concatenate(fx), np.concatenate(fy).astype(np.float32), connect="finite")
            else:
                self.fit_curves[ch].setData([], [])
            ex, ey = [], []
            for s in ([None] if self.continuous else shown):
                e = self.events.get((ch, s))
                if e is not None and len(e[0]):
                    m = (e[0] >= xa) & (e[0] <= xb)
                    ex.append(e[0][m])
                    ey.append(e[1][m] + np.float32(off.get(s, 0.0)))
            if ex and sum(map(len, ex)):
                self.event_marks[ch].setData(np.concatenate(ex), np.concatenate(ey))
            else:
                self.event_marks[ch].setData([], [])
            ac = self.avg_curves[ch]
            if multi and self.show_average:
                r = env_from_array(self.average_trace(ch), 0.0, d.fs, xa, xb, width)
                ac.setData(*(r if r is not None else ([], [])))
            elif ac.getData()[0] is not None and len(ac.getData()[0]):
                ac.setData([], [])

        if self.show_cmd:
            for ch, cc in enumerate(self.cmd_curves):
                xs, ys = [], []
                if self.continuous:
                    L = self._sweep_x()
                    if d.sweep_count <= 2000:
                        for s in range(d.sweep_count):
                            t0 = L[s]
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
        if getattr(self, "_refit_pending", False) and not self._approx_timer.isActive() and not self._hist:
            self._refit_pending = False
            QtCore.QTimer.singleShot(0, self._initial_fit_y)

    def _apply_pens(self):
        """Clampfit 配色：当前 sweep 红、其余黑；连续 / 拼接显示全黑。也可以换成按通道上色。"""
        key = (self.color_mode, self.continuous)
        if key == self._pen_key:
            return
        self._pen_key = key
        for ch, (c, ov) in enumerate(zip(self.curves, self.ov_curves)):
            if self.color_mode == "clampfit":
                c.setPen(pg.mkPen("#000000" if self.continuous else SEL_COLOR, width=1))
                ov.setPen(pg.mkPen(OTHER_PEN, width=1))
            else:
                c.setPen(pg.mkPen(TRACE_COLORS[ch % 6], width=1))
                ov.setPen(pg.mkPen((150, 150, 150, 110), width=1))

    def _update_title(self):
        self.plots[0].setTitle(None)
        self._update_status()

    def info_text(self):
        d = self.data
        name = self.names[self.active_ch]
        if self.continuous:
            t = f"{self.display_mode_name()} {self._x_extent()[1]:.3f} s"
            if d.sweep_count > 1:
                t += f" · {d.sweep_count} 条 sweep"
        else:
            shown = self.shown_sweeps()
            t = f"Sweep {self.sweep + 1} / {d.sweep_count}"
            if len(shown) > 1:
                t += f"（显示 {len(shown)} 条）"
            elif not self.sweep_sel.all():
                t += f"（列表 {int(self.sweep_sel.sum())} 条）"
        if d.nch > 1:
            t += f"   当前通道 {name}"
        return t

    def _update_status(self):
        t = self.info_text()
        if hasattr(self, "sweep_info"):
            self.sweep_info.setText(t)
        self.info.emit(t)

    def _tag_x(self, i):
        d = self.data
        sw, off = d.tag_pos[i]
        if d.sweep_count <= 1:
            return off
        if self._real_time():
            return float(d.sweep_times[sw] + off)
        off = float(np.clip(off, 0.0, d.sweep_lens[sw] / d.fs))  # 拼接 / sweep 显示里空档没有位置，贴到 sweep 边上
        if self.continuous:
            return float(d.sweep_starts[sw] / d.fs + off)
        return off if sw == self.sweep else None

    def _draw_tags(self):
        if not hasattr(self, "tag_marks"):
            self.tag_marks = []
            for j, p in enumerate(self.plots + [self.cmd_plot, self.ov_plot]):
                m = TagMarks(labels=j == 0)
                m.setZValue(5)
                p.addItem(m, ignoreBounds=True)
                self.tag_marks.append(m)
        xs, texts, cur = [], [], None
        for i, c in enumerate(self.abf.tagComments):
            x = self._tag_x(i)
            if x is None:
                continue
            if i == self._current_tag:
                cur = len(xs)
            xs.append(x)
            texts.append(c)
        for m in self.tag_marks:
            m.set_tags(xs, texts, cur)

    # ------------------------------------------------------------ cursor
    def _init_cursors(self):
        lo, hi = self._x_extent()
        if any(v is not None and not (lo <= v <= hi) for v in self.cursor_pos.values()):
            self.cursor_pos = {}
        if not self.cursor_pos:
            w = hi - lo
            self.cursor_pos = {1: lo + 0.3 * w, 2: lo + 0.6 * w, 3: None, 4: None}
        self.cursor_lines = {}
        self.cursor_bar_lines = {}
        self.cursor_boxes_items = {}   # k -> [(ch, InfLineLabel)]：数值框
        for k, (color, style) in CURSOR_STYLE.items():
            self.cursor_lines[k] = []
            self.cursor_boxes_items[k] = []
            x = self.cursor_pos.get(k) or 0.0
            # cursor 条里的三角手柄 + 编号
            bl = pg.InfiniteLine(pos=x, angle=90, movable=True, pen=pg.mkPen(color, width=1),
                                 hoverPen=pg.mkPen(color, width=2), label=str(k),
                                 labelOpts=dict(position=0.45, color="#000000", anchors=[(-0.15, 0.5), (-0.15, 0.5)]))
            bl.addMarker("v", position=0.75, size=11)
            bl.setZValue(20)
            self.bar_plot.addItem(bl, ignoreBounds=True)
            self.cursor_bar_lines[k] = bl
            self.cursor_lines[k].append(bl)
            for p in self.plots + [self.cmd_plot]:
                ch = self.plots.index(p) if p in self.plots else None
                ln = pg.InfiniteLine(
                    pos=x, angle=90, movable=True,
                    pen=pg.mkPen(color, width=1.5, style=style),
                    hoverPen=pg.mkPen(color, width=3, style=style),
                    label="" if ch is not None else None,
                    labelOpts=dict(position=0.97 - 0.09 * (k - 1), color="#000000", movable=True,
                                   fill=(255, 255, 255, 225), border=pg.mkPen(color),
                                   anchors=[(0, 0), (0, 0)]) if ch is not None else None)
                ln.setZValue(20)
                if ch is not None:
                    self.cursor_boxes_items[k].append((ch, ln.label))
                p.addItem(ln, ignoreBounds=True)
                self.cursor_lines[k].append(ln)
            for ln in self.cursor_lines[k]:
                ln.sigPositionChanged.connect(lambda line, k=k: self._cursor_moved(k, line))
                ln.sigClicked.connect(lambda line, ev, k=k: self._cursor_clicked(k, ev))
        self.delta_labels = []
        for pair, color in (((1, 2), CURSOR_STYLE[1][0]), ((3, 4), CURSOR_STYLE[3][0])):
            ti = pg.TextItem("", color=color, anchor=(0.5, 1), fill=pg.mkBrush(255, 255, 255, 225),
                             border=pg.mkPen(color))
            ti.setZValue(30)
            self.plots[0].addItem(ti, ignoreBounds=True)
            self.delta_labels.append((pair, ti))
        self._refresh_cursor_visibility()

    def _refresh_cursor_visibility(self):
        for k, lines in self.cursor_lines.items():
            placed = self.cursor_pos.get(k) is not None
            for ln in lines:
                # cursor 条里的手柄一直在（同 Clampfit：竖线可以隐藏，手柄不隐藏）
                ln.setVisible(placed and (self.cursors_on or ln is self.cursor_bar_lines[k]))
        self._update_cursor_boxes()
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
        if self.active_cursor != k:
            self._set_active_cursor(k)
        if not self.cursors_on:
            self.cursors_on = True
            self._refresh_cursor_visibility()
        self._update_delta_labels()
        self._schedule_readout()

    def _cursor_clicked(self, k, ev):
        if ev.button() == QtCore.Qt.LeftButton:
            ev.accept()
            self._set_active_cursor(k)
            if ev.double():
                self.cursor_properties(k)
        elif ev.button() == QtCore.Qt.RightButton:
            ev.accept()
            self._set_active_cursor(k)
            self._cursor_menu(k, ev.screenPos().toPoint())

    def _set_cursor(self, k, x):
        self.cursor_pos[k] = x
        self._last_pair = (1, 2) if k <= 2 else (3, 4)
        self._syncing = True
        for ln in self.cursor_lines[k]:
            ln.setValue(x)
        self._syncing = False

    def _set_active_cursor(self, k):
        """有焦点的 cursor：编号变红（同 Clampfit），方向键移动它。None = 没有焦点。"""
        self.active_cursor = k
        for kk, bl in self.cursor_bar_lines.items():
            bl.label.setColor(SEL_COLOR if kk == k else "#000000")
            bl.setPen(pg.mkPen(CURSOR_STYLE[kk][0], width=2.5 if kk == k else 1))

    def place_cursor(self, k):
        """把 cursor 放到鼠标所在的时间点（鼠标不在图上就放在视野中间）。"""
        x = self.mouse_x
        x0, x1 = self.plots[0].vb.viewRange()[0]
        if x is None or not x0 <= x <= x1:
            x = (x0 + x1) / 2
        lo, hi = self._x_extent()
        self._set_cursor(k, float(np.clip(x, lo, hi)))
        self.cursors_on = True
        self._set_active_cursor(k)
        self._refresh_cursor_visibility()

    def select_cursor(self, k):
        """Clampfit：按数字键选中 cursor（编号变红），然后方向键移动。
        这个 cursor 还没放、或者不在视野里，就先放到鼠标所在的位置。"""
        x0, x1 = self.plots[0].vb.viewRange()[0]
        pos = self.cursor_pos.get(k)
        if pos is None or not x0 <= pos <= x1:
            self.place_cursor(k)
        else:
            self._set_active_cursor(k)
            if not self.cursors_on:
                self.cursors_on = True
                self._refresh_cursor_visibility()
        self.status.emit(f"Cursor {k}：← → 移 1 像素，⇧← → 移 20 像素，⌘← → 移 1 个样点，Esc 取消选中", 3000)

    def clear_cursor_focus(self):
        self._set_active_cursor(None)

    def arrow(self, k, kind="px"):
        """方向键：有选中的 cursor 就移动它；没有的话 ← → 翻 sweep。"""
        c = self.active_cursor
        if c is None or self.cursor_pos.get(c) is None or not self.cursors_on:
            if kind == "px":
                self.step(k)
            return
        x = self.cursor_pos[c]
        if kind == "sample":
            s0, n, _ = self._segments()[0]
            x = float(self._index_t(self._index_at(x) + k, s0))
        else:
            x += k * (20 if kind == "big" else 1) * self.plots[0].vb.viewPixelSize()[0]
        self.move_cursor_to(c, x)

    def move_cursor_to(self, k, x, keep_in_view=True):
        lo, hi = self._x_extent()
        x = float(np.clip(x, lo, hi))
        self._set_cursor(k, x)
        self.cursors_on = True
        if keep_in_view:
            x0, x1 = self.plots[0].vb.viewRange()[0]
            if not x0 <= x <= x1:
                w = x1 - x0
                if x < x0:
                    self.plots[0].setXRange(x - 0.05 * w, x + 0.95 * w, padding=0)
                else:
                    self.plots[0].setXRange(x - 0.95 * w, x + 0.05 * w, padding=0)
        self._refresh_cursor_visibility()

    def _update_cursor_boxes(self):
        """Cursor 数值框：最上面的通道写时间、样点号和数值，其余通道只写数值（都是当前 sweep 的）。"""
        if not hasattr(self, "cursor_boxes_items"):
            return
        d = self.data
        vis = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
        top = vis[0] if vis else None
        for k, items in self.cursor_boxes_items.items():
            t = self.cursor_pos.get(k)
            for ch, lbl in items:
                on = self.cursor_boxes and self.cursors_on and t is not None
                if not on:
                    lbl.setVisible(False)
                    continue
                i = self._index_at(t)
                v = d.value(ch, i)
                text = f"{fmt(v)} {self.abf.adcUnits[ch]}"
                if ch == top:
                    s0 = self._segments()[0][0]
                    text = f"{k}: {fmt_time(t)}  #{i - s0}\n{text}"
                lbl.format = text.replace("{", "{{").replace("}", "}}")
                lbl.setVisible(True)
                lbl.setText(text)

    def set_cursor_boxes(self, on):
        self.cursor_boxes = on
        if hasattr(self, "act_boxes") and self.act_boxes.isChecked() != on:
            self.act_boxes.blockSignals(True)
            self.act_boxes.setChecked(on)
            self.act_boxes.blockSignals(False)
        self._update_cursor_boxes()
        self.prefs_changed.emit()

    def toggle_cursor_boxes(self):
        self.set_cursor_boxes(not self.cursor_boxes)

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
                      y0 + (0.0 if a == 1 else 0.09) * (y1 - y0))  # 放在底部，免得挡住数值框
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
                s = d.quick_stats(ch, i0, i1 + 1)
                if s is None:
                    continue
                if first:
                    out += ["", f"[{self.names[ch]} {a.adcUnits[ch]}]"]
                    first = False
                mean, lo, hi, approx = s
                out.append(f" {p}–{q}  mean {'≈' if approx else ''}{fmt(mean)}   p-p {fmt(hi - lo)}")
                out.append(f"       min {fmt(lo)}   max {fmt(hi)}")
        return out

    def _update_readout(self, force=False):
        # 右侧面板藏着的时候不算（区间很大时要读很多数据）；复制读数时强制算
        if force or self.panel.isVisibleTo(self):
            self.cursor_text.setPlainText("\n".join(self._readout_lines()))
        self._update_cursor_boxes()

    def readout_text(self):
        self._update_readout(force=True)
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
            t0 = float(self._sweep_x()[s])
            self.plots[0].setXRange(t0, t0 + d.sweep_lens[s] / d.fs, padding=0)
        if not self.sweep_sel[s] and not (self.overlay and self.overlay_all):
            self.sweep_sel[s] = True  # 直接跳到列表外的 sweep：把它加回列表
        self.sweep = s
        if not self.continuous:
            self._content_changed()
        self._sync_sweep_spin()

    def _sync_sweep_spin(self):
        self.sweep_spin.blockSignals(True)
        self.sweep_spin.setValue(self.sweep + 1)
        self.sweep_spin.blockSignals(False)
        self._update_status()

    @view_step
    def step(self, k):
        if self.continuous:
            x0, x1 = self.plots[0].vb.viewRange()[0]
            w = (x1 - x0) * 0.5 * k
            self.plots[0].setXRange(x0 + w, x1 + w, padding=0)
            return
        nav = self._nav_sweeps()
        cand = nav[nav > self.sweep] if k > 0 else nav[nav < self.sweep][::-1]
        if len(cand):
            self.set_sweep(int(cand[0]))
        else:
            self.status.emit("已经是最后一个 sweep" if k > 0 else "已经是第一个 sweep", 1500)

    def first_sweep(self):
        nav = self._nav_sweeps()
        self.set_sweep(int(nav[0]) if len(nav) else 0)

    def last_sweep(self):
        nav = self._nav_sweeps()
        self.set_sweep(int(nav[-1]) if len(nav) else self.data.sweep_count - 1)

    def _ensure_active_listed(self):
        """只显示选中的 sweep 时，当前 sweep 必须在列表里，不在就换成最近的一条。"""
        if self.sweep_sel[self.sweep] or (self.overlay and self.overlay_all):
            return
        nav = np.flatnonzero(self.sweep_sel)
        later = nav[nav >= self.sweep]
        self.sweep = int(later[0] if len(later) else nav[-1])
        self._sync_sweep_spin()

    def _sync_overlay_box(self):
        self.cb_overlay.blockSignals(True)
        self.cb_overlay.setChecked(self.overlay)
        self.cb_overlay.blockSignals(False)

    def _need_sweeps(self):
        if self.data.sweep_count <= 1:
            self.status.emit("这个文件只有一条 sweep", 2000)
            return False
        if self.continuous:
            self.status.emit(f"{self.display_mode_name()}显示下没有单独的 sweep，按 T 切回 sweep 显示", 2500)
            return False
        return True

    def toggle_sweep_list(self):
        """Enter：只看当前 sweep → 选中的那些 → 全部 → 只看当前（列表就是全部时跳过中间一步）。"""
        if not self._need_sweeps():
            return
        subset = not self.sweep_sel.all()
        if not self.overlay:
            self.overlay, self.overlay_all = True, not subset
        elif not self.overlay_all and subset:
            self.overlay_all = True
        else:
            self.overlay = False
        self._ensure_active_listed()
        self._sync_overlay_box()
        self._content_changed()
        if not self.overlay:
            msg = "只看当前 sweep"
        elif self.overlay_all:
            msg = f"显示全部 {self.data.sweep_count} 条 sweep"
        else:
            msg = f"显示选中的 {int(self.sweep_sel.sum())} 条 sweep"
        self.status.emit(msg + "（Enter 切换）", 2000)

    def hide_sweep(self):
        """Clampfit 的 Hide Sweep（Del）：把当前 sweep 从列表里去掉，跳到下一条。"""
        if not self._need_sweeps():
            return
        if self.overlay and self.overlay_all:
            self.overlay_all = False
        if self.sweep_sel.sum() <= 1:
            self.status.emit("至少要留一条 sweep", 2000)
            return
        s = self.sweep
        self.sweep_sel[s] = False
        nav = np.flatnonzero(self.sweep_sel)
        later = nav[nav > s]
        self.sweep = int(later[0] if len(later) else nav[-1])
        self._sync_sweep_spin()
        self._content_changed()
        self.status.emit(f"已隐藏 sweep {s + 1}（“选择 sweep…”或“显示全部”可以恢复）", 3000)

    def show_all_sweeps(self):
        if not self._need_sweeps():
            return
        self.sweep_sel[:] = True
        self.overlay, self.overlay_all = True, True
        self._sync_overlay_box()
        self._content_changed()

    def select_sweeps(self):
        if not self._need_sweeps():
            return
        dlg = SweepSelectDialog(self.data.sweep_count, self.sweep_sel, self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        self.apply_sweep_selection(dlg.selection())

    def apply_sweep_selection(self, sel):
        sel = np.asarray(sel, dtype=bool).copy()
        if not sel.any():
            sel[0] = True  # 同 Clampfit：一条都没选就显示第一条
        self.sweep_sel = sel
        self.overlay, self.overlay_all = True, bool(sel.all())
        self._ensure_active_listed()
        self._sync_overlay_box()
        self._content_changed()
        self.status.emit(f"显示 {int(sel.sum())} 条 sweep：{format_sweep_list(np.flatnonzero(sel))}", 3000)

    def distribute_dialog(self):
        if not self._need_sweeps():
            return
        ch = self.active_ch
        y0, y1 = self.plots[ch].vb.viewRange()[1]
        cur = self.dist.get(ch)
        dlg = DistributeDialog(bool(self.dist), cur if cur else float(f"{(y1 - y0) * 0.1:.2g}"),
                               self.abf.adcUnits[ch], self.names[ch], self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        self.apply_distribute(*dlg.result_values())

    @view_step
    def apply_distribute(self, on, scope, value):
        if not on or value <= 0:
            self.dist = {}
        elif scope == "active":
            self.dist[self.active_ch] = float(value)
        else:  # 全部通道：按各通道当前可见 Y 范围的百分比
            for ch, p in enumerate(self.plots):
                y0, y1 = p.vb.viewRange()[1]
                self.dist[ch] = float(value) / 100 * (y1 - y0)
        if self.dist and not self._multi():
            self.overlay = True
            self._ensure_active_listed()
            self._sync_overlay_box()
        self._content_changed()
        self.fit_y()

    # ------------------------------------------------------------ 当前通道 / 单击选 sweep
    def set_active_channel(self, ch):
        if not 0 <= ch < self.data.nch or not self.ch_checks[ch].isChecked() or ch == self.active_ch:
            return
        self.active_ch = ch
        self._update_signal_bars()
        self._refresh_overview()
        self._update_status()

    def cycle_signal(self, k):
        vis = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
        if len(vis) < 2:
            return
        i = vis.index(self.active_ch) if self.active_ch in vis else 0
        self.set_active_channel(vis[(i + k) % len(vis)])
        self.status.emit(f"当前通道：{self._axis_text(self.active_ch)}", 1500)

    def _plot_channel(self, vb):
        for ch, p in enumerate(self.plots):
            if p.vb is vb:
                return ch
        return None

    def _plot_clicked(self, p):
        if p in self.plots:
            self.set_active_channel(self.plots.index(p))

    def _data_click(self, vb, scene_pos):
        self._set_active_cursor(None)
        ch = self._plot_channel(vb)
        if ch is None:
            return
        self.set_active_channel(ch)
        pt = vb.mapSceneToView(scene_pos)
        s = self.pick_sweep(ch, pt.x(), pt.y())
        if s is not None and s != self.sweep:
            self.set_sweep(s)
            self.status.emit(f"选中 sweep {s + 1}", 2000)

    def pick_sweep(self, ch, x, y, tol_px=6):
        """单击选 sweep：在鼠标左右各几像素内，按屏幕上的距离（点到折线）找最近的那条显示中的 sweep。"""
        shown = self.shown_sweeps()
        if self.continuous or len(shown) < 2:
            return None
        d, vb = self.data, self.plots[ch].vb
        px, py = (max(abs(v), 1e-30) for v in vb.viewPixelSize())
        i = int(round(x * d.fs))
        half = max(2, int(np.ceil((tol_px + 1) * px * d.fs)))
        offs = np.arange(i - half, i + half + 1)
        if len(offs) > 600:
            offs = np.unique(np.linspace(i - half, i + half, 600).astype(np.int64))
        sh = np.array(shown)
        lens = d.sweep_lens[sh]
        idx = d.sweep_starts[sh][:, None] + np.clip(offs[None, :], 0, lens[:, None] - 1)
        vals = d.scale(ch, d.raw[idx, ch]).astype(np.float64)
        off = self._offsets(ch, shown)
        if off:
            vals += np.array([off[s] for s in shown])[:, None]
        X = np.broadcast_to((offs / d.fs - x) / px, vals.shape)
        Y = (vals - y) / py
        ax, ay, bx, by = X[:, :-1], Y[:, :-1], X[:, 1:], Y[:, 1:]
        dx, dy = bx - ax, by - ay
        t = np.clip(-(ax * dx + ay * dy) / np.maximum(dx * dx + dy * dy, 1e-12), 0, 1)
        dist = np.hypot(ax + t * dx, ay + t * dy).min(1)
        dist[(i < 0) | (i >= lens)] = np.inf
        k = int(np.argmin(dist))
        return int(sh[k]) if dist[k] <= tol_px else None

    @view_step
    def _set_continuous(self, on):
        d = self.data
        self.continuous = on
        self._update_x_axes()
        if on:
            t0 = float(self._sweep_x()[self.sweep])
            self.plots[0].setXRange(t0, t0 + d.sweep_lens[self.sweep] / d.fs, padding=0)
        else:
            self.plots[0].setXRange(*self._x_extent(), padding=0)
        self._content_changed()

    def set_display_mode(self, mode):
        """视图 ▸ 数据显示（Clampfit 的 View > Data Display）：'sweeps' / 'continuous' / 'concat'。"""
        if self.data.sweep_count <= 1 or mode == self.display_mode():
            return
        if mode == "sweeps":
            self.cb_cont.setChecked(False)
            return
        real = mode == "continuous"
        if not self.continuous:
            self.cont_real = real
            self.cb_cont.setChecked(True)
            return
        self._switch_cont_kind(real)

    @view_step
    def _switch_cont_kind(self, real):
        """连续 ↔ 拼接：视野、cursor 都按样点号换算过去，看的还是同一段数据。"""
        x0, x1 = self.plots[0].vb.viewRange()[0]
        i0, i1 = self._t2i(x0), self._t2i(x1)
        cur = {k: self._t2i(t) for k, t in self.cursor_pos.items() if t is not None}
        self.cont_real = real
        for key in [k for k in self.fits if k[1] is None]:
            self.fits.pop(key)
        for key in [k for k in self.events if k[1] is None]:
            self.events.pop(key)
        a, b = float(self._i2t(i0)), float(self._i2t(i1))
        self.plots[0].setXRange(a, b if b > a else a + (x1 - x0), padding=0)
        for k, i in cur.items():
            self._set_cursor(k, float(self._i2t(i)))
        self._update_x_axes()
        self._content_changed()
        self._refresh_cursor_visibility()

    def cursor_rows(self):
        """Append / Write Cursors（F9 / ⇧F9）：每个显示的通道一行，4 根 cursor 的时间、数值和两对的差。"""
        d = self.data
        pos = self.cursor_pos
        chans = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
        sw = "—" if self.continuous and d.sweep_count > 1 else self.sweep + 1
        rows = []
        for ch in chans:
            r = [os.path.basename(d.path), sw, self.names[ch], self.abf.adcUnits[ch]]
            val = {}
            for k in (1, 2, 3, 4):
                t = pos.get(k)
                if t is None:
                    r += ["—", "—"]
                else:
                    val[k] = d.value(ch, self._index_at(t))
                    r += [float(t), float(val[k])]
            for p, q in ((1, 2), (3, 4)):
                if p in val and q in val:
                    r += [float(pos[q] - pos[p]), float(val[q] - val[p])]
                else:
                    r += ["—", "—"]
            rows.append(r)
        return rows

    def write_cursors(self, append=True):
        rows = self.cursor_rows()
        if not any(self.cursor_pos.get(k) is not None for k in (1, 2, 3, 4)):
            self.status.emit("还没有放置 cursor", 2000)
            return
        win = self.window()
        if hasattr(win, "show_results"):
            win.show_results(rows, "Cursors", CURSOR_COLUMNS, replace=0 if append else len(rows))
        self.status.emit("Cursor 读数已" + ("追加" if append else "写入") + "到结果窗口", 2000)

    def _set_overlay(self, on):
        self.overlay = on
        self._ensure_active_listed()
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
        self.prefs_changed.emit()

    def toggle_follow(self):
        self.act_follow.toggle()

    def _set_y_follow(self, on):
        self.y_follow = on
        if on:
            self.fit_y()
        self.status.emit("Y 跟随：开（翻 sweep / 平移时自动适配 Y）" if on else "Y 跟随：关", 2000)
        self.prefs_changed.emit()

    def toggle_overview(self):
        self.act_overview.toggle()

    def _set_overview(self, on):
        self.show_overview = on
        self.ov_widget.setVisible(on)
        if on:
            self._refresh_overview()
        self.prefs_changed.emit()

    def set_color_mode(self, mode):
        self.color_mode = mode
        self._pen_key = None
        self._update_signal_bars()
        self._redraw_curves()
        self.prefs_changed.emit()

    def set_grid(self, on):
        self.show_grid = on
        for p in self.plots + [self.cmd_plot]:
            p.showGrid(x=on, y=on, alpha=0.15)
        self.prefs_changed.emit()

    def window_properties(self):
        """双击绘图区：窗口属性（对应 Clampfit 的 Analysis Window Properties，只做了常用的几项）。"""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("窗口属性 (Window Properties)")
        form = QtWidgets.QFormLayout(dlg)
        color = QtWidgets.QComboBox()
        color.addItems(["Clampfit（当前 sweep 红、其余黑）", "按通道上色"])
        color.setCurrentIndex(0 if self.color_mode == "clampfit" else 1)
        form.addRow("曲线颜色", color)
        checks = {}
        for key, text, val in (("grid", "网格线", self.show_grid), ("boxes", "Cursor 数值框", self.cursor_boxes),
                               ("cursors", "显示 cursor 竖线", self.cursors_on),
                               ("overview", "底部缩略图", self.show_overview), ("follow", "Y 跟随", self.y_follow),
                               ("cmd", "刺激命令波形", self.show_cmd)):
            cb = QtWidgets.QCheckBox(text)
            cb.setChecked(val)
            form.addRow(cb)
            checks[key] = cb
        xu, xk = self.xunit()
        x0, x1 = (v * xk for v in self.plots[0].vb.viewRange()[0])
        e = {}
        for key, label, lo, hi in [("x", f"X ({xu})", x0, x1)] + [
                (ch, f"{self.names[ch]} ({self.abf.adcUnits[ch]})", *p.vb.viewRange()[1]) for ch, p in enumerate(self.plots)]:
            a, b = QtWidgets.QLineEdit(f"{lo:.6g}"), QtWidgets.QLineEdit(f"{hi:.6g}")
            for w in (a, b):
                w.setValidator(QtGui.QDoubleValidator())
            row = QtWidgets.QHBoxLayout()
            row.addWidget(a)
            row.addWidget(QtWidgets.QLabel("到"))
            row.addWidget(b)
            form.addRow(label, row)
            e[key] = (a, b, lo, hi)
        _button_box(dlg, form)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        self.set_color_mode("clampfit" if color.currentIndex() == 0 else "channel")
        self.set_grid(checks["grid"].isChecked())
        self.set_cursor_boxes(checks["boxes"].isChecked())
        if checks["cursors"].isChecked() != self.cursors_on:
            self.toggle_cursors()
        for key, act in (("overview", self.act_overview), ("follow", self.act_follow)):
            if act.isChecked() != checks[key].isChecked():
                act.toggle()
        if checks["cmd"].isChecked() != self.show_cmd:
            self.cb_cmd.toggle()
        ranges = {}
        for key, (a, b, lo, hi) in e.items():
            try:
                va, vb_ = float(a.text()), float(b.text())
            except ValueError:
                continue
            if vb_ > va and (abs(va - lo) > 1e-12 * max(1, abs(lo)) or abs(vb_ - hi) > 1e-12 * max(1, abs(hi))):
                ranges[key] = (va / xk, vb_ / xk) if key == "x" else (va, vb_)
        if ranges:
            self.set_ranges(ranges)

    @view_step
    def set_ranges(self, ranges):
        for key, (a, b) in ranges.items():
            if key == "x":
                self.plots[0].setXRange(a, b, padding=0)
            else:
                self.plots[key].setYRange(a, b, padding=0)

    # ------------------------------------------------------------ 缩略图
    def _overview_channel(self):
        if self.ch_checks[self.active_ch].isChecked():
            return self.active_ch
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
        # 金字塔还没建好时先用抽样（和主图抽的是同一批点，读过的页已经在缓存里），过一会儿再刷新
        if self.continuous:
            r, approx = self._cont_envelope(ch, lo, hi, width)
        else:
            r = d.envelope(ch, s0, n, xoff, lo, hi, width, block=False)
            approx = d.approx
        if approx:
            self._ov_timer.start(300)
        if r is None or not len(r[1]):
            self.ov_curve.setData([], [])
        else:
            self.ov_curve.setData(r[0], r[1], connect="finite")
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
                for mode, text in (("sweeps", "Sweep 显示"), ("continuous", "连续显示 (Continuous)"),
                                   ("concat", "拼接显示 (Concatenated)")):
                    a = m.addAction(text, lambda mode=mode: self.set_display_mode(mode))
                    a.setCheckable(True)
                    a.setChecked(self.display_mode() == mode)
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
            if not self.continuous:
                m.addAction("切换 sweep 列表（Enter）", self.toggle_sweep_list)
                m.addAction("选择 sweep… (Select Sweeps)", self.select_sweeps)
                m.addAction("隐藏当前 sweep（⌫）", self.hide_sweep)
                m.addAction("显示全部 sweep", self.show_all_sweeps)
                m.addAction("错开排列… (Distribute Traces)", self.distribute_dialog)
        if self.data.nch > 1:
            m.addAction("上一个通道（⇧PgUp）", lambda: self.cycle_signal(-1))
            m.addAction("下一个通道（⇧PgDn）", lambda: self.cycle_signal(+1))
        m.addSeparator()
        m.addAction("把 cursor 拉到视野内（⇧ + 单击）", self.bring_cursors)
        m.addAction("转到 cursor…", self.go_to_cursor)
        if self.abf.tagComments:
            m.addAction("转到 tag…", self.go_to_tag)
        m.addAction("统计… (Statistics)", self.statistics)
        m.addAction("拟合… (Fit)", self.fit_dialog)
        m.addAction("阈值检测… (Threshold Search)", self.event_dialog)
        if self.fits or self.events:
            m.addAction("清除拟合曲线 / 事件标记", self.clear_fits)
        m.addSeparator()
        a = m.addAction("上一视图（⌘Z）", self.undo_view)
        a.setEnabled(bool(self._hist))
        m.addAction("复制图像（⌘C）", self.copy_image)
        m.addAction("导出图片…", lambda: self._export(vb))
        m.addAction("窗口属性…（双击绘图区）", self.window_properties)
        m.exec(pos)

    def export_image(self):
        self._export(self.plots[self.active_ch].vb)

    def copy_image(self):
        """把绘图区（cursor 条 + 各通道）作为图片复制到剪贴板，直接贴进 PPT / Word。"""
        QtWidgets.QApplication.clipboard().setPixmap(self.plot_area.grab())
        self.status.emit("图像已复制到剪贴板", 2000)

    def toggle_average(self):
        self.act_average.toggle()

    def _export(self, vb):
        scene = vb.scene()
        if scene is not None:
            scene.contextMenuItem = vb
            scene.showExportDialog()

    def _axis_range_dialog(self, ax, vb):
        k = 1.0
        if ax == 0:
            unit, k = self.xunit()
        elif vb is self.cmd_plot.vb:
            unit = self.abf.dacUnits[0] if self.abf.dacUnits else ""
        else:
            unit = next(self.abf.adcUnits[ch] for ch, p in enumerate(self.plots) if p.vb is vb)
        lo, hi = (v * k for v in vb.viewRange()[ax])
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
            a, b = float(e_lo.text()) / k, float(e_hi.text()) / k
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
        # 还是抽样画的（大文件刚打开）：等准确的曲线出来再适配一次
        self._refit_pending = self._approx_timer.isActive()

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
        """Y 放大 / 缩小（以中间为准）；不指定坐标轴就是当前通道（Clampfit 的键盘操作针对当前信号）。"""
        for v in [vb if vb is not None else self.plots[self.active_ch].vb]:
            y0, y1 = v.viewRange()[1]
            c, h = (y0 + y1) / 2, (y1 - y0) / 2 * f
            v.setYRange(c - h, c + h, padding=0)

    @view_step
    def pan_x(self, k):
        x0, x1 = self.plots[0].vb.viewRange()[0]
        d = (x1 - x0) * 0.25 * k
        self.plots[0].setXRange(x0 + d, x1 + d, padding=0)

    @view_step
    def pan_y(self, k):
        for p in [self.plots[self.active_ch]]:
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

    # ------------------------------------------------------------ 分析
    def statistics(self):
        dlg = StatsDialog(self, self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        rows = self.compute_statistics(**dlg.options())
        if not rows:
            return
        self._to_results(rows, "统计", STAT_COLUMNS)

    def _to_results(self, rows, sheet, columns):
        win = self.window()
        if hasattr(win, "show_results"):
            win.show_results(rows, sheet, columns)
        else:
            self._results = getattr(self, "_results", None) or ResultsWindow()
            self._results.add_rows(rows, sheet, columns)
            self._results.show()

    def compute_statistics(self, region=0, base=0, base_val=0.0, pol="pos", all_ch=False, sweeps=0):
        d, cp = self.data, self.cursor_pos

        def pair(a, b):
            if cp.get(a) is None or cp.get(b) is None:
                return None
            return tuple(sorted((cp[a], cp[b])))

        reg = pair(1, 2) if region == 0 else pair(3, 4) if region == 1 else tuple(self.plots[0].vb.viewRange()[0])
        if reg is None:
            self.status.emit("这对 cursor 还没放好", 2500)
            return []
        bpair = pair(3, 4) if base == 1 else pair(1, 2) if base == 2 else None
        if base in (1, 2) and bpair is None:
            self.status.emit("当基线的那对 cursor 还没放好", 2500)
            return []
        chans = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()] if all_ch else [self.active_ch]
        if self.continuous:
            segs = [(None, 0, d.npts)]
        else:
            ss = [self.sweep] if sweeps == 0 else self.shown_sweeps() if sweeps == 1 else range(d.sweep_count)
            segs = [(s, int(d.sweep_starts[s]), int(d.sweep_lens[s])) for s in ss]
        span = sum(min(n, int((reg[1] - reg[0]) * d.fs) + 1) for _, _, n in segs)
        if self._region_too_big(span * len(chans)):
            return []
        name = os.path.basename(d.path)
        rows = []
        for s, s0, n in segs:
            i0 = self._t_index(reg[0], s0, n)
            i1 = self._t_index(reg[1], s0, n) + 1
            t0 = float(self._index_t(i0, s0))
            for ch in chans:
                b = base_val if base == 3 else 0.0
                if bpair is not None:
                    j0 = self._t_index(bpair[0], s0, n)
                    j1 = self._t_index(bpair[1], s0, n) + 1
                    b = float(d.scaled(ch, j0, j1).mean(dtype=np.float64))
                r = segment_stats(d.scaled(ch, i0, i1), d.fs, t0, b, pol)
                if r is None:
                    continue
                if self._real_time():  # 区间跨过空档时，峰的时间要按样点号重新换算
                    r["peak_t"] = float(self._i2t(i0 + int(round((r["peak_t"] - t0) * d.fs))))
                rows.append([name, "—" if s is None else s + 1, self.names[ch], self.abf.adcUnits[ch],
                             t0, float(self._index_t(i1 - 1, s0)), r["base"], r["peak"], r["peak_t"], r["anti"],
                             r["mean"], r["sd"], r["area"], r["rise"], r["hw"], r["up"], r["down"],
                             r["max"], r["min"]])
        return rows

    def quick_iv(self):
        if self.continuous or self.data.sweep_count < 2:
            self.status.emit("Quick I-V 需要多条 sweep，并且在 sweep 显示模式下（T 切换）", 3000)
            return
        dlg = QuickIVDialog(self, self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        res = self.compute_iv(**dlg.options())
        if res is None:
            return
        win = GraphWindow(*res, parent=self.window())
        win.show()
        self._graphs = [g for g in getattr(self, "_graphs", []) if g.isVisible()] + [win]

    def compute_iv(self, ch=0, ykind="abs", yreg=0, base=0, xdac=0, xreg=0, all_sweeps=False):
        d, cp = self.data, self.cursor_pos
        pairs = {0: (1, 2), 1: (3, 4)}

        def span(r):
            a, b = pairs[r]
            if cp.get(a) is None or cp.get(b) is None:
                return None
            return sorted((cp[a], cp[b]))

        yr, xr = span(yreg), span(xreg)
        br = span(1) if base == 1 else span(0) if base == 2 else None
        if yr is None or (xdac is not None and xr is None) or (base and br is None):
            self.status.emit("需要的那对 cursor 还没放好", 2500)
            return None
        sweeps = range(d.sweep_count) if all_sweeps else self.shown_sweeps()
        xs, ys, labs = [], [], []
        for s in sweeps:
            s0, n = int(d.sweep_starts[s]), int(d.sweep_lens[s])

            def idx(t):
                return int(np.clip(round(t * d.fs), 0, n - 1))
            seg = d.scaled(ch, s0 + idx(yr[0]), s0 + idx(yr[1]) + 1).astype(np.float64)
            b = float(d.scaled(ch, s0 + idx(br[0]), s0 + idx(br[1]) + 1).mean()) if br else 0.0
            seg = seg - b
            if ykind in ("pos", "neg", "abs"):
                yv = segment_stats(seg, d.fs, 0.0, 0.0, ykind)["peak"]
            else:
                yv = {"mean": seg.mean, "max": seg.max, "min": seg.min}[ykind]()
            if xdac is None:
                xv = s + 1
            else:
                c = d.cmd(xdac, s)
                if c is None:
                    self.status.emit("这个文件读不到命令波形", 2500)
                    return None
                xv = float(np.mean(c[idx(xr[0]):idx(xr[1]) + 1]))
            xs.append(float(xv))
            ys.append(float(yv))
            labs.append(s + 1)
        units = self.abf.dacUnits or [""]
        xl = "Sweep" if xdac is None else f"Cmd DAC {xdac} ({units[xdac] if xdac < len(units) else ''})"
        yl = f"{self.names[ch]} ({self.abf.adcUnits[ch]})"
        title = f"I-V — {os.path.basename(d.path)}"
        return title, xl, yl, xs, ys, labs

    # ------------------------------------------------------------ 生成新窗口的分析（原数据不动）
    def _open_derived(self, raw, lens, label, cmd_map=None, keep_tags=True, chans=None, names=None):
        # tag 的 sweep 编号是按原文件算的，只取了部分 sweep 时就不带 tag 了
        keep_tags = keep_tags and len(lens) == self.data.sweep_count
        data = DerivedData(self.data, raw, lens, label, cmd_map=cmd_map, keep_tags=keep_tags, chans=chans, names=names)
        win = self.window()
        if hasattr(win, "open_data"):
            win.open_data(data)
        return data

    def _work_sweeps(self, which):
        """0 = 显示中的，1 = 全部。拼接 / 连续显示时按全部 sweep。"""
        if self.continuous or which == 1:
            return list(range(self.data.sweep_count))
        return self.shown_sweeps()

    REGION_LIMIT = 40_000_000

    def _region_too_big(self, n):
        """统计 / 拟合 / 事件检测一次要读的点数上限（按 float64 算约 320 MB）。"""
        if n <= self.REGION_LIMIT:
            return False
        msg = (f"要分析的区间太大（{n / 1e6:.0f} M 个点，上限 {self.REGION_LIMIT / 1e6:.0f} M）。"
               "请把 cursor 区间缩小，或者只分析当前 sweep / 当前视野。")
        self.status.emit(msg, 5000)
        if not getattr(self.window(), "quiet_errors", False):
            QtWidgets.QMessageBox.information(self, APP_NAME, msg)
        return True

    def _too_big(self, n):
        if n * self.data.nch > 60_000_000:
            QtWidgets.QMessageBox.information(self, APP_NAME, "数据太大（超过 6000 万个点），先用“选择 sweep”挑一部分再做。")
            return True
        return False

    def average_to_window(self):
        """Clampfit 的 Average Traces：显示中的 sweep 逐点平均，结果在新窗口（按最短的 sweep 截齐）。"""
        shown = self.shown_sweeps() if self._multi() else list(np.flatnonzero(self.sweep_sel))
        if len(shown) < 2:
            self.status.emit("至少要两条 sweep：先 Enter / O 叠加，或者“选择 sweep…”", 3000)
            return None
        d = self.data
        n = int(min(d.sweep_lens[shown]))
        out = np.zeros((n, d.nch), dtype=np.float64)
        for s in shown:
            s0 = int(d.sweep_starts[s])
            out += d.raw[s0:s0 + n].astype(np.float64)
        out = out / len(shown) * d.gain + d.offset
        return self._open_derived(out, [n], f"平均 {len(shown)} 条: {format_sweep_list(shown)}",
                                  cmd_map={0: shown[0]}, keep_tags=False)

    def adjust_baseline(self):
        placed = {k for k, v in self.cursor_pos.items() if v is not None}
        dlg = FormDialog("基线校正 (Adjust Baseline)", [
            ("method", "减去", _combo(["Cursor 1–2 之间的平均", "Cursor 3–4 之间的平均", "整条 sweep 的平均", "固定值"],
                                    1 if {3, 4} <= placed else 0)),
            ("value", "固定值", _num(0.0)),
            ("sweeps", "Sweep", _combo(["显示中的 sweep", "全部 sweep"], 1 if self.continuous else 0)),
        ], "每条 sweep、每个通道分别减去自己的基线。结果在新窗口里，原文件不变。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_baseline(o["method"], o["value"] or 0.0, o["sweeps"])

    def compute_baseline(self, method, value=0.0, sweeps=0):
        d, cp = self.data, self.cursor_pos
        pair = {0: (1, 2), 1: (3, 4)}.get(method)
        if pair and (cp.get(pair[0]) is None or cp.get(pair[1]) is None):
            self.status.emit("这对 cursor 还没放好", 2500)
            return None
        ss = self._work_sweeps(sweeps)
        lens = d.sweep_lens[ss]
        if self._too_big(int(lens.sum())):
            return None
        out = np.empty((int(lens.sum()), d.nch), dtype=np.float32)
        pos = 0
        for s in ss:
            s0, n = int(d.sweep_starts[s]), int(d.sweep_lens[s])
            seg = d.raw[s0:s0 + n].astype(np.float64) * d.gain + d.offset
            if pair:
                a, b = sorted(int(np.clip(round(cp[k] * d.fs), 0, n - 1)) for k in pair)
                base = seg[a:b + 1].mean(0)
            elif method == 2:
                base = seg.mean(0)
            else:
                base = np.full(d.nch, value)
            out[pos:pos + n] = seg - base
            pos += n
        label = ("基线校正: " + ["cursor 1–2", "cursor 3–4", "sweep 平均", f"−{value:g}"][method])
        return self._open_derived(out, lens, label, cmd_map=dict(enumerate(ss)))

    def filter_dialog(self):
        d = self.data
        dlg = FormDialog("滤波 (Filter)", [
            ("kind", "类型", _combo(["Gaussian 低通", "Gaussian 高通（原始 − 低通）", "Boxcar 滑动平均"])),
            ("fc", "截止频率 (Hz)", _num(min(1000.0, d.fs / 10), 0.01, d.fs / 2)),
            ("n", "Boxcar 点数", _num(5, 1, 1e6)),
            ("sweeps", "Sweep", _combo(["显示中的 sweep", "全部 sweep"], 1 if self.continuous else 0)),
        ], f"采样率 {d.fs:g} Hz。Gaussian 的 σ = 0.1325 / fc（同 Clampfit）。每条 sweep 单独滤波。结果在新窗口里。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_filter(o["kind"], o["fc"] or 1000.0, int(o["n"] or 5), o["sweeps"])

    def compute_filter(self, kind=0, fc=1000.0, n_box=5, sweeps=0):
        d = self.data
        fc = float(np.clip(fc, 1e-3, d.fs / 2))
        ss = self._work_sweeps(sweeps)
        lens = d.sweep_lens[ss]
        if self._too_big(int(lens.sum())):
            return None
        out = np.empty((int(lens.sum()), d.nch), dtype=np.float32)
        pos = 0
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for s in ss:
                s0, n = int(d.sweep_starts[s]), int(d.sweep_lens[s])
                for ch in range(d.nch):
                    y = d.scaled(ch, s0, s0 + n)
                    if kind == 2:
                        out[pos:pos + n, ch] = boxcar(y, n_box)
                    else:
                        lp = gaussian_lowpass(y, d.fs, fc)
                        out[pos:pos + n, ch] = lp if kind == 0 else y - lp
                pos += n
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        label = [f"Gaussian 低通 {fc:g} Hz", f"Gaussian 高通 {fc:g} Hz", f"Boxcar {n_box} 点"][kind]
        return self._open_derived(out, lens, label, cmd_map=dict(enumerate(ss)))

    def subtract_control(self):
        d = self.data
        if d.sweep_count < 2:
            self.status.emit("只有一条 sweep，没有可以减的对照", 2500)
            return None
        sel = list(np.flatnonzero(self.sweep_sel))
        dlg = FormDialog("减对照 (Subtract Control)", [
            ("ctrl", "对照", _combo(["某一条 sweep", f"选中 sweep 的平均（{format_sweep_list(sel)}）"])),
            ("sweep", "对照 sweep 编号", _num(self.sweep + 1, 1, d.sweep_count)),
            ("sweeps", "从哪些 sweep 里减", _combo(["显示中的 sweep", "全部 sweep"], 1)),
        ], "每条 sweep 逐点减去对照（按较短的长度截齐）。结果在新窗口里。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        ctrl = [int(np.clip((o["sweep"] or 1) - 1, 0, d.sweep_count - 1))] if o["ctrl"] == 0 else sel
        return self.compute_subtract(ctrl, o["sweeps"])

    def compute_subtract(self, ctrl, sweeps=1):
        d = self.data
        ss = self._work_sweeps(sweeps)
        n = int(min(d.sweep_lens[list(ss) + list(ctrl)]))
        if self._too_big(n * len(ss)):
            return None
        ref = np.zeros((n, d.nch))
        for s in ctrl:
            s0 = int(d.sweep_starts[s])
            ref += d.raw[s0:s0 + n].astype(np.float64)
        ref = ref / len(ctrl) * d.gain + d.offset
        out = np.empty((n * len(ss), d.nch), dtype=np.float32)
        for i, s in enumerate(ss):
            s0 = int(d.sweep_starts[s])
            out[i * n:(i + 1) * n] = d.raw[s0:s0 + n].astype(np.float64) * d.gain + d.offset - ref
        label = f"减对照 sweep {format_sweep_list(ctrl)}"
        return self._open_derived(out, [n] * len(ss), label, cmd_map=dict(enumerate(ss)))

    ARITH_OPS = ("A − B", "A + B", "(A + B) / 2")

    def _open_views(self):
        win = self.window()
        tabs = getattr(win, "tabs", None)
        if tabs is None:
            return [self]
        return [tabs.widget(i) for i in range(tabs.count())]

    def arithmetic_dialog(self):
        """Clampfit 的 Arithmetic（常用的一种）：A、B 可以是同一个文件的两个通道，也可以是两个打开的文件。"""
        views = self._open_views()
        a_ch = _combo([self._axis_text(ch) for ch in range(self.data.nch)], self.active_ch)
        b_file = _combo([os.path.basename(v.data.path) for v in views], views.index(self) if self in views else 0)
        b_ch = QtWidgets.QComboBox()

        def fill_b(i):
            b_ch.clear()
            vb = views[i]
            b_ch.addItems([vb._axis_text(ch) for ch in range(vb.data.nch)])
            if vb is self and self.data.nch > 1:
                b_ch.setCurrentIndex(1 if self.active_ch == 0 else 0)
        b_file.currentIndexChanged.connect(fill_b)
        fill_b(b_file.currentIndex())
        dlg = FormDialog("通道 / 文件运算 (Arithmetic)", [
            ("a", "A（本文件的通道）", a_ch),
            ("op", "运算", _combo(list(self.ARITH_OPS))),
            ("bf", "B 的文件", b_file),
            ("b", "B 的通道", b_ch),
        ], "逐条 sweep、逐个样点计算（sweep 数和长度不一样时按短的截齐），采样率必须相同。"
           "例如胞内 − 胞外（Vi − Ve）。结果在新窗口里。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_arithmetic(o["a"], views[o["bf"]], o["b"], o["op"])

    def compute_arithmetic(self, ch_a, other, ch_b, op=0):
        da, db = self.data, other.data
        if abs(da.fs - db.fs) > 1e-6 * da.fs:
            QtWidgets.QMessageBox.information(self, APP_NAME, f"采样率不一样（{da.fs:g} Hz 和 {db.fs:g} Hz），没法逐点运算。")
            return None
        n_sw = min(da.sweep_count, db.sweep_count)
        lens = np.minimum(da.sweep_lens[:n_sw], db.sweep_lens[:n_sw])
        if self._too_big(int(lens.sum())):
            return None
        out = np.empty((int(lens.sum()), 1), dtype=np.float32)
        pos = 0
        for s in range(n_sw):
            n = int(lens[s])
            ya = da.scaled(ch_a, int(da.sweep_starts[s]), int(da.sweep_starts[s]) + n).astype(np.float64)
            yb = db.scaled(ch_b, int(db.sweep_starts[s]), int(db.sweep_starts[s]) + n).astype(np.float64)
            out[pos:pos + n, 0] = ya - yb if op == 0 else ya + yb if op == 1 else (ya + yb) / 2
            pos += n
        na, nb = self.names[ch_a], other.names[ch_b]
        if other is not self:
            nb = f"{os.path.splitext(os.path.basename(db.path))[0]}:{nb}"
        name = {0: f"{na} − {nb}", 1: f"{na} + {nb}", 2: f"({na} + {nb})/2"}[op]
        if self.abf.adcUnits[ch_a] != other.abf.adcUnits[ch_b]:
            self.status.emit(f"注意：A、B 的单位不一样（{self.abf.adcUnits[ch_a]} / {other.abf.adcUnits[ch_b]}）", 4000)
        return self._open_derived(out, lens, name, cmd_map={s: s for s in range(n_sw)}, chans=[ch_a], names=[name])

    # ------------------------------------------------------------ 导出
    def export_atf(self):
        """导出为 ATF（Axon Text File，Clampfit 能打开）：显示中的 sweep × 显示的通道，第一列时间。"""
        d = self.data
        ss = self._work_sweeps(0) if not self.continuous else [0] if d.sweep_count == 1 else list(range(d.sweep_count))
        chans = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
        n = int(max(d.sweep_lens[ss]))
        if self._too_big(n * len(ss)):
            return
        base = os.path.splitext(d.path.split(" [")[0])[0]
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "导出为 ATF", base + ".atf", "Axon Text File (*.atf)")
        if not path:
            return
        cols, titles = [np.arange(n) / d.fs], ["Time (s)"]
        for ch in chans:
            for s in ss:
                col = np.full(n, np.nan, dtype=np.float32)
                s0, ln = int(d.sweep_starts[s]), int(d.sweep_lens[s])
                col[:ln] = d.scaled(ch, s0, s0 + ln)
                cols.append(col)
                titles.append(f"Trace #{s + 1} {self.names[ch]} ({self.abf.adcUnits[ch]})")
        write_atf(path, cols, titles, comment=os.path.basename(d.path))
        self.status.emit(f"已导出 {len(cols) - 1} 列：{path}", 4000)

    def save_abf(self):
        """存成 ABF1（单通道、等长 sweep，int16，缩放按数据范围取）：当前通道、显示中的 sweep。"""
        d = self.data
        ss = self._work_sweeps(0)
        n = int(min(d.sweep_lens[ss]))
        base = os.path.splitext(d.path.split(" [")[0])[0]
        suffix = "_" + re.sub(r"[^\w.-]+", "_", getattr(d, "label", "")).strip("_") if isinstance(d, DerivedData) else "_copy"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "存成 ABF（当前通道）", base + suffix + ".abf", "ABF (*.abf)")
        if not path:
            return
        ch = self.active_ch
        arr = np.vstack([d.scaled(ch, int(d.sweep_starts[s]), int(d.sweep_starts[s]) + n) for s in ss])
        write_abf1(path, arr, d.fs, units=self.abf.adcUnits[ch])
        self.status.emit(f"已存 {len(ss)} 条 sweep（{self.names[ch]}）：{path}", 4000)

    def fit_dialog(self):
        placed = {k for k, v in self.cursor_pos.items() if v is not None}
        dlg = FormDialog("拟合 (Fit)", [
            ("func", "函数", _combo(list(FIT_FUNCS))),
            ("region", "拟合区间", _combo(["Cursor 1–2", "Cursor 3–4"], 1 if self._last_pair == (3, 4) and {3, 4} <= placed else 0)),
            ("chans", "通道", _combo([f"当前通道（{self.names[self.active_ch]}）", "全部显示的通道"])),
            ("sweeps", "Sweep", _combo(["当前 sweep", "显示中的 sweep", "全部 sweep"],
                                       1 if self._multi() else 0)),
        ], "t 从区间起点算起（同 Clampfit）。拟合曲线用蓝色画在图上，参数进结果窗口的“拟合”页。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_fit(o["func"], o["region"], o["chans"] == 1, o["sweeps"])

    def compute_fit(self, func=0, region=0, all_ch=False, sweeps=0):
        d, cp = self.data, self.cursor_pos
        a, b = (1, 2) if region == 0 else (3, 4)
        if cp.get(a) is None or cp.get(b) is None:
            self.status.emit("这对 cursor 还没放好", 2500)
            return None
        t0, t1 = sorted((cp[a], cp[b]))
        chans = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()] if all_ch else [self.active_ch]
        if self.continuous:
            segs = [(None, 0, d.npts)]
        else:
            ss = [self.sweep] if sweeps == 0 else self.shown_sweeps() if sweeps == 1 else range(d.sweep_count)
            segs = [(s, int(d.sweep_starts[s]), int(d.sweep_lens[s])) for s in ss]
        span = sum(min(n, int((t1 - t0) * d.fs) + 1) for _, _, n in segs)
        if self._region_too_big(span * len(chans)):
            return None
        name = os.path.basename(d.path)
        rows = []
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for s, s0, n in segs:
                i0 = self._t_index(t0, s0, n)
                i1 = self._t_index(t1, s0, n) + 1
                if i1 - i0 < 4:
                    continue
                x = np.asarray(self._index_t(np.arange(i0, i1), s0), dtype=np.float64)
                for ch in chans:
                    p, yf = fit_curve(x, d.scaled(ch, i0, i1), func)
                    self.fits[(ch, s)] = (x, yf.astype(np.float32))
                    g = p.get
                    rows.append([name, "—" if s is None else s + 1, self.names[ch], FIT_FUNCS[func].split()[0],
                                 x[0], x[-1], g("A1", "—"), g("tau1", "—"), g("A2", "—"), g("tau2", "—"), g("C", "—"),
                                 g("slope", "—"), g("intercept", "—"), g("tau_w", "—"), p["sse"], p["r2"]])
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        rows = [[float(v) if isinstance(v, np.floating) else v for v in r] for r in rows]
        self._redraw_curves()
        if rows:
            self._to_results(rows, "拟合", FIT_COLUMNS)
        return rows

    def clear_fits(self):
        self.fits.clear()
        self.events.clear()
        self._redraw_curves()

    def _region_segments(self, region, sweeps):
        """分析区间：region 0 = 整条 sweep，1 = cursor 1–2，2 = 当前视野；返回 [(sweep, 起点, 终点)]（绝对样点）。"""
        d, cp = self.data, self.cursor_pos
        if region == 1 and (cp.get(1) is None or cp.get(2) is None):
            self.status.emit("cursor 1–2 还没放好", 2500)
            return None
        if self.continuous:
            segs = [(None, 0, d.npts)]
        else:
            ss = [self.sweep] if sweeps == 0 else self.shown_sweeps() if sweeps == 1 else range(d.sweep_count)
            segs = [(s, int(d.sweep_starts[s]), int(d.sweep_lens[s])) for s in ss]
        if region == 1:
            t0, t1 = sorted((cp[1], cp[2]))
        elif region == 2:
            t0, t1 = self.plots[0].vb.viewRange()[0]
        out = []
        for s, s0, n in segs:
            if region == 0:
                out.append((s, s0, s0 + n))
            else:
                out.append((s, self._t_index(t0, s0, n), self._t_index(t1, s0, n) + 1))
        return out

    def event_dialog(self):
        ch = self.active_ch
        y = self.disp.get(ch, (None, np.array([])))[1]
        y = np.asarray(y)[np.isfinite(y)] if len(y) else y
        if len(y):
            med, lo, hi = float(np.median(y)), float(np.min(y)), float(np.max(y))
        else:
            med, lo, hi = 0.0, -1.0, 1.0
        up = hi - med >= med - lo
        thr = med + 0.5 * ((hi - med) if up else (lo - med))
        unit = self.abf.adcUnits[ch]
        dlg = FormDialog("阈值检测 (Threshold Search)", [
            ("dir", "方向", _combo(["向上越过（如动作电位、外向电流）", "向下越过（如内向电流、mEPSC）"], 0 if up else 1)),
            ("thr", f"阈值 ({unit})", _num(float(f"{thr:.4g}"))),
            ("base", f"基线 ({unit})", _num(float(f"{med:.4g}"))),
            ("gap", "最小间隔 (ms)", _num(1.0, 0, 1e6)),
            ("region", "区间", _combo(["整条 sweep", "Cursor 1–2", "当前视野"])),
            ("sweeps", "Sweep", _combo(["当前 sweep", "显示中的 sweep", "全部 sweep"], 1 if self._multi() else 0)),
        ], f"通道：{self._axis_text(ch)}。阈值和基线默认按当前可见数据估的，幅度 = 峰值 − 基线。"
           "事件的峰用蓝色三角标在图上；每个事件和每条 sweep 的汇总进结果窗口。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_events(o["thr"] if o["thr"] is not None else thr, o["base"] if o["base"] is not None else med,
                                   1 if o["dir"] == 0 else -1, (o["gap"] or 0) / 1e3, o["region"], o["sweeps"])

    def compute_events(self, threshold, baseline, direction=1, min_gap=0.001, region=0, sweeps=0, ch=None):
        d = self.data
        ch = self.active_ch if ch is None else ch
        segs = self._region_segments(region, sweeps)
        if segs is None or self._region_too_big(sum(b - a for _, a, b in segs)):
            return None
        name = os.path.basename(d.path)
        rows, summary = [], []
        for s, a, b in segs:
            s0 = 0 if s is None else int(d.sweep_starts[s])
            y = d.scaled(ch, a, b)
            ev = detect_events(y, d.fs, threshold, baseline, direction, min_gap)
            pk_t = np.asarray(self._index_t(np.array([a + e[1] for e in ev], dtype=np.int64), s0), dtype=np.float64)
            pk_v = np.array([float(y[e[1]]) for e in ev])
            self.events[(ch, s)] = (pk_t, pk_v.astype(np.float32))
            prev = None
            amps, hws, gaps = [], [], []
            for k, (st, pk, hw) in enumerate(ev):
                t_st, t_pk = float(self._index_t(a + st, s0)), float(self._index_t(a + pk, s0))
                amp = float(y[pk]) - baseline
                gap_ms = (t_pk - prev) * 1e3 if prev is not None else "—"
                rows.append([name, "—" if s is None else s + 1, self.names[ch], k + 1, t_st, t_pk, float(y[pk]), amp,
                             hw / d.fs * 1e3, gap_ms])
                amps.append(amp)
                hws.append(hw / d.fs * 1e3)
                if prev is not None:
                    gaps.append(gap_ms)
                prev = t_pk
            dur = (b - a) / d.fs
            summary.append([name, "—" if s is None else s + 1, self.names[ch], len(ev), dur, len(ev) / dur if dur else 0.0,
                            float(np.mean(amps)) if amps else "—", float(np.mean(hws)) if hws else "—",
                            float(np.mean(gaps)) if gaps else "—"])
        self._redraw_curves()
        if rows:
            self._to_results(rows, "事件", EVENT_COLUMNS)
        self._to_results(summary, "事件汇总", EVENT_SUM_COLUMNS)
        self.status.emit(f"找到 {len(rows)} 个事件", 3000)
        return rows, summary

    def histogram_dialog(self):
        dlg = FormDialog("全点直方图 (All-Points Histogram)", [
            ("bins", "分组数", _num(200, 2, 100000)),
            ("region", "区间", _combo(["整条 sweep", "Cursor 1–2", "当前视野"], 2)),
            ("sweeps", "Sweep", _combo(["当前 sweep", "显示中的 sweep", "全部 sweep"], 1 if self._multi() else 0)),
        ], f"通道：{self._axis_text(self.active_ch)}。单通道记录里常用来看电流的几个水平。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_histogram(int(o["bins"] or 200), o["region"], o["sweeps"])

    def compute_histogram(self, bins=200, region=2, sweeps=0, show=True):
        d, ch = self.data, self.active_ch
        segs = self._region_segments(region, sweeps)
        if not segs:
            return None
        n = sum(b - a for _, a, b in segs)
        if self._too_big(n):
            return None
        y = np.concatenate([d.scaled(ch, a, b) for _, a, b in segs])
        counts, edges = np.histogram(y[np.isfinite(y)], bins=max(2, bins))
        if show:
            self._show_graph(GraphWindow(f"全点直方图 — {os.path.basename(d.path)}", f"{self._axis_text(ch)}", "点数",
                                         edges, counts, parent=self.window(), style="hist"))
        return edges, counts

    def spectrum_dialog(self):
        dlg = FormDialog("功率谱 (Power Spectrum)", [
            ("nseg", "分段平均数（Welch）", _num(32, 1, 10000)),
            ("region", "区间", _combo(["整条 sweep", "Cursor 1–2", "当前视野"], 0)),
            ("sweeps", "Sweep", _combo(["当前 sweep", "显示中的 sweep", "全部 sweep"], 0)),
        ], f"通道：{self._axis_text(self.active_ch)}。Hann 窗、50% 重叠；多条 sweep 时对各条的谱取平均。", self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        o = dlg.values()
        return self.compute_spectrum(int(o["nseg"] or 32), o["region"], o["sweeps"])

    def compute_spectrum(self, nseg=32, region=0, sweeps=0, show=True):
        d, ch = self.data, self.active_ch
        segs = self._region_segments(region, sweeps)
        if not segs:
            return None
        if self._too_big(sum(b - a for _, a, b in segs)):
            return None
        spectra = [power_spectrum(d.scaled(ch, a, b), d.fs, nseg) for _, a, b in segs if b - a >= 16]
        if not spectra:
            return None
        L = min(len(f) for f, _ in spectra)
        f = spectra[0][0][:L]
        psd = np.mean([p[:L] for _, p in spectra], axis=0)
        if show:
            u = self.abf.adcUnits[ch]
            self._show_graph(GraphWindow(f"功率谱 — {os.path.basename(d.path)}", "频率 (Hz)", f"PSD ({u}²/Hz)",
                                         f[1:], psd[1:], parent=self.window(), style="line", logx=True, logy=True))
        return f, psd

    def _show_graph(self, win):
        win.show()
        self._graphs = [g for g in getattr(self, "_graphs", []) if g.isVisible()] + [win]

    def _set_average(self, on):
        self.show_average = on
        self._redraw_curves()
        if on and not self._multi():
            self.status.emit("平均只在叠加显示多条 sweep 时画（Enter / O）", 2500)

    def average_trace(self, ch):
        """显示中的 sweep 的逐点平均（按最短的 sweep 截齐），结果缓存。"""
        d = self.data
        shown = tuple(self.shown_sweeps())
        key = (ch, shown)
        if getattr(self, "_avg_key", None) != key:
            n = int(min(d.sweep_lens[list(shown)]))
            acc = np.zeros(n, dtype=np.float64)
            for s in shown:
                s0 = int(d.sweep_starts[s])
                acc += d.raw[s0:s0 + n, ch]
            self._avg = (acc / len(shown) * d.gain[ch] + d.offset[ch]).astype(np.float32)
            self._avg_key = key
        return self._avg

    def save_average(self):
        if not self._multi():
            self.status.emit("先叠加显示要平均的 sweep（Enter / O，或“选择 sweep…”）", 3000)
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "存平均为 CSV", os.path.splitext(self.data.path)[0] + "_average.csv", "CSV (*.csv)")
        if not path:
            return
        d = self.data
        chans = [ch for ch, cb in enumerate(self.ch_checks) if cb.isChecked()]
        cols = [self.average_trace(ch) for ch in chans]
        n = min(len(c) for c in cols)
        arr = np.column_stack([np.arange(n) / d.fs] + [c[:n] for c in cols])
        head = "time (s)," + ",".join(f"{self.names[ch]} ({self.abf.adcUnits[ch]})" for ch in chans)
        np.savetxt(path, arr, delimiter=",", header=head, comments="", fmt="%.7g")
        self.status.emit(f"已保存 {len(self.shown_sweeps())} 条 sweep 的平均：{path}", 4000)

    def cursor_properties(self, k=None):
        dlg = CursorDialog(self, k or self.active_cursor or 1, self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        mv = dlg.move()
        if mv is None:
            return
        c, kind, rel, amount, keep = mv
        if rel:
            self._last_move = (c, kind, amount, keep)
        self._do_move(c, kind, rel, amount, keep)

    def repeat_move(self, sign=1):
        """F4 / ⇧F4：重复上一次相对移动（Cursor 属性里设的），⇧ 反方向。"""
        if self._last_move is None:
            self.status.emit("先在 Cursor 属性（双击 cursor）里做一次“相对”移动，之后 F4 重复", 3000)
            return
        c, kind, amount, keep = self._last_move
        self._do_move(c, kind, True, sign * amount, keep)

    @view_step
    def _do_move(self, c, kind, rel, amount, keep):
        d = self.data
        pos = self.cursor_pos.get(c)
        if pos is None:
            pos = sum(self.plots[0].vb.viewRange()[0]) / 2
        if kind == "time":
            x = pos + amount if rel else amount
        elif kind == "sample":
            s0, n, _ = self._segments()[0]
            x = float(self._index_t(self._index_at(pos) + amount if rel else s0 + amount, s0))
        else:
            n = len(self.abf.tagComments)
            if not n:
                return
            i = int(self._cursor_tag.get(c, -1) + amount) if rel else int(amount) - 1
            if not 0 <= i < n:
                self.status.emit("没有这个 tag", 2000)
                return
            self._cursor_tag[c] = i
            if not self.continuous and d.sweep_count > 1:
                self.set_sweep(d.tag_pos[i][0])
            x = self._tag_x(i)
            if x is None:
                return
        self._set_active_cursor(c)
        self.move_cursor_to(c, x, keep_in_view=keep)

    def go_to_cursor(self):
        """Clampfit 的 Go to Cursor：把视野移到选中的 cursor（选几个就让它们都在视野里），X 缩放不变。"""
        keys = [k for k in CURSOR_STYLE if self.cursor_pos.get(k) is not None]
        if not keys:
            self.status.emit("还没有放 cursor", 2000)
            return
        xu, xk = self.xunit()
        rows = [(f"Cursor {k}", f"{self.cursor_pos[k] * xk:.6g}", fmt_time(self.cursor_pos[k])) for k in keys]
        dlg = ListPickDialog("转到 cursor (Go to Cursor)", ["Cursor", f"时间 ({xu})", ""], rows, multi=True, parent=self)
        if dlg.exec() != QtWidgets.QDialog.Accepted or not dlg.rows():
            return
        self.show_cursors([keys[i] for i in dlg.rows()])

    @view_step
    def show_cursors(self, keys):
        xs = [self.cursor_pos[k] for k in keys]
        x0, x1 = self.plots[0].vb.viewRange()[0]
        w = x1 - x0
        lo, hi = min(xs), max(xs)
        if hi - lo <= 0.9 * w:
            c = (lo + hi) / 2
            self.plots[0].setXRange(c - w / 2, c + w / 2, padding=0)
        else:
            m = 0.05 * (hi - lo)
            self.plots[0].setXRange(lo - m, hi + m, padding=0)
        if len(keys) == 1:
            self._set_active_cursor(keys[0])

    def go_to_tag(self):
        a = self.abf
        n = len(a.tagComments)
        if not n:
            self.status.emit("这个文件没有 tag", 2000)
            return
        types = getattr(getattr(a, "_tagSection", None), "nTagType", None) or \
            getattr(getattr(a, "_headerV1", None), "nTagType", None) or []
        rows = []
        for i in range(n):
            sw = self.data.tag_pos[i][0] + 1 if self.data.sweep_count > 1 else ""
            ty = TAG_TYPES.get(types[i], str(types[i])) if i < len(types) and types[i] is not None else ""
            rows.append((i + 1, sw, f"{a.tagTimesSec[i]:.4f}", ty, a.tagComments[i]))
        dlg = ListPickDialog("转到 tag (Go to Tag)", ["Tag #", "Sweep #", "时间 (s)", "类型", "注释"], rows,
                             copy=True, parent=self)
        if self._current_tag is not None:
            dlg.table.selectRow(self._current_tag)
        if dlg.exec() == QtWidgets.QDialog.Accepted and dlg.rows():
            self.jump_to_tag(dlg.rows()[0])

    def _cursor_menu(self, k, pos):
        m = QtWidgets.QMenu(self)
        k = k or 1
        m.addAction(f"Cursor {k} 属性 / 移动到…（双击）", lambda: self.cursor_properties(k))
        m.addAction("转到 cursor…（Go to Cursor）", self.go_to_cursor)
        m.addAction("把 cursor 拉到视野内（⇧ + 单击）", self.bring_cursors)
        m.addAction("把这个 cursor 放到视野中间", lambda: self.move_cursor_to(k, sum(self.plots[0].vb.viewRange()[0]) / 2))
        m.addSeparator()
        a = m.addAction("Cursor 数值框", self.toggle_cursor_boxes)
        a.setCheckable(True)
        a.setChecked(self.cursor_boxes)
        a = m.addAction("显示 cursor 竖线（0）", self.toggle_cursors)
        a.setCheckable(True)
        a.setChecked(self.cursors_on)
        m.addAction("复制 cursor 读数（⇧⌘C）", self.copy_readout)
        m.exec(pos)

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
            k = self.xunit()[1]
            lo, hi = float(self.x_min.text()) / k, float(self.x_max.text()) / k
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
            k = self.xunit()[1]
            self.x_min.setText(f"{x0 * k:.6g}")
            self.x_max.setText(f"{x1 * k:.6g}")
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
            self.set_sweep(self.data.tag_pos[i][0])
        x = self._tag_x(i)
        if x is None:
            return
        self.plots[0].setXRange(x - w / 2, x + w / 2, padding=0)
        self._current_tag = i
        self._draw_tags()
        self.tag_list.setCurrentRow(i)
        self.status.emit(f"Tag {i + 1}: {a.tagComments[i]}  @ {a.tagTimesSec[i]:.3f} s", 4000)

    def next_tag(self, k):
        n = len(self.abf.tagComments)
        if not n:
            self.status.emit("这个文件没有 tag", 2000)
            return
        cur = self._current_tag if self._current_tag is not None else (-1 if k > 0 else n)
        self.jump_to_tag(int(np.clip(cur + k, 0, n - 1)))

    def _reference_tag(self, x0, x1):
        """对齐跳 tag 的参照：当前 tag 在视野里就用它，否则用视野里离中间最近的 tag；视野里没有 tag 返回 None。"""
        c = self._current_tag
        if c is not None and c < len(self.abf.tagComments):
            x = self._tag_x(c)
            if x is not None and x0 <= x <= x1:
                return c
        mid, best = (x0 + x1) / 2, None
        for i in range(len(self.abf.tagComments)):
            x = self._tag_x(i)
            if x is not None and x0 <= x <= x1 and (best is None or abs(x - mid) < best[0]):
                best = (abs(x - mid), i)
        return None if best is None else best[1]

    @view_step
    def step_tag_aligned(self, k):
        """N / ⇧N：跳到下一个 / 上一个 tag，并让它停在当前 tag 在屏幕上的位置（缩放不变），
        方便逐个刺激比较波形。视野里的 cursor 跟着一起移，读数对着同一段相对位置。"""
        n = len(self.abf.tagComments)
        if not n:
            self.status.emit("这个文件没有 tag", 2000)
            return
        x0, x1 = self.plots[0].vb.viewRange()[0]
        ref = self._reference_tag(x0, x1)
        if ref is None:  # 视野里没有 tag：退回普通的跳 tag（居中）
            self.next_tag(k)
            return
        j = ref + k
        if not 0 <= j < n:
            self.status.emit("已经是最后一个 tag" if k > 0 else "已经是第一个 tag", 1500)
            return
        xr = self._tag_x(ref)
        if not self.continuous and self.data.sweep_count > 1:
            self.set_sweep(self.data.tag_pos[j][0])
        xj = self._tag_x(j)
        if xj is None:
            return
        dx = xj - xr
        self.plots[0].setXRange(x0 + dx, x1 + dx, padding=0)
        lo, hi = self._x_extent()
        for c, t in list(self.cursor_pos.items()):
            if t is not None and x0 <= t <= x1:
                self._set_cursor(c, float(np.clip(t + dx, lo, hi)))
        self._refresh_cursor_visibility()
        self._schedule_readout()
        self._current_tag = j
        self._draw_tags()
        self.tag_list.setCurrentRow(j)
        a = self.abf
        self.status.emit(f"Tag {j + 1} / {n}: {a.tagComments[j]}  @ {a.tagTimesSec[j]:.3f} s（Δ {dx:.4g} s）", 4000)

    def _on_mouse(self, p, pos):
        if not p.sceneBoundingRect().contains(pos):
            return
        mp = p.vb.mapSceneToView(pos)
        self.mouse_x = mp.x()
        if p in self.plots:
            ch = self.plots.index(p)
            u = self.abf.adcUnits[ch]
            v = self.data.value(ch, self._index_at(mp.x()))
            xu, xk = self.xunit()
            self.status.emit(f"t = {mp.x() * xk:.6g} {xu}    鼠标 Y = {mp.y():.5g} {u}    数据 = {fmt(v)} {u}", 0)
        else:
            xu, xk = self.xunit()
            self.status.emit(f"t = {mp.x() * xk:.6g} {xu}    Cmd = {mp.y():.5g}", 0)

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
        for t in (self._redraw_timer, self._readout_timer, self._settle_timer, self._ov_timer, self._approx_timer):
            t.stop()
        self.data.close()


# ================================================================ 多文档区
class DocWindow(QtWidgets.QMdiSubWindow):
    """一个文件一个子窗口。点关闭按钮时先交给主窗口处理（要释放数据），主窗口再真正关掉。"""

    def __init__(self, area):
        super().__init__()
        self._area = area
        self.allow_close = False
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)

    def closeEvent(self, ev):
        if self.allow_close:
            return super().closeEvent(ev)
        ev.ignore()
        # 推迟一下：在 closeEvent 里面再 close() 同一个窗口会被 Qt 忽略
        QtCore.QTimer.singleShot(0, self._request_close)

    def _request_close(self):
        i = self._area.indexOf(self.widget())
        if i >= 0:
            self._area.tabCloseRequested.emit(i)


class DocArea(QtWidgets.QMdiArea):
    """多文档区（Clampfit 每个文件一个分析窗口）：默认是标签页（Mac 习惯），窗口菜单里可以切换成
    层叠 / 平铺 / 横排 / 竖排，方便几个文件并排对比。对外提供和 QTabWidget 一样的几个方法。"""

    currentChanged = QtCore.Signal(int)
    tabCloseRequested = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.setActivationOrder(QtWidgets.QMdiArea.CreationOrder)
        self.setBackground(QtGui.QBrush(QtGui.QColor("#9aa1ab")))
        self.set_mode("tabs")
        self.subWindowActivated.connect(self._activated)

    def _activated(self, sw):
        if sw is not None:  # 整个程序失去焦点时会发 None，忽略
            self.currentChanged.emit(self.currentIndex())

    def _subs(self):
        return self.subWindowList(QtWidgets.QMdiArea.CreationOrder)

    def set_mode(self, mode):
        self.mode = mode
        if mode == "tabs":
            self.setViewMode(QtWidgets.QMdiArea.TabbedView)
            self.setDocumentMode(True)
            self.setTabsClosable(True)
            self.setTabsMovable(False)
            for sw in self._subs():
                sw.showMaximized()
            return
        self.setViewMode(QtWidgets.QMdiArea.SubWindowView)
        subs = self._subs()
        for sw in subs:
            sw.showNormal()
        if mode == "cascade":
            self.cascadeSubWindows()
        elif mode == "tile":
            self.tileSubWindows()
        elif subs:
            r, n = self.viewport().rect(), len(subs)
            for i, sw in enumerate(subs):
                if mode == "rows":  # 上下排（每个占满宽度）
                    h = r.height() // n
                    sw.setGeometry(0, i * h, r.width(), h)
                else:               # 左右排
                    w_ = r.width() // n
                    sw.setGeometry(i * w_, 0, w_, r.height())
        cur = self.currentSubWindow()
        if cur is not None:
            self.setActiveSubWindow(cur)

    # ---- QTabWidget 风格的接口
    def count(self):
        return len(self._subs())

    def widget(self, i):
        subs = self._subs()
        return subs[i].widget() if 0 <= i < len(subs) else None

    def indexOf(self, w):
        for i, sw in enumerate(self._subs()):
            if sw.widget() is w:
                return i
        return -1

    def currentIndex(self):
        sw = self.currentSubWindow()
        subs = self._subs()
        return subs.index(sw) if sw in subs else (0 if subs else -1)

    def currentWidget(self):
        return self.widget(self.currentIndex())

    def setCurrentIndex(self, i):
        subs = self._subs()
        if 0 <= i < len(subs):
            self.setActiveSubWindow(subs[i])
            self.currentChanged.emit(i)

    def setCurrentWidget(self, w):
        self.setCurrentIndex(self.indexOf(w))

    def addTab(self, w, title):
        sw = DocWindow(self)
        sw.setWidget(w)
        sw.setWindowTitle(title)
        self.addSubWindow(sw)
        if self.mode == "tabs":
            sw.showMaximized()
        else:
            sw.show()
            sw.resize(max(self.viewport().width() * 3 // 4, 600), max(self.viewport().height() * 3 // 4, 400))
        return self._subs().index(sw)

    def replaceWidget(self, i, w, title):
        """F8 换文件：同一个子窗口里换内容，位置和大小不变。返回旧的 widget。"""
        sw = self._subs()[i]
        old = sw.widget()
        old.setParent(None)
        sw.setWidget(w)
        sw.setWindowTitle(title)
        return old

    def removeTab(self, i):
        subs = self._subs()
        if not 0 <= i < len(subs):
            return
        sw = subs[i]
        w = sw.widget()
        if w is not None:
            w.setParent(None)  # 数据由主窗口释放
        sw.allow_close = True
        sw.close()

    def tabText(self, i):
        subs = self._subs()
        return subs[i].windowTitle() if 0 <= i < len(subs) else ""

    def setTabToolTip(self, i, tip):
        subs = self._subs()
        if 0 <= i < len(subs):
            subs[i].setToolTip(tip)


# ================================================================ 主窗口
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        # 测试时用 ABFVIEW_SETTINGS 换一个设置文件，免得改掉自己平时用的设置
        self.settings = QtCore.QSettings("jonway", os.environ.get("ABFVIEW_SETTINGS", "abfview"))
        self.quiet_errors = False  # --selftest：出错打印到终端，不弹模态框卡住
        self.tabs = DocArea()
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
        QtWidgets.QApplication.instance().installEventFilter(self)  # 按住空格 = 拖动平移（手形光标）
        mode = self.settings.value("window_mode", "tabs")
        if mode in ("tabs", "cascade", "tile", "rows", "cols") and mode != "tabs":
            self.tabs.set_mode(mode)
        self.results = None
        self.show_panel = self.settings.value("show_panel", "false") in (True, "true")
        FileView.show_panel_default = self.show_panel
        self._build_menus()
        self.info_label = QtWidgets.QLabel()
        self.info_label.setStyleSheet("color: #333; font-size: 11px; padding-right: 8px;")
        self.statusBar().addPermanentWidget(self.info_label)

        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1450, 880)

    def view(self):
        return self.tabs.currentWidget()

    def _build_menus(self):
        """菜单栏：和 Clampfit 分析窗口一样是 文件 / 编辑 / 视图 / 分析 / 工具 / 窗口 / 帮助。
        快捷键都挂在菜单项上（菜单里能看到），另有几个别名键用 QShortcut。"""
        mb = self.menuBar()
        self._check_actions = []  # (action, fn(view) -> bool)
        self._view_actions = []   # 没有打开文件时变灰

        def v(method, *args):
            def f():
                w = self.view()
                if w is not None:
                    getattr(w, method)(*args)
            return f

        def act(menu, text, fn, key=None, check=None, alias=(), needs_view=True, role=None):
            a = QtGui.QAction(text, self)
            if key:
                a.setShortcut(QtGui.QKeySequence(key))
            a.triggered.connect(lambda *_: (fn(), self._sync_checks()))
            if check is not None:
                a.setCheckable(True)
                self._check_actions.append((a, check))
            if role is not None:
                a.setMenuRole(role)
            menu.addAction(a)
            self.addAction(a)
            if needs_view:
                self._view_actions.append(a)
            for k in alias:
                self._alias(k, fn)
            return a

        m = mb.addMenu("文件")
        act(m, "打开…", self.open_dialog, QtGui.QKeySequence.Open, needs_view=False)
        self.recent_menu = m.addMenu("最近打开")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        act(m, "关闭", lambda: self.close_tab(self.tabs.currentIndex()), QtGui.QKeySequence.Close)
        m.addSeparator()
        act(m, "下一个数据文件", lambda: self.step_file(+1), "F8", alias=("]",))
        act(m, "上一个数据文件", lambda: self.step_file(-1), "Shift+F8", alias=("[",))
        m.addSeparator()
        act(m, "文件头信息…", v("show_header"), "I", alias=("Alt+Return",))
        act(m, "导出图片…", v("export_image"), "Ctrl+E")
        act(m, "导出为 ATF（Clampfit 文本）…", v("export_atf"))
        act(m, "存成 ABF（当前通道）…", v("save_abf"), "Ctrl+S")
        act(m, "存平均为 CSV…", v("save_average"))
        m.addSeparator()
        act(m, "打印…", self.print_view, QtGui.QKeySequence.Print)
        act(m, "退出", self.close, QtGui.QKeySequence.Quit, needs_view=False, role=QtGui.QAction.QuitRole)

        m = mb.addMenu("编辑")
        self.act_undo = act(m, "撤销视图（上一视图）", v("undo_view"), QtGui.QKeySequence.Undo)
        self.act_redo = act(m, "重做视图", v("redo_view"), QtGui.QKeySequence.Redo)
        m.addSeparator()
        act(m, "复制图像", v("copy_image"), QtGui.QKeySequence.Copy)
        act(m, "复制 cursor 读数", v("copy_readout"), "Ctrl+Shift+C")

        m = mb.addMenu("视图")
        act(m, "切换 Sweep / 连续显示", v("toggle", "cont"), "T", check=lambda w: w.continuous)
        dm = m.addMenu("数据显示 (Data Display)")
        for mode, text in (("sweeps", "Sweep (Sweeps)"), ("continuous", "连续，按真实时间 (Continuous)"),
                           ("concat", "拼接，首尾相接 (Concatenated)")):
            act(dm, text, v("set_display_mode", mode), check=lambda w, mode=mode: w.display_mode() == mode)
        m.addSeparator()
        act(m, "上一个 sweep", v("step", -1), ",", alias=("<",))
        act(m, "下一个 sweep", v("step", +1), ".", alias=(">",))
        act(m, "第一个 sweep", v("first_sweep"), "Home")
        act(m, "最后一个 sweep", v("last_sweep"), "End")
        act(m, "切换 sweep 列表（Enter）", v("toggle_sweep_list"))
        act(m, "叠加多条 sweep", v("toggle", "overlay"), "O", check=lambda w: w.overlay)
        act(m, "选择 sweep…", v("select_sweeps"), "Ctrl+Shift+S")
        act(m, "隐藏当前 sweep", v("hide_sweep"), "Backspace", alias=("Delete",))
        act(m, "显示全部 sweep", v("show_all_sweeps"))
        act(m, "错开排列 (Distribute Traces)…", v("distribute_dialog"))
        m.addSeparator()
        act(m, "上一个通道", v("cycle_signal", -1), "Shift+PgUp")
        act(m, "下一个通道", v("cycle_signal", +1), "Shift+PgDown")
        m.addSeparator()
        z = m.addMenu("缩放")
        act(z, "全部 Y 自动 (Auto Scale All Y)", v("fit_y"), "Y")
        act(z, "全部满量程 (Full Scale All)", v("full_scale_all"), "Shift+A")
        act(z, "X 全程 (Full Scale X)", v("fit_x"), "X")
        act(z, "全局适配", v("auto_all"), "A")
        act(z, "缩放到 cursor 之间", v("zoom_between_cursors"), "B")
        z.addSeparator()
        act(z, "X 放大", v("zoom_x", 0.5), "Up")
        act(z, "X 缩小", v("zoom_x", 2.0), "Down")
        act(z, "当前通道 Y 放大", v("zoom_y", 0.5), "Shift+Up")
        act(z, "当前通道 Y 缩小", v("zoom_y", 2.0), "Shift+Down")
        act(z, "当前通道 Y 上移", v("pan_y", +1), "PgUp", alias=("Alt+Up",))
        act(z, "当前通道 Y 下移", v("pan_y", -1), "PgDown", alias=("Alt+Down",))
        act(z, "X 左移", v("pan_x", -1), "Alt+Left")
        act(z, "X 右移", v("pan_x", +1), "Alt+Right")
        z.addSeparator()
        act(z, "框选缩放（绘图区拖动）", v("toggle_rect"), "Z", check=lambda w: w.rect_mode)
        act(z, "Y 跟随", v("toggle_follow"), "F", check=lambda w: w.y_follow)
        m.addSeparator()
        act(m, "刺激命令波形", v("toggle", "cmd"), "C", check=lambda w: w.show_cmd)
        act(m, "缩略图拉条", v("toggle_overview"), "V", check=lambda w: w.show_overview)
        act(m, "信息面板", self.toggle_panel, "P", check=lambda w: self.show_panel)
        act(m, "网格线", lambda: self.view() and self.view().set_grid(not self.view().show_grid),
            check=lambda w: w.show_grid)
        act(m, "Clampfit 配色（当前 sweep 红、其余黑）",
            lambda: self.view() and self.view().set_color_mode(
                "channel" if self.view().color_mode == "clampfit" else "clampfit"),
            check=lambda w: w.color_mode == "clampfit")
        m.addSeparator()
        act(m, "窗口属性…", v("window_properties"))
        act(m, "刷新", v("_redraw_curves"), "F5")

        m = mb.addMenu("分析")
        act(m, "统计 (Statistics)…", v("statistics"), "Ctrl+Shift+T")
        act(m, "Quick I-V (Quick Graph)…", v("quick_iv"), "Ctrl+Shift+I")
        act(m, "拟合 (Fit)…", v("fit_dialog"), "Ctrl+Shift+F")
        act(m, "阈值检测 (Threshold Search)…", v("event_dialog"), "Ctrl+Shift+E")
        act(m, "清除拟合曲线 / 事件标记", v("clear_fits"))
        m.addSeparator()
        act(m, "全点直方图 (Histogram)…", v("histogram_dialog"))
        act(m, "功率谱 (Power Spectrum)…", v("spectrum_dialog"))
        act(m, "叠加 sweep 的平均曲线（绿色）", v("toggle_average"), check=lambda w: w.show_average)
        m.addSeparator()
        act(m, "平均 sweep → 新窗口 (Average Traces)", v("average_to_window"))
        act(m, "基线校正 → 新窗口 (Adjust Baseline)…", v("adjust_baseline"))
        act(m, "滤波 → 新窗口 (Filter)…", v("filter_dialog"))
        act(m, "减对照 → 新窗口 (Subtract Control)…", v("subtract_control"))
        act(m, "通道 / 文件运算 → 新窗口 (Arithmetic)…", v("arithmetic_dialog"))
        m.addSeparator()
        act(m, "结果窗口", self.show_results, needs_view=False)

        m = mb.addMenu("工具")
        c = m.addMenu("Cursors")
        for k in CURSOR_STYLE:
            act(c, f"选中 cursor {k}", v("select_cursor", k), str(k))
        for k in CURSOR_STYLE:
            act(c, f"cursor {k} 放到鼠标处", v("place_cursor", k), f"Alt+{k}", alias=(f"Meta+{k}",))
        c.addSeparator()
        act(c, "取消选中 cursor", v("clear_cursor_focus"), "Esc")
        act(c, "显示 cursor 竖线", v("toggle_cursors"), "0", check=lambda w: w.cursors_on, alias=("K",))
        act(c, "Cursor 数值框", v("toggle_cursor_boxes"), check=lambda w: w.cursor_boxes)
        c.addSeparator()
        act(c, "Cursor 属性 / 移动到…", v("cursor_properties"))
        act(c, "重复上次相对移动", v("repeat_move", 1), "F4")
        act(c, "反向重复", v("repeat_move", -1), "Shift+F4")
        act(c, "转到 cursor…", v("go_to_cursor"))
        act(c, "把 cursor 拉到视野内", v("bring_cursors"))
        c.addSeparator()
        act(c, "追加 cursor 读数到结果 (Append Cursors)", v("write_cursors", True), "F9")
        act(c, "覆盖写入 cursor 读数 (Write Cursors)", v("write_cursors", False), "Shift+F9")
        act(m, "转到 tag…", v("go_to_tag"), "Ctrl+Shift+G")
        act(m, "下一个 tag", v("next_tag", +1), "G")
        act(m, "上一个 tag", v("next_tag", -1), "Shift+G")
        act(m, "下一个 tag，停在同一屏幕位置", v("step_tag_aligned", +1), "N")
        act(m, "上一个 tag，停在同一屏幕位置", v("step_tag_aligned", -1), "Shift+N")

        self.window_menu = mb.addMenu("窗口")
        self.window_menu.aboutToShow.connect(self._fill_window_menu)

        m = mb.addMenu("帮助")
        act(m, "快捷键和鼠标操作", self.show_help, "H", needs_view=False)
        act(m, f"关于 {APP_NAME}", self.show_about, needs_view=False, role=QtGui.QAction.AboutRole)

        for menu in mb.findChildren(QtWidgets.QMenu):
            menu.aboutToShow.connect(self._sync_checks)

        # 不在菜单里的键：方向键移动 cursor / 翻 sweep，标签页切换
        self._alias("Left", v("arrow", -1, "px"))
        self._alias("Right", v("arrow", +1, "px"))
        self._alias("Shift+Left", v("arrow", -1, "big"))
        self._alias("Shift+Right", v("arrow", +1, "big"))
        self._alias("Ctrl+Left", v("arrow", -1, "sample"))
        self._alias("Ctrl+Right", v("arrow", +1, "sample"))
        self._alias(QtGui.QKeySequence.NextChild, lambda: self._cycle_tab(+1))
        self._alias("Ctrl+F6", lambda: self._cycle_tab(+1))  # Clampfit 的 Next / Previous Window
        self._alias("Ctrl+Shift+F6", lambda: self._cycle_tab(-1))
        self._alias(QtGui.QKeySequence.PreviousChild, lambda: self._cycle_tab(-1))
        if sys.platform == "darwin":
            self._alias("Meta+Tab", lambda: self._cycle_tab(+1))
            self._alias("Meta+Shift+Tab", lambda: self._cycle_tab(-1))
        for i in range(1, 10):
            self._alias(f"Ctrl+{i}", lambda i=i: self.tabs.setCurrentIndex(min(i, self.tabs.count()) - 1))
        self._sync_checks()

    def _alias(self, key, fn):
        s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
        s.setContext(QtCore.Qt.WindowShortcut)
        s.activated.connect(fn)

    def _sync_checks(self):
        w = self.view()
        for a, get in self._check_actions:
            try:
                a.setChecked(bool(get(w)) if w is not None else False)
            except Exception:
                pass
        for a in self._view_actions:
            a.setEnabled(w is not None)
        if w is not None:
            w._update_hist_actions()

    def _fill_window_menu(self):
        m = self.window_menu
        m.clear()
        m.addAction("下一个窗口", lambda: self._cycle_tab(+1))
        m.addAction("上一个窗口", lambda: self._cycle_tab(-1))
        m.addSeparator()
        for mode, text in (("tabs", "标签页"), ("cascade", "层叠 (Cascade)"), ("tile", "平铺 (Tile)"),
                           ("rows", "上下排列"), ("cols", "左右排列")):
            a = m.addAction(text, lambda mode=mode: self.set_window_mode(mode))
            a.setCheckable(True)
            a.setChecked(self.tabs.mode == mode)
        m.addSeparator()
        for i in range(self.tabs.count()):
            a = m.addAction(self.tabs.tabText(i), lambda i=i: self.tabs.setCurrentIndex(i))
            a.setCheckable(True)
            a.setChecked(i == self.tabs.currentIndex())

    def set_window_mode(self, mode):
        self.tabs.set_mode(mode)
        self.settings.setValue("window_mode", mode)

    def toggle_panel(self):
        self.show_panel = not self.show_panel
        FileView.show_panel_default = self.show_panel
        self.settings.setValue("show_panel", self.show_panel)
        for i in range(self.tabs.count()):
            self.tabs.widget(i).panel.setVisible(self.show_panel)
        if self.show_panel and self.view() is not None:
            self.view()._update_readout(force=True)
        self._sync_checks()

    def show_results(self, rows=None, sheet="统计", columns=STAT_COLUMNS, replace=0):
        if self.results is None:
            self.results = ResultsWindow(self)
        if rows:
            self.results.add_rows(rows, sheet, columns, replace)
        self.results.show()
        self.results.raise_()

    def show_about(self):
        QtWidgets.QMessageBox.about(
            self, f"关于 {APP_NAME}",
            f"<b>{APP_NAME} {__version__}</b><br>Mac 上的 ABF 查看器，操作习惯照着 Clampfit 做。<br>"
            "感谢李硕师兄：做这个软件是他的点子。<br>"
            "<a href='https://github.com/SigmaPJ/gigaseal'>github.com/SigmaPJ/gigaseal</a>")

    def eventFilter(self, obj, e):
        """按住空格：绘图区拖动一律平移，光标变成张开的手，拖的时候握拳。输入框里的空格照常输入。"""
        t = e.type()
        if t in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease) and e.key() == QtCore.Qt.Key_Space:
            fw = QtWidgets.QApplication.focusWidget()
            typing = isinstance(fw, (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox, QtWidgets.QTextEdit,
                                     QtWidgets.QPlainTextEdit, QtWidgets.QComboBox))
            if not typing and self.isActiveWindow() and self.view() is not None:
                if not e.isAutoRepeat():
                    DataBox.set_space(t == QtCore.QEvent.KeyPress)
                return True
        elif t == QtCore.QEvent.ApplicationDeactivate and DataBox.space_pan:
            DataBox.set_space(False)  # 切到别的程序时松开，免得手形光标卡住
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        # Enter 切换只看当前 sweep ↔ 叠加全部（Clampfit 的 Toggle Sweep List）。
        # 不做成 QShortcut，免得抢走范围输入框里的回车
        w = self.view()
        if e.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and w is not None:
            w.toggle_sweep_list()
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

    def open_data(self, data):
        """把内存里的分析结果（DerivedData）开成一个新标签页。"""
        view = self._make_view(data.path, data=data)
        if view is None:
            return
        i = self.tabs.addTab(view, os.path.basename(data.path))
        self.tabs.setTabToolTip(i, data.path)
        self.stack.setCurrentWidget(self.tabs)
        self.tabs.setCurrentIndex(i)
        self.setFocus()

    PREF_KEYS = ("color_mode", "show_grid", "cursor_boxes", "show_overview", "y_follow", "rect_mode")

    def _prefs(self):
        """新打开的文件沿用上次的显示偏好（配色、网格、数值框、缩略图、Y 跟随、框选缩放）。"""
        out = {}
        for k in self.PREF_KEYS:
            v = self.settings.value("pref_" + k)
            if v is None:
                continue
            out[k] = v if k == "color_mode" else v in (True, "true")
        return out

    def _save_prefs(self, w=None):
        w = w or self.view()
        if w is None:
            return
        for k in self.PREF_KEYS:
            self.settings.setValue("pref_" + k, getattr(w, k))

    def _add_recent(self, path):
        rec = [p for p in (self.settings.value("recent") or []) if isinstance(p, str) and p != path]
        self.settings.setValue("recent", [path] + rec[:9])

    def _fill_recent_menu(self):
        m = self.recent_menu
        m.clear()
        rec = [p for p in (self.settings.value("recent") or []) if isinstance(p, str)]
        for p in rec:
            a = m.addAction(os.path.basename(p), lambda p=p: self.open_files([p]))
            a.setToolTip(p)
            a.setEnabled(os.path.exists(p))
        if rec:
            m.addSeparator()
            m.addAction("清空列表", lambda: self.settings.setValue("recent", []))
        else:
            m.addAction("（还没有）").setEnabled(False)

    def print_view(self, printer=None):
        """打印当前文件的绘图区（cursor 条 + 各通道），按纸张大小等比缩放。传入 printer 时不弹对话框。"""
        w = self.view()
        if w is None:
            return
        if printer is None:
            printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
            printer.setPageOrientation(QtGui.QPageLayout.Landscape)
            dlg = QtPrintSupport.QPrintDialog(printer, self)
            if dlg.exec() != QtWidgets.QDialog.Accepted:
                return
        pm = w.plot_area.grab()
        p = QtGui.QPainter(printer)
        r = p.viewport()
        size = pm.size().scaled(r.size(), QtCore.Qt.KeepAspectRatio)
        p.setViewport(r.x(), r.y(), size.width(), size.height())
        p.setWindow(pm.rect())
        p.drawPixmap(0, 0, pm)
        p.end()

    def _make_view(self, path, state=None, data=None):
        try:
            data = data or AbfData(path)
            if state is None:
                state = self._prefs()
            view = FileView(data, state=state)
        except Exception as ex:
            if self.quiet_errors:
                import traceback
                traceback.print_exc()
            else:
                QtWidgets.QMessageBox.critical(self, "无法打开", f"{path}\n\n{ex}")
            return None
        view.status.connect(lambda msg, ms: self.statusBar().showMessage(msg, ms))
        view.info.connect(lambda t, view=view: self.info_label.setText(t) if self.view() is view else None)
        view.prefs_changed.connect(lambda view=view: self._save_prefs(view))
        view.panel.setVisible(self.show_panel)
        if os.path.exists(path):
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
                self._add_recent(path)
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
        idx = self.tabs.indexOf(cur)
        self.tabs.replaceWidget(idx, view, files[j])
        self.tabs.setTabToolTip(idx, path)
        self.tabs.setCurrentIndex(idx)
        self._tab_changed(idx)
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
            self._sync_checks()

    def _cycle_tab(self, k):
        n = self.tabs.count()
        if n:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + k) % n)

    def _tab_changed(self, i):
        w = self.tabs.widget(i)
        if w is not None:
            self.setWindowTitle(f"{os.path.basename(w.data.path)} — {APP_NAME}")
            self.statusBar().clearMessage()
            self.info_label.setText(w.info_text())
            self.setFocus()
        else:
            self.info_label.setText("")
        self._sync_checks()

    def show_help(self):
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("快捷键和鼠标操作")
        dlg.resize(760, 720)
        lay = QtWidgets.QVBoxLayout(dlg)
        t = QtWidgets.QPlainTextEdit(HELP_TEXT)
        t.setReadOnly(True)
        f = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        f.setPointSize(12)
        t.setFont(f)
        lay.addWidget(t)
        dlg.show()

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
    if selftest:
        os.environ.setdefault("ABFVIEW_SETTINGS", "abfview-selftest")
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
                for mode in ("continuous", "concat", "continuous", "sweeps"):
                    v.set_display_mode(mode)
                    ok = ok and v.display_mode() == (mode if v.data.sweep_count > 1 else "continuous")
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
                if v.data.sweep_count > 1 and not v.continuous:
                    for _ in range(3):
                        v.toggle_sweep_list()
                    v.hide_sweep()
                    v.show_all_sweeps()
                    v.apply_distribute(True, "all", 10)
                    v.act_average.setChecked(True)
                    v.apply_distribute(False, "all", 0)
                    v.act_average.setChecked(False)
                    dd = v.compute_filter(0, 500.0, sweeps=1)
                    ok = ok and dd is not None and dd.sweep_count == v.data.sweep_count
                    w.close_tab(w.tabs.currentIndex())
                    w.tabs.setCurrentIndex(i)
                v.cycle_signal(1)
                v.select_cursor(1)
                v.arrow(1, "sample")
                v.clear_cursor_focus()
                ok = ok and bool(v.compute_statistics(sweeps=0))
            print("SELFTEST OK" if ok else "SELFTEST FAILED", flush=True)
            app.exit(0 if ok else 1)
        QtCore.QTimer.singleShot(500, run)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
