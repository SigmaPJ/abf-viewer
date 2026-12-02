# ABF Viewer — 项目说明（给 Claude Code）

用户：中文交流（简体）。目标：在 macOS 上做一个**像 Windows 版 Clampfit 一样顺手**、且非常快的 ABF 查看器。仓库公开，MIT。

## 结构（单文件 `abfview.py`）

- `AbfData`：`pyabf.ABF(path, loadData=False)` 只读文件头；数据用 `np.memmap`（shape = (npts, nch)，int16 时按 `_dataGain/_dataOffset` 缩放）。
  支持变长 sweep（`_synchArraySection.lLength`）。后台线程建多级 min/max 金字塔（基础 bin 8，每级 ×4）；
  `envelope()` 只返回屏幕像素量级的点（金字塔没建好时对可见区间现场求 min/max，不阻塞）。
  命令波形用 `abf.stimulusByChannel[ch].stimulusWaveform(sweep)`（不需要加载数据）。
- `DragAxis(pg.AxisItem)`：坐标轴鼠标交互（当前：左键拖动 = 橡皮筋拉伸 scale，Shift = 平移，双击 = 该轴自动缩放）。
- `FileView`：一个标签页 = 一个文件。左侧 `QSplitter` 竖排每个通道一个 `PlotWidget`（x 轴联动），可选命令波形面板；右侧面板（信息、sweep、通道、范围输入、cursor 读数、tag 列表）。
  曲线用 `PlotCurveItem`，`_redraw_curves()` 在 x 范围变化/尺寸变化时按可见区间重新取 envelope（QTimer 合并）。
  叠加模式把所有 sweep 拼成一条带 NaN 的曲线（`connect="finite"`）。4 根 cursor（1-2、3-4 两对），读数用 memmap 直接算。
- `MainWindow`：`QTabWidget` 标签页、窗口级快捷键（转发到当前 FileView）、拖放、`[`/`]` 换同文件夹文件并保留视图状态。
- `App`：处理 macOS `QFileOpenEvent`（Finder 双击 .abf → 新标签页）。
- `--selftest file...`：打开文件、切换各种模式、打印 `SELFTEST OK` 后退出（CI 用）。

## 测试

- 示例数据：`git clone --depth 1 https://github.com/swharden/pyABF /tmp/pyabf`，文件在 `/tmp/pyabf/data/abfs/`
  （`16d05007_vc_tags.abf` 有 tag，`14o08011_ic_pair.abf` 双通道，`16d22006_kim_gapfree.abf` gap-free，`05210017_vc_abf1.abf` ABF1）。
- `python abfview.py --selftest <files>`；无界面环境加 `QT_QPA_PLATFORM=offscreen`。
- 大文件可以用 `pyabf.abfWriter.writeABF1` 生成（600×1 s×50 kHz ≈ 60 MB）测速度；之前的基准：300 MB 文件打开 ~65 ms，重绘 <1 ms。
- 在坐标轴上模拟拖动时注意：开了 grid 的 AxisItem 的 sceneBoundingRect 会覆盖整个绘图区，要用 `vb.sceneBoundingRect()` 外侧的坐标（左轴 x = vb.left − 30）。
- 把 numpy 标量传给 `setXRange/setYRange` 前先转 `float()`（float32 会触发 pyqtgraph 的溢出警告）。

## 打包 / 发布

- `packaging/build_macos.sh`：PyInstaller → .app（写 Info.plist 的 .abf 文件类型、ad-hoc 签名）→ hdiutil 生成 dmg。
- `.github/workflows/release.yml`：推送到 main（忽略 *.md 和 docs/）时在 `macos-15`（arm64）和 `macos-15-intel` 上构建 dmg，作为 Artifacts；
  GitHub 上发布 Release（标签 `vX.Y.Z`）时自动把 dmg 附到 Release。发新版前记得改 `__version__`。

## 待做（用户 2026-12-02 提出，优先）

用户原话：“win 里面不是这个逻辑，放大缩小一定是在坐标轴上拖动一部分区域才能放大缩小的，并且有根据数据自适应显示 y 和显示全局数据等等的这种按钮，非常方便，拖动的时候是有左右的拉条可以拖动的，当然我推荐你可以用缩略图可能还更方便”

1. **坐标轴框选缩放（Clampfit 逻辑）**：在 X 轴或 Y 轴上按住左键拖出一段区间，松开后该轴缩放到这段区间；拖动过程中在图上显示半透明的选区带。
   替换掉现在的“橡皮筋拉伸”（可以保留到 Option+拖动）；Shift+拖动 平移、双击坐标轴 自动缩放 可保留。
2. **工具栏按钮**（绘图区上方）：全局显示（X 全程 + Y 适配）、Y 自适应当前可见数据、X 全程、X/Y 放大缩小、
   **上一视图（缩放历史，可撤销）**，可以加一个“Y 跟随”开关（翻 sweep 或平移时自动适配 Y）。按钮要有 tooltip 和对应快捷键。
3. **缩略图 / 拉条**：绘图区底部加一条概览图（overview），显示整条 sweep 或整个文件的全貌，
   用可拖动的区域框（`pg.LinearRegionItem`）表示当前视窗：拖动框 = 平移，拖动框的两边 = 缩放，点击概览其他位置 = 跳转过去。
   主视图范围变化时同步更新框的位置（注意防止循环触发）。可以在概览上也标出 tag。
4. 改完后更新 README 的快捷键 / 鼠标操作说明和 `HELP_TEXT`，版本号升到 0.3.0。
