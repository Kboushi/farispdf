"""Render the DMG window background (gradient + hand-drawn arrow) to 72-DPI PNGs."""

import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

# The canvas is larger than the default window (660x420 content area) so that
# enlarging the Finder window shows more gradient instead of a white margin.
WIDTH = 1200
HEIGHT = 800
DPI_72 = 2835

SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">
  <defs>
    <linearGradient id="bg" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="{WIDTH}" y2="{HEIGHT}">
      <stop offset="0" stop-color="#e9f4fb"/>
      <stop offset="0.45" stop-color="#f6fbfe"/>
      <stop offset="1" stop-color="#e4f0fa"/>
    </linearGradient>
    <linearGradient id="ink" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#3aa3e3"/>
      <stop offset="1" stop-color="#2277c2"/>
    </linearGradient>
  </defs>
  <rect width="{WIDTH}" height="{HEIGHT}" fill="url(#bg)"/>
  <g fill="none" stroke="url(#ink)" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">
    <path d="M 258 208
             C 276 174, 310 164, 320 186
             C 327 202, 308 214, 298 199
             C 288 184, 316 160, 342 174
             C 355 181, 357 199, 344 206
             C 330 213, 322 196, 336 182
             C 348 170, 372 172, 388 188
             C 396 195, 400 201, 404 206"/>
    <path d="M 384 184 L 405 206 L 379 215"/>
  </g>
  <text x="330" y="320" text-anchor="middle"
        font-family="PingFang SC, Hiragino Sans GB, Helvetica, sans-serif"
        font-size="15" fill="#5f8bab" letter-spacing="1">拖到 Applications 文件夹即可安装</text>
</svg>
"""


def render(scale: int, out: Path) -> None:
    renderer = QSvgRenderer(QByteArray(SVG.encode("utf-8")))
    image = QImage(WIDTH * scale, HEIGHT * scale, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, WIDTH * scale, HEIGHT * scale))
    painter.end()
    # Finder draws 96-DPI images at 72/96 scale; write 72 DPI so it maps 1:1 to points.
    image.setDotsPerMeterX(DPI_72)
    image.setDotsPerMeterY(DPI_72)
    image.save(str(out))


def main() -> None:
    app = QGuiApplication(sys.argv)
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    render(1, out_dir / "background.png")
    render(2, out_dir / "background@2x.png")


if __name__ == "__main__":
    main()
