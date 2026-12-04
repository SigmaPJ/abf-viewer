# Gigaseal

<img src="assets/icon.png" width="128" align="right" alt="Gigaseal icon">

**Gigaseal**（千兆封接，膜片钳的那个 GΩ seal）是一个在 **macOS** 上快速查看 Axon Binary Format（`.abf`，pClamp / Clampex 记录）电生理数据的小工具，浏览体验参考 Clampfit。

*Gigaseal — a fast, Clampfit-style viewer for Axon `.abf` electrophysiology files on macOS (also runs from source on Windows/Linux).*

> 0.4.1 及以前叫 ABF Viewer，仓库原名 `abf-viewer`（旧链接会自动跳转）。

![screenshot](docs/screenshot.png)

## 特点

- **打开快**：只解析文件头，数据用内存映射，按需读取。300 MB、1.5 亿个采样点的文件约 65 ms 打开
- **缩放 / 拖动不卡**：多级 min/max 降采样，每次只画屏幕像素数量级的点，峰值不丢
- **多文档**：多个 ABF 同时打开；默认是标签页，窗口菜单可以切成 Clampfit 那样的层叠 / 平铺 / 上下 / 左右排列，几个文件并排对比；
  在 Finder 里双击 `.abf` 会在已打开的窗口里打开
- **界面照着 Clampfit 的分析窗口做**：菜单栏 文件 / 编辑 / 视图 / 分析 / 工具 / 窗口 / 帮助，图标工具栏，
  顶部灰色 cursor 条（三角手柄 + 编号），左侧信号栏（当前通道深灰），当前 sweep 红色、其余黑色
- **照搬 Clampfit 的 sweep 操作**：episodic 文件打开就叠加显示全部 sweep；单击曲线选中 sweep，Enter 在“只看当前 / 选中的 / 全部”之间切换，⌫ 隐藏 sweep，
  选择 sweep（`3,10..13,15`），错开排列（Distribute Traces），⇧PgUp/PgDn 切换当前通道
- **三种数据显示（Clampfit 的 View ▸ Data Display）**：Sweep（叠加）、连续 Continuous（按每条 sweep 的真实开始时间排，sweep 之间留空，比如 0.8 s 的 sweep 每 8 s 一条）、拼接 Concatenated（首尾相接，带分隔线）；T 在 Sweep 和连续之间切换
- **照搬 Clampfit 的 cursor 操作**：数字键选中 cursor，←→ / ⇧←→ / ⌘←→ 按像素 / 20 像素 / 样点移动，cursor 数值框，
  Cursor 属性（按时间 / 样点号 / tag 移动，F4 重复），转到 cursor / 转到 tag
- **Analyze 菜单**：拟合（单指数 / 双指数 / 直线，蓝色拟合曲线叠在图上，τ、幅度、R² 进结果窗口），
  阈值检测（数动作电位 / 事件：频率、幅度、半高宽、间隔），全点直方图，功率谱，Quick I-V（每条 sweep 一个点，Y = cursor 之间的峰值 / 平均，X = 命令电压），
  平均 sweep、基线校正、滤波（Gaussian 低通 / 高通、Boxcar）、减对照、通道 / 文件运算（如胞内 − 胞外 Vi − Ve）——
  结果都开在新窗口里，原文件不动；
  导出 ATF（Clampfit 文本格式）、存成 ABF（单通道）
- **统计和平均**：cursor 之间的峰值、反向峰、平均、标准差、面积、10–90 上升时间、半高宽、最大上升 / 衰减斜率，
  结果进结果窗口（可复制、存 CSV）；叠加 sweep 的平均曲线，可存 CSV
- **照搬 Clampfit 的缩放习惯**：在坐标轴上拖出一段 = 放大到这段，⌘+拖动绘图区 = 区域缩放，坐标轴上的 ▲▼ ◀▶ 按钮，
  满量程 / X 全程 / Y 自动 工具栏按钮，右键菜单，缩放到 cursor 之间，⌘Z 回到上一视图
- **缩略图拉条**：底部概览整条 sweep / 整个文件，拖动蓝框平移、拖两边缩放、框外拖一段直接放大
- **Y 跟随**：翻 sweep、平移时自动适配 Y
- **4 根 cursor**：Δt、ΔY、1/Δt，区间 mean / min / max / 峰峰值，一键复制读数
- **Tag**：直接标在图上，列表双击跳转
- 刺激命令波形（DAC）、多通道、⌘C 复制图像直接贴进 PPT；右侧信息面板按 P 显示 / 隐藏
- 文件 ▸ 最近打开、⌘P 打印；配色、网格、数值框等显示偏好会记住，新打开的文件沿用
- 支持 ABF1 和 ABF2（解析基于 [pyABF](https://github.com/swharden/pyABF)）

## 安装（macOS）

到 [Releases](../../releases) 下载对应芯片的 `.dmg`：

- Apple 芯片（M1/M2/M3/M4…）：`Gigaseal-x.y.z-macOS-arm64.dmg`
- Intel：`Gigaseal-x.y.z-macOS-x86_64.dmg`

打开 dmg，把 **Gigaseal** 拖进“应用程序”。从旧版 ABF Viewer 升级的话，可以把旧的 ABF Viewer.app 删掉。

> **首次打开提示“无法验证开发者”**：应用没有 Apple 开发者签名。打开一次失败后，
> 到 **系统设置 → 隐私与安全性**，在下方点 **“仍要打开”** 即可。
> 或者在终端运行：
> ```
> xattr -dr com.apple.quarantine "/Applications/Gigaseal.app"
> ```

想让双击 `.abf` 默认用它打开：右键任意 `.abf` → 显示简介 → 打开方式选 Gigaseal → **全部更改**。

## 快捷键

尽量和 Windows 版 Clampfit 一致（macOS 上 Ctrl → ⌘）。

| 操作 | 按键 |
|---|---|
| 打开（可多选） / 关闭 | ⌘O / ⌘W |
| 切换窗口 | ⌘F6 / ⇧⌘F6、⌘⇧] ⌘⇧[ 或 ⌃Tab，⌘1…⌘9 |
| 同文件夹下一个 / 上一个文件 | F8 / ⇧F8（或 `]` / `[`） |
| 下一个 / 上一个 sweep | `.` / `,`（没选中 cursor 时也可 → / ←） |
| 切换 sweep 列表（只看当前 → 选中的 → 全部） | Enter |
| 叠加多条 sweep / 隐藏当前 sweep / 选择 sweep | O / ⌫ / ⌘⇧S |
| Sweep ↔ 连续显示（视图 ▸ 数据显示 选连续 / 拼接） / 命令波形 | T / C |
| 上一个 / 下一个通道 | ⇧PgUp / ⇧PgDn |
| 上一视图 / 重做 | ⌘Z / ⇧⌘Z |
| 全部 Y 自动 / X 全程 / 满量程 / 全局适配 | Y / X / ⇧A / A |
| X 放大缩小（左端不动） / 当前通道 Y 放大缩小 | ↑ ↓ / ⇧↑ ⇧↓ |
| 当前通道 Y 上下平移 / X 左右平移（每次 1/4 屏） | ⌥↑ ⌥↓（或 PgUp / PgDn） / ⌥← ⌥→ |
| X 缩放到 cursor 之间 | B |
| Y 跟随 / 缩略图 / 绘图区拖动改为框选 / 信息面板 | F / V / Z / P |
| 选中 cursor 1–4（没放就放到鼠标处） / 放到鼠标处 | 1 2 3 4 / ⌥1…⌥4 |
| 移动选中的 cursor：1 像素 / 20 像素 / 1 个样点 | ← → / ⇧← ⇧→ / ⌘← ⌘→ |
| 取消选中 cursor / 重复相对移动 | Esc / F4、⇧F4 |
| 显示 / 隐藏 cursor 竖线 | 0 或 K |
| 统计 / 拟合 / 阈值检测 / Quick I-V | ⌘⇧T / ⌘⇧F / ⌘⇧E / ⌘⇧I |
| cursor 读数追加 / 覆盖写入结果窗口（Append / Write Cursors） | F9 / ⇧F9 |
| 复制 cursor 读数 / 复制图像 | ⇧⌘C / ⌘C |
| 存成 ABF（当前通道） / 导出图片 | ⌘S / ⌘E |
| 下一个 / 上一个 tag / 转到 tag | G / ⇧G / ⌘⇧G |
| 下一个 / 上一个 tag，停在当前 tag 的屏幕位置（缩放不变，cursor 跟着移） | N / ⇧N |
| ABF 头信息 / 帮助 | I 或 ⌥↩ / H |

鼠标：

- **在坐标轴上拖出一段**（鼠标变放大镜）= 该轴放大到这一段；⇧+拖动坐标轴 = 平移，⌥+拖动 = 拉伸 scale
- **⌘+拖动绘图区** = 区域缩放（X、Y 一起）；普通拖动 = 平移（手形光标）
- **Y 轴栏正中的 ▲▼** = 该通道 Y 放大 / 缩小 ×2；**X 轴左端 ◀▶** = X 缩小 / 放大 ×2（左端不动）
- **双击坐标轴** = 设置范围；**右键坐标轴 / 绘图区** = 缩放菜单（自动缩放、满量程、×2、cursor 之间…）
- **单击曲线** = 选中那条 sweep；**双击绘图区** = 窗口属性（颜色、网格、坐标范围…）
- **顶部灰条**：拖三角手柄移动 cursor，单击选中，双击 = Cursor 属性，右键 = cursor 菜单
- **⇧+单击绘图区** = 把 cursor 拉到当前视野里
- **底部缩略图**：拖动蓝框 = 平移，拖两边 = 缩放，框外拖出一段 = 放大到这段，单击 = 移过去
- **滚轮 / 触控板 = 平移**：上下滚 = Y（鼠标所在的通道），左右滚或 ⇧+滚轮 = X；在坐标轴上滚动只平移该轴；**⌘+滚轮 = 缩放**
- **按住空格 + 拖动** = 平移（光标变成手形，拖的时候握拳；框选模式下也能用）
- 拖动通道之间的分隔线调整高度

## 从源码运行

```bash
pip install -r requirements.txt
python abfview.py [file1.abf file2.abf ...]
```

每次推送到 `main`，GitHub Actions 会自动构建 dmg（在 Actions 页面的 Artifacts 下载）；
在 GitHub 上发布 Release（标签 `vX.Y.Z`）时，dmg 会自动附到该 Release。

自己打包 dmg（需在 macOS 上）：

```bash
pip install -r requirements.txt pyinstaller
bash packaging/build_macos.sh
```

## 致谢与许可

- 感谢 **李硕师兄**：做这个软件是他的点子。
- 文件头解析：[pyABF](https://github.com/swharden/pyABF)（MIT）
- 绘图：[pyqtgraph](https://www.pyqtgraph.org/)（MIT）
- 界面：[Qt for Python / PySide6](https://doc.qt.io/qtforpython/)（LGPL-3.0，动态链接）

本项目以 MIT 许可证发布，见 [LICENSE](LICENSE)。与 Molecular Devices 无关，“Clampfit”“pClamp”为其商标。
