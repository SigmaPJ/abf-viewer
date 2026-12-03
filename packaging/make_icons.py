#!/usr/bin/env python3
"""画 Gigaseal 的 App 图标和 .abf 文档图标（全部用 QPainter 画，不用任何外部素材）。

用法: python packaging/make_icons.py        → assets/icon.png、assets/abf_doc.png（1024×1024）
App 图标按 macOS 的图标网格：1024 画布里 824×824 的圆角方块，四周留阴影的位置。
图案：玻璃微电极轻触细胞膜，接触点发亮（GΩ 封接），背景一小段动作电位。
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtGui

S = 1024
P = QtCore.QPointF
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def _painter(img):
    p = QtGui.QPainter(img)
    p.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
    return p


def _squircle(rect, r):
    path = QtGui.QPainterPath()
    path.addRoundedRect(rect, r, r)
    return path


def draw_app_icon(p):
    body = QtCore.QRectF(100, 100, 824, 824)
    R = 185

    # 阴影：几层逐渐变淡、往下偏的圆角方块
    for i in range(16, 0, -1):
        a = int(1 + 9 * (1 - i / 16) ** 2)
        g = QtCore.QRectF(body).adjusted(-i * 1.1, -i * 0.4 + 8, i * 1.1, i * 1.3 + 8)
        p.fillPath(_squircle(g, R + i), QtGui.QColor(0, 0, 0, a))

    clip = _squircle(body, R)
    p.save()
    p.setClipPath(clip)

    # 底色：深蓝渐变 + 左上角一点高光
    bg = QtGui.QLinearGradient(P(100, 100), P(924, 924))
    bg.setColorAt(0.0, QtGui.QColor("#24599b"))
    bg.setColorAt(0.55, QtGui.QColor("#153c6e"))
    bg.setColorAt(1.0, QtGui.QColor("#0a1d3a"))
    p.fillRect(body, bg)
    hl = QtGui.QRadialGradient(P(260, 200), 520)
    hl.setColorAt(0.0, QtGui.QColor(255, 255, 255, 46))
    hl.setColorAt(1.0, QtGui.QColor(255, 255, 255, 0))
    p.fillRect(body, hl)

    # 背景里的一段动作电位（淡）
    pts = [(150, 432), (230, 431), (268, 428), (292, 420), (310, 330), (324, 238), (338, 252),
           (356, 380), (378, 478), (404, 494), (446, 462), (500, 442), (570, 434)]
    trace = QtGui.QPainterPath(P(*pts[0]))
    for i in range(len(pts) - 1):  # Catmull-Rom → 三次贝塞尔，曲线平滑地穿过每个点
        p0, p1, p2, p3 = (pts[max(i - 1, 0)], pts[i], pts[i + 1], pts[min(i + 2, len(pts) - 1)])
        c1 = P(p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = P(p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        trace.cubicTo(c1, c2, P(*p2))
    pen = QtGui.QPen(QtGui.QColor(160, 205, 255, 120), 13, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin)
    p.strokePath(trace, pen)

    # 细胞：底部露出一段圆弧（膜）
    cell_c, cell_r = P(512, 1150), 520
    cg = QtGui.QRadialGradient(P(512, 760), 520)
    cg.setColorAt(0.0, QtGui.QColor("#3fd0b8"))
    cg.setColorAt(0.6, QtGui.QColor("#1b9c8d"))
    cg.setColorAt(1.0, QtGui.QColor("#0f6f68"))
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(cg)
    p.drawEllipse(cell_c, cell_r, cell_r)
    p.setBrush(QtCore.Qt.NoBrush)
    p.setPen(QtGui.QPen(QtGui.QColor("#b8fff1"), 12))
    p.drawEllipse(cell_c, cell_r, cell_r)
    p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 60), 5))
    p.drawEllipse(cell_c, cell_r - 22, cell_r - 22)

    # 玻璃微电极：从右上斜着下来，尖端落在膜上
    tip = P(512, 632)
    ang = QtCore.QLineF(tip, P(860, 60))
    L = ang.length()
    ux, uy = (ang.dx() / L, ang.dy() / L)
    nx, ny = -uy, ux

    def at(t, half):  # 沿电极方向 t（0 = 尖端）处、半宽 half 的两侧点
        c = P(tip.x() + ux * t, tip.y() + uy * t)
        return P(c.x() + nx * half, c.y() + ny * half), P(c.x() - nx * half, c.y() - ny * half)

    prof = [(0, 7), (70, 13), (170, 30), (300, 52), (460, 66), (L + 80, 70)]
    left = [at(t, h)[0] for t, h in prof]
    right = [at(t, h)[1] for t, h in prof]
    glass = QtGui.QPainterPath(left[0])
    for q in left[1:]:
        glass.lineTo(q)
    for q in reversed(right):
        glass.lineTo(q)
    glass.closeSubpath()
    gg = QtGui.QLinearGradient(at(300, 52)[0], at(300, 52)[1])
    gg.setColorAt(0.0, QtGui.QColor(255, 255, 255, 235))
    gg.setColorAt(0.35, QtGui.QColor(225, 240, 255, 150))
    gg.setColorAt(0.65, QtGui.QColor(200, 225, 255, 95))
    gg.setColorAt(1.0, QtGui.QColor(255, 255, 255, 200))
    p.fillPath(glass, gg)
    p.strokePath(glass, QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 5, QtCore.Qt.SolidLine,
                                   QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
    # 电极丝（银丝）
    wire = QtGui.QPainterPath(P(tip.x() + ux * 240, tip.y() + uy * 240))
    wire.lineTo(P(tip.x() + ux * (L + 80), tip.y() + uy * (L + 80)))
    p.strokePath(wire, QtGui.QPen(QtGui.QColor("#c8d3df"), 9, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
    p.strokePath(wire, QtGui.QPen(QtGui.QColor(255, 255, 255, 200), 3, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))

    # 封接点发亮
    glow = QtGui.QRadialGradient(tip, 110)
    glow.setColorAt(0.0, QtGui.QColor(255, 236, 170, 255))
    glow.setColorAt(0.25, QtGui.QColor(255, 200, 90, 170))
    glow.setColorAt(1.0, QtGui.QColor(255, 180, 60, 0))
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(glow)
    p.drawEllipse(tip, 110, 110)
    p.setBrush(QtGui.QColor("#fff6dc"))
    p.drawEllipse(tip, 14, 14)
    p.restore()

    # 边缘一圈细高光
    p.strokePath(_squircle(body.adjusted(1.5, 1.5, -1.5, -1.5), R - 1.5), QtGui.QPen(QtGui.QColor(255, 255, 255, 40), 3))


def draw_doc_icon(p, app_img):
    """.abf 文档图标：白色文档页（右上角折角），中间是 App 图标，下面写 ABF。"""
    x0, y0, x1, y1, fold = 196, 70, 828, 954, 170
    page = QtGui.QPainterPath(P(x0 + 24, y0))
    page.lineTo(P(x1 - fold, y0))
    page.lineTo(P(x1, y0 + fold))
    page.lineTo(P(x1, y1 - 24))
    page.quadTo(P(x1, y1), P(x1 - 24, y1))
    page.lineTo(P(x0 + 24, y1))
    page.quadTo(P(x0, y1), P(x0, y1 - 24))
    page.lineTo(P(x0, y0 + 24))
    page.quadTo(P(x0, y0), P(x0 + 24, y0))
    page.closeSubpath()
    for i in range(10, 0, -1):
        p.save()
        p.translate(0, 4 + i * 0.8)
        p.fillPath(page, QtGui.QColor(0, 0, 0, int(2 + 7 * (1 - i / 10))))
        p.restore()
    pg = QtGui.QLinearGradient(P(0, y0), P(0, y1))
    pg.setColorAt(0.0, QtGui.QColor("#ffffff"))
    pg.setColorAt(1.0, QtGui.QColor("#eef2f7"))
    p.fillPath(page, pg)
    p.strokePath(page, QtGui.QPen(QtGui.QColor("#c3ccd8"), 4))
    # 折角
    f = QtGui.QPainterPath(P(x1 - fold, y0))
    f.lineTo(P(x1 - fold, y0 + fold - 22))
    f.quadTo(P(x1 - fold, y0 + fold), P(x1 - fold + 22, y0 + fold))
    f.lineTo(P(x1, y0 + fold))
    f.closeSubpath()
    fg = QtGui.QLinearGradient(P(x1 - fold, y0 + fold), P(x1 - fold / 2, y0 + fold / 2))
    fg.setColorAt(0.0, QtGui.QColor("#d5dde8"))
    fg.setColorAt(1.0, QtGui.QColor("#f7f9fc"))
    p.fillPath(f, fg)
    p.strokePath(f, QtGui.QPen(QtGui.QColor("#c3ccd8"), 4, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
    # App 图标
    p.drawImage(QtCore.QRectF(512 - 230, 230, 460, 460), app_img)
    # ABF 字样
    font = QtGui.QFont("Helvetica Neue")
    font.setPixelSize(150)
    font.setWeight(QtGui.QFont.Bold)
    font.setLetterSpacing(QtGui.QFont.AbsoluteSpacing, 6)
    p.setFont(font)
    p.setPen(QtGui.QColor("#153c6e"))
    p.drawText(QtCore.QRectF(x0, 700, x1 - x0, 190), QtCore.Qt.AlignCenter, "ABF")


def render(fn, *args):
    img = QtGui.QImage(S, S, QtGui.QImage.Format_ARGB32_Premultiplied)
    img.fill(QtCore.Qt.transparent)
    p = _painter(img)
    fn(p, *args)
    p.end()
    return img


def main():
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication(sys.argv)  # noqa: F841（字体需要）
    out = os.path.join(ROOT, "assets")
    icon = render(draw_app_icon)
    icon.save(os.path.join(out, "icon.png"))
    render(draw_doc_icon, icon).save(os.path.join(out, "abf_doc.png"))
    print("wrote assets/icon.png, assets/abf_doc.png")


if __name__ == "__main__":
    main()
