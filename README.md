# ABF Viewer

一个在 **macOS** 上快速查看 Axon Binary Format（`.abf`，pClamp / Clampex 记录）电生理数据的小工具，浏览体验参考 Clampfit。

*A fast, Clampfit-style viewer for Axon `.abf` electrophysiology files on macOS (also runs from source on Windows/Linux).*

![screenshot](docs/screenshot.png)

## 特点

- **打开快**：只解析文件头，数据用内存映射，按需读取。300 MB、1.5 亿个采样点的文件约 65 ms 打开
- **缩放 / 拖动不卡**：多级 min/max 降采样，每次只画屏幕像素数量级的点，峰值不丢
- **多标签页**：多个 ABF 同时打开；在 Finder 里双击 `.abf` 会在已打开的窗口里新开标签页
- **类 Clampfit 的缩放**：在坐标轴上拖动拉伸 / 压缩 scale，拖动通道之间的分隔线调整高度
- **4 根 cursor**：Δt、ΔY、1/Δt，区间 mean / min / max / 峰峰值，一键复制读数
- **Tag**：直接标在图上，列表双击跳转
- sweep 模式 / 连续拼接模式、叠加全部 sweep、刺激命令波形（DAC）、多通道
- 支持 ABF1 和 ABF2（解析基于 [pyABF](https://github.com/swharden/pyABF)）

## 安装（macOS）

到 [Releases](../../releases) 下载对应芯片的 `.dmg`：

- Apple 芯片（M1/M2/M3/M4…）：`ABF-Viewer-x.y.z-macOS-arm64.dmg`
- Intel：`ABF-Viewer-x.y.z-macOS-x86_64.dmg`

打开 dmg，把 **ABF Viewer** 拖进“应用程序”。

> **首次打开提示“无法验证开发者”**：应用没有 Apple 开发者签名。打开一次失败后，
> 到 **系统设置 → 隐私与安全性**，在下方点 **“仍要打开”** 即可。
> 或者在终端运行：
> ```
> xattr -dr com.apple.quarantine "/Applications/ABF Viewer.app"
> ```

想让双击 `.abf` 默认用它打开：右键任意 `.abf` → 显示简介 → 打开方式选 ABF Viewer → **全部更改**。

## 快捷键

| 操作 | 按键 |
|---|---|
| 打开（可多选） / 关闭标签页 | ⌘O / ⌘W |
| 切换标签页 | ⌘⇧] ⌘⇧[ 或 ⌃Tab，⌘1…⌘9 |
| 同文件夹上一个 / 下一个文件 | `[` / `]` |
| 上一个 / 下一个 sweep | ← / → |
| 连续模式 / 叠加 / 命令波形 | T / O / C |
| X 缩放 / Y 缩放 | ↑ ↓ / ⇧↑ ⇧↓ |
| 自动缩放 全部 / X / Y | A / X / Y |
| 框选缩放 ↔ 平移 | Z |
| 在鼠标处放置 cursor 1–4 | 1 2 3 4 |
| 显示 / 隐藏 cursor | K |
| 复制 cursor 读数 | ⇧⌘C |
| 下一个 / 上一个 tag | G / ⇧G |
| ABF 头信息 / 帮助 | I / H |

鼠标：在坐标轴上左键拖动 = 拉伸 scale（抓住的刻度跟随鼠标，远端固定）；⇧+拖动坐标轴 = 平移；双击坐标轴 = 该轴自动缩放；滚轮缩放（在坐标轴上滚动只缩放该轴）。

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

- 文件头解析：[pyABF](https://github.com/swharden/pyABF)（MIT）
- 绘图：[pyqtgraph](https://www.pyqtgraph.org/)（MIT）
- 界面：[Qt for Python / PySide6](https://doc.qt.io/qtforpython/)（LGPL-3.0，动态链接）

本项目以 MIT 许可证发布，见 [LICENSE](LICENSE)。与 Molecular Devices 无关，“Clampfit”“pClamp”为其商标。
