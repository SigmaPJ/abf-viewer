# Gigaseal（原 ABF Viewer）— 项目说明（给 Claude Code）

用户：中文交流（简体）。目标：在 macOS 上做一个**像 Windows 版 Clampfit 一样顺手**、且非常快的 ABF 查看器。仓库公开，MIT。

0.4.2 起对外名字是 **Gigaseal**（App、dmg、bundle id `io.github.sigmapj.gigaseal`、仓库 `SigmaPJ/gigaseal`）。
源码文件名 `abfview.py`、QSettings 键（`jonway` / `abfview`）、环境变量 `ABFVIEW_SETTINGS` 故意没改：改了用户的偏好设置会丢。

## 结构（单文件 `abfview.py`）

- `AbfData`：`pyabf.ABF(path, loadData=False)` 只读文件头；数据用 `np.memmap`（shape = (npts, nch)，int16 时按 `_dataGain/_dataOffset` 缩放）。
  支持变长 sweep（`_synchArraySection.lLength`）。后台线程建多级 min/max 金字塔（基础 bin 8，每级 ×4）；
  `envelope()` 只返回屏幕像素量级的点（金字塔没建好时对可见区间现场求 min/max，不阻塞）。
  命令波形用 `abf.stimulusByChannel[ch].stimulusWaveform(sweep)`（不需要加载数据）。
- `DragAxis(pg.AxisItem)`：Clampfit 式坐标轴——左键沿轴拖出一段 = 缩放到该段（FileView 画选区带），⇧ = 平移，⌥ = 橡皮筋拉伸，
  双击 = 范围对话框，右键 = 菜单；`shape()` 只返回坐标轴本身（开 grid 时 boundingRect 盖住整个绘图区）。轴上挂 `AxisButton` 小三角。
- `DataBox(pg.ViewBox)`：⌘/Ctrl+拖动 = 区域缩放（临时切 RectMode，`showAxRect` 不留边），⇧+单击 = Bring Cursors，右键 = 中文菜单。
- `OverviewBox` + `ViewRegion`：底部缩略图和视窗框；`ViewRegion` 自己判断是否按在两边 6 px 内（不靠 pyqtgraph 的 hover 选线）。
  注意 LinearRegionItem 松手时只发 `sigRegionChangeFinished`，两个信号都要接。
- 缩放历史：`_view_changed` 把一串连续变化（拖动、滚轮）合成一步；键盘 / 按钮 / 框选这类一次性操作用 `@view_step` 各算一步。
- `FileView`：一个标签页 = 一个文件。左侧 `QSplitter` 竖排每个通道一个 `PlotWidget`（x 轴联动），可选命令波形面板；右侧面板（信息、sweep、通道、范围输入、cursor 读数、tag 列表）。
  曲线用 `PlotCurveItem`，`_redraw_curves()` 在 x 范围变化/尺寸变化时按可见区间重新取 envelope（QTimer 合并）。
  叠加模式把所有 sweep 拼成一条带 NaN 的曲线（`connect="finite"`）。4 根 cursor（1-2、3-4 两对），读数用 memmap 直接算。
- sweep 显示模型（0.4.0）：`overlay`（叠加开关）+ `overlay_all`（叠加时显示全部还是只显示 `sweep_sel`）+ `sweep_sel`（Select Sweeps / ⌫ 隐藏）。
  `shown_sweeps()` 给出正在画的 sweep，`_nav_sweeps()` 给出 , . 能走到的；列表模式下当前 sweep 必须在列表里（`_ensure_active_listed`）。
  `dist` = Distribute Traces 每个通道的间距（只影响显示）；`active_ch` = 当前通道（信号栏深灰，键盘 Y 缩放 / 平移、缩略图、统计默认用它）。
- Cursor（0.4.0）：每根 cursor 有一组 InfiniteLine（cursor 条里带三角 marker 的一根 + 每个绘图区一根，绘图区里的带 InfLineLabel 做数值框）。
  `active_cursor` = 有焦点的 cursor（方向键移动），Esc / 单击绘图区取消。`CursorDialog` = Move To，`_last_move` 给 F4。
- `DerivedData(AbfData)`：分析结果放内存（float32，gain=1），平均 / 基线校正 / 滤波 / 减对照都生成它，`MainWindow.open_data()` 开新标签页。
  `write_abf1()` 自己写 ABF1（int16，缩放按数据范围；pyabf 读不了 float ABF1），`write_atf()` 写 ATF。
- `AbfData.close()`：后台线程还在建金字塔时不能关 memmap（会段错误），交给线程结束时关。
- 拟合：`fit_curve()` 用 variable projection（τ 固定时 A、C 线性最小二乘）+ 自带的 `_nelder_mead`，不依赖 scipy。
  结果窗口 `ResultsWindow` 分页（统计 / 拟合）。
- 分析：`segment_stats()` 是纯函数（方便测）；`compute_statistics()` 生成结果行，`ResultsWindow` 显示；`average_trace()` 缓存平均。
- `DocArea(QMdiArea)`：多文档区，对外是 QTabWidget 那套接口（count / widget / currentIndex / addTab / removeTab…），
  所以 `MainWindow.tabs` 名字没改。`DocWindow.closeEvent` 先 ignore 再推迟交给 `close_tab`（要释放数据）；F8 用 `replaceWidget` 原地换。
- `MainWindow`：菜单栏（文件 / 编辑 / 视图 / 分析 / 工具 / 窗口 / 帮助，快捷键挂在 QAction 上，别名键用 `_alias` 的 QShortcut——
  同一个键不能既是菜单快捷键又是 QShortcut，否则两边都不触发）、`QTabWidget` 标签页、拖放、`[`/`]` 换同文件夹文件并保留视图状态。
  Enter 不做成快捷键（会抢走输入框的回车），在 `keyPressEvent` 里处理。右侧信息面板默认隐藏（P），状态存 QSettings。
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
- 图标（0.4.4）：`packaging/make_icons.py` 用 QPainter 画 `assets/icon.png`（App：微电极触膜 + 封接点发亮）和 `assets/abf_doc.png`
  （.abf 文档：白色文档页 + App 图标 + “ABF”）。打包时转成 icns，`abf_doc.icns` 放进 Resources，
  `CFBundleTypeIconFile` / `UTTypeIconFile` 指向它，Gigaseal 是默认程序时 Finder 里 .abf 就显示这个图标。
- `.github/workflows/release.yml`：推送到 main（忽略 *.md 和 docs/）时在 `macos-15`（arm64）和 `macos-15-intel` 上构建 dmg，作为 Artifacts；
  GitHub 上发布 Release（标签 `vX.Y.Z`）时自动把 dmg 附到 Release。发新版前记得改 `__version__`。

## Clampfit 参考

- 用户本地有 pCLAMP 11.2.2 安装包（`/Volumes/NERCN电生理/常用软件/pCLAMP_11_2_2.exe`）。`7zz e` 能直接解出
  `data/OFFLINE/3E319FE2/FF14AB17/clampfit.chm`，再 `7zz x` 得到 HTML 帮助；最有用的是
  `Analysis_Window_Shortcuts.htm`（各区域鼠标操作）和 `Keyboard_and_Mouse_Shortcuts.htm`（快捷键表）。
- 只做静态分析，对齐操作习惯；不要把 Molecular Devices 的图标 / 图片 / 文本放进这个公开仓库。

## 已完成（0.3.0，2026-12-02）

坐标轴拖选缩放、⌘+拖动区域缩放、▲▼◀▶ 轴按钮、工具栏（上一视图 / 满量程 / X 全程 / Y 自动 / 全局适配 / ×2 / cursor 之间 / Y 跟随 / 框选 / 缩略图）、
缩放历史、底部缩略图拉条、Clampfit 快捷键（, . Enter 0 F8 PgUp/PgDn）、Y 自动按 Clampfit 的 90% 占满。

## 已完成（0.4.0，2026-12-03）

Clampfit 式菜单栏和图标工具栏（图标是 `_icon_painter` 用 QPainter 自己画的）、cursor 条、信号栏、红 / 黑配色、单击选 sweep、
Toggle Sweep List、Hide Sweep、Select Sweeps、Distribute Traces、拼接分隔线、当前通道、cursor 焦点 + 方向键、数值框、Cursor 属性 / F4、
Go to Cursor、Go to Tag、窗口属性、统计 + 结果窗口、平均 sweep、复制图像。
之后同一晚又加了：拟合、阈值检测、全点直方图、功率谱、Quick I-V、平均 / 基线 / 滤波 / 减对照 / 通道文件运算（新窗口）、
ATF / ABF 导出、打印、最近打开、偏好记忆、MDI 层叠 / 平铺、episodic 用 ms、打开即叠加全部 sweep。
修了：关闭正在建金字塔的文件段错误、平直曲线画成虚线、上千 tag 打开慢、外接盘冷打开慢、超大区间分析吃内存。
在用户 `/Volumes/NERCN电生理/` 的真实数据上（全部是单通道；gap-free / episodic；int16 和 float32）抽 55 个文件跑过全套操作，0 错误。

## 已完成（0.4.1，2026-12-03）

- 视图 ▸ 数据显示：Sweep / 连续（Continuous，按真实时间、sweep 之间留空）/ 拼接（Concatenated）。
  `AbfData._acq_starts()` 从 synch array 读每条 sweep 的开始时间（ABF2：`lStart × fSynchTimeUnit µs`，单位为 0 时按样点；
  ABF1：pyabf 不解析，直接读 `lSynchArrayPtr` 处的 int32 对），`_init_timing()` 得到 `sweep_times`、`has_gaps`、`tag_pos`。
  FileView 里连续显示的“横坐标 ↔ 样点号”统一走 `_t2i` / `_i2t`（以及 `_t_index` / `_index_t`，sweep 显示时退化成 t×fs）；
  `_cont_envelope` 按真实时间时每条可见 sweep 取一段、中间 NaN 断开。没有空档的文件走原来的拼接路径。
- pyabf 的 `tagSweeps` = tag 时间 ÷ sweep 长度，sweep 之间有空档时会指到不存在的 sweep；现在 tag 一律用 `data.tag_pos`。
- F9 / ⇧F9（Append / Write Cursors）写到结果窗口 “Cursors” 页；⌘F6 / ⇧⌘F6 切窗口；⌥↩ 文件头信息。
- N / ⇧N（`step_tag_aligned`）：跳到下一个 / 上一个 tag，并让它停在当前 tag 的屏幕位置（缩放不变，视野里的 cursor 跟着平移）。
  用户的数据里 tag 几乎全是 External tag（刺激触发），用来逐个刺激比较波形。测试：`tests/tag_align_test.py . <有 tag 的 abf>...`。
- 用户的 426 个 episodic 文件里 265 个 sweep 之间有空档。测试：`tests/continuous_test.py . <pyABF 的 data/abfs 目录>`。

## 已完成（0.4.3，2026-12-03）

- 滚轮 / 触控板改成平移（用户要求，不再缩放）：`wheel_pan()`，上下 = Y（鼠标所在通道），左右或 ⇧+滚轮 = X；
  在坐标轴上滚只动该轴；⌘ / Ctrl + 滚轮（`ZOOM_MODS`）才是原来的缩放。
- 按住空格拖动 = 平移（框选模式下也是），光标张开的手 / 拖动时握拳：`MainWindow.eventFilter` 抓空格（输入框里不抓），
  `DataBox.set_space` / `set_hand` 用 override cursor；普通平移拖动也会握拳。
- ⌥↑↓ = 当前通道 Y 平移（Mac 笔记本没有 PgUp / PgDn），⌥←→ = X 平移 1/4 屏。测试：`tests/wheel_pan_test.py . <file.abf>`。
- README 致谢 / 关于框：李硕师兄（做这个软件是他的点子）。

## 已完成（0.4.5，2026-12-04）

- 坐标轴 ▲▼ ◀▶ 按钮（`AxisButton`）放大成 22×20 的圆角小方块，整块都能点；Y 轴的 ▲▼ 放在坐标轴栏垂直正中（用户要求）。
  `AXIS_WIDTH` 74 → 104，给按钮和 7 个字符的刻度数字留位置。测试：`tests/axis_button_test.py . <file.abf>`
  （用 `generateDrawSpecs` 取 pyqtgraph 实际排好的刻度文字位置检查不重叠）。

## 可以继续做

- Analyze 菜单的其余部分：模板匹配的事件检测（现在只有阈值检测 `detect_events`）、更多拟合函数（Boltzmann 等）。
- 交互测试：`QT_QPA_PLATFORM=offscreen python tests/interact_test.py . <file.abf> [<big.abf>]`（QTest 模拟真实鼠标，含 hover 预热和 60 Hz 限速；
  新功能的用例在 `tests/interact_test_040.py`，在同一个命名空间里 exec）。测试用环境变量 `ABFVIEW_SETTINGS` 换一个 QSettings（`abfview-test`，开头清空），`--selftest` 用 `abfview-selftest`，不碰平时的设置。
