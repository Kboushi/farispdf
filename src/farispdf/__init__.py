import json
import math
import os
import re
import sys
import tempfile
import uuid
from collections import Counter
from enum import Enum
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QMargins,
    QModelIndex,
    QObject,
    QPointF,
    QRectF,
    QSettings,
    QSize,
    QSizeF,
    QStandardPaths,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QStandardItem,
    QStandardItemModel,
    QTransform,
)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyleFactory,
    QTabWidget,
    QToolBar,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .i18n import (
    LANGUAGES,
    get_language,
    is_rtl,
    set_language,
    system_language,
    t,
)

ZOOM_STEP = 1.25
ZOOM_MIN = 0.1
ZOOM_MAX = 10.0
OVERLAY_HOLD_MS = 180
FIT_HOLD_MS = 220
REFIT_INTERVAL_MS = 80
PINCH_IDLE_MS = 250

THUMB_MIN_WIDTH = 80
THUMB_MAX_WIDTH = 200
THUMB_ASPECT = 4 / 3
THUMB_LABEL_HEIGHT = 22
THUMB_SCALE = 2
THUMB_DOCK_WIDTH = 200
THUMB_DOCK_MAX_WIDTH = THUMB_MAX_WIDTH + 44
RECENT_MAX = 8
PASSWORD_ATTEMPTS = 3
DARK_BG = QColor(45, 45, 48)
DARK_BASE = QColor(30, 30, 33)
DARK_TEXT = QColor(232, 232, 236)
DARK_MUTED = QColor(128, 128, 134)
EDIT_COLORS = (
    ("black", (0.0, 0.0, 0.0)),
    ("red", (0.86, 0.15, 0.15)),
    ("blue", (0.12, 0.38, 0.85)),
    ("green", (0.10, 0.60, 0.25)),
    ("white", (1.0, 1.0, 1.0)),
)


class ZoomOverlay(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._pixmap = QPixmap()
        self._scale = 1.0
        self._offset = QPointF()
        self._background = QColor()
        self.hide()

    def start(
        self,
        pixmap: QPixmap,
        scale: float = 1.0,
        offset: QPointF = QPointF(),
    ) -> None:
        self._pixmap = pixmap
        self._scale = scale
        self._offset = offset
        self._background = pixmap.toImage().pixelColor(
            pixmap.width() - 2, pixmap.height() - 2
        )
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.update()

    def set_transform(
        self, scale: float, offset: QPointF | None = None
    ) -> None:
        self._scale = scale
        if offset is not None:
            self._offset = offset
        self.setGeometry(self.parentWidget().rect())
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), self._background)
        painter.translate(self._offset)
        painter.scale(self._scale, self._scale)
        painter.drawPixmap(0, 0, self._pixmap)


class PageMode(Enum):
    SinglePage = 1
    MultiPage = 2


class EditTool(Enum):
    Select = "select"
    AddText = "add_text"
    EditText = "edit_text"
    Image = "image"
    Signature = "signature"
    Rect = "rect"
    Ellipse = "ellipse"
    Line = "line"
    Arrow = "arrow"
    Redact = "redact"


class PdfStatus(Enum):
    Null = 0
    Loading = 1
    Ready = 2
    Error = 3


class PdfError(Enum):
    None_ = 0
    Unknown = 1
    DataNotYetAvailable = 2
    FileNotFound = 3
    InvalidFileFormat = 4
    IncorrectPassword = 5
    UnsupportedSecurityScheme = 6


SHAPE_BLOCK_RE = re.compile(rb"/FzShape\s*<<(.*?)>>\s*BDC", re.S)
AUTO_OUTLINE_PAGE_RE = re.compile(r"^[\d\s\-–—/·.]+$")
AUTO_OUTLINE_BOLD_RE = re.compile(
    r"bold|black|heavy|demi|semibold", re.IGNORECASE
)
SHAPE_ID_RE = re.compile(rb"/Id\s*\(([0-9a-fA-F]+)\)")
SHAPE_KIND_RE = re.compile(rb"/Kind\s*\((line|arrow|rect|ellipse)\)")
SHAPE_VALS_RE = re.compile(
    rb"/Vals\s*\[\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+"
    rb"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\]"
)


def _parse_shape_blocks(
    data: bytes,
) -> list[tuple[str, str, tuple[float, float, float, float], int, int]]:
    blocks = []
    for block in SHAPE_BLOCK_RE.finditer(data):
        id_match = SHAPE_ID_RE.search(block.group(1))
        kind_match = SHAPE_KIND_RE.search(block.group(1))
        vals_match = SHAPE_VALS_RE.search(block.group(1))
        if id_match is None or kind_match is None or vals_match is None:
            continue
        blocks.append(
            (
                id_match.group(1).decode("ascii"),
                kind_match.group(1).decode("ascii"),
                tuple(float(vals_match.group(i)) for i in range(1, 5)),
                block.start(),
                block.end(),
            )
        )
    return blocks


def _shape_display_rect(
    kind: str, vals: tuple[float, float, float, float]
) -> fitz.Rect:
    x0, y0, x1, y1 = vals
    if kind in ("line", "arrow"):
        left, right = min(x0, x1), max(x0, x1)
        top, bottom = min(y0, y1), max(y0, y1)
    else:
        left, right = x0, x1
        top, bottom = y0, y1
    rect = fitz.Rect(left, top, right, bottom)
    if rect.width < 2.0:
        mid = (rect.x0 + rect.x1) / 2
        rect.x0, rect.x1 = mid - 1.0, mid + 1.0
    if rect.height < 2.0:
        mid = (rect.y0 + rect.y1) / 2
        rect.y0, rect.y1 = mid - 1.0, mid + 1.0
    return rect


def _shape_contains(
    kind: str, vals: tuple[float, float, float, float], point: fitz.Point
) -> bool:
    tolerance = 6.0
    px, py = float(point.x), float(point.y)
    ax, ay, bx, by = vals
    if kind in ("line", "arrow"):
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        if length_sq <= 1e-9:
            return math.hypot(px - ax, py - ay) <= tolerance
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
        dist = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        return dist <= tolerance + (2.0 if kind == "arrow" else 0.0)
    x0, x1 = min(ax, bx), max(ax, bx)
    y0, y1 = min(ay, by), max(ay, by)
    if kind == "ellipse":
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        rx = (x1 - x0) / 2.0 + tolerance
        ry = (y1 - y0) / 2.0 + tolerance
        if rx <= 0 or ry <= 0:
            return math.hypot(px - cx, py - cy) <= tolerance
        return ((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2 <= 1.0
    return (
        x0 - tolerance <= px <= x1 + tolerance
        and y0 - tolerance <= py <= y1 + tolerance
    )


class TextEditDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None = None,
        title: str | None = None,
        text: str = "",
        fontsize: float = 14.0,
        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
        editing: bool = False,
    ) -> None:
        super().__init__(parent)
        if title is None:
            title = t(
                "text_dialog.edit_title" if editing else "text_dialog.add_title"
            )
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(380, 260)
        layout = QVBoxLayout(self)
        hint = QLabel(
            t("text_dialog.edit_hint")
            if editing
            else t("text_dialog.add_hint")
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.text_edit = QPlainTextEdit(self)
        self.text_edit.setPlainText(text)
        self.text_edit.setPlaceholderText(t("text_dialog.placeholder"))
        layout.addWidget(self.text_edit, 1)
        options = QHBoxLayout()
        options.addWidget(QLabel(t("text_dialog.font_size")))
        self.size_spin = QSpinBox(self)
        self.size_spin.setRange(4, 200)
        self.size_spin.setValue(max(4, min(200, int(round(fontsize or 14.0)))))
        self.size_spin.setSuffix(" pt")
        options.addWidget(self.size_spin)
        options.addSpacing(12)
        options.addWidget(QLabel(t("text_dialog.color")))
        self.color_combo = QComboBox(self)
        for key, rgb in EDIT_COLORS:
            self.color_combo.addItem(t(f"color.{key}"), rgb)
        best = min(
            range(len(EDIT_COLORS)),
            key=lambda i: sum(
                (a - b) ** 2 for a, b in zip(EDIT_COLORS[i][1], color)
            ),
        )
        self.color_combo.setCurrentIndex(best)
        options.addWidget(self.color_combo)
        options.addStretch(1)
        layout.addLayout(options)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            t("common.ok")
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            t("common.cancel")
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.text_edit.setFocus()

    def result_values(self) -> tuple[str, float, tuple[float, float, float]]:
        color = self.color_combo.currentData() or (0.0, 0.0, 0.0)
        return (
            self.text_edit.toPlainText(),
            float(self.size_spin.value()),
            (float(color[0]), float(color[1]), float(color[2])),
        )


class SignatureCanvas(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(400, 150)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._paths: list[QPainterPath] = []
        self._current: QPainterPath | None = None

    def _pen(self, ratio: float = 1.0) -> QPen:
        return QPen(
            QColor(0, 0, 0),
            3.0 * ratio,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )

    def has_strokes(self) -> bool:
        return any(not path.isEmpty() for path in self._paths)

    def clear(self) -> None:
        self._paths.clear()
        self._current = None
        self.changed.emit()
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._current = QPainterPath(event.position())
            self._paths.append(self._current)
            self.changed.emit()
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._current is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self._current.lineTo(event.position())
            self.changed.emit()
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if (
            self._current is not None
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._current = None
            self.changed.emit()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(255, 255, 255))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self._pen())
        for path in self._paths:
            painter.drawPath(path)
        painter.setPen(QPen(QColor(190, 190, 190), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def render_png(self) -> bytes:
        bounds = QRectF()
        for path in self._paths:
            if path.isEmpty():
                continue
            bounds = (
                path.boundingRect()
                if bounds.isNull()
                else bounds.united(path.boundingRect())
            )
        if bounds.isNull() or bounds.width() <= 0 or bounds.height() <= 0:
            return b""
        ratio = 2.0
        image = QImage(
            max(1, round(self.width() * ratio)),
            max(1, round(self.height() * ratio)),
            QImage.Format.Format_ARGB32,
        )
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(ratio, ratio)
        painter.setPen(self._pen())
        for path in self._paths:
            painter.drawPath(path)
        painter.end()
        pad = 10.0
        crop = bounds.adjusted(-pad, -pad, pad, pad).intersected(
            QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        )
        pixel_rect = (
            crop.toAlignedRect()
        )
        pixel_rect = QRectF(
            pixel_rect.x() * ratio,
            pixel_rect.y() * ratio,
            pixel_rect.width() * ratio,
            pixel_rect.height() * ratio,
        ).toAlignedRect()
        cropped = image.copy(pixel_rect.intersected(image.rect()))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        cropped.save(buffer, "PNG")
        buffer.close()
        return bytes(data)


class SignatureDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("signature.title"))
        self.setModal(True)
        self.resize(480, 300)
        layout = QVBoxLayout(self)
        hint = QLabel(t("signature.hint"))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.canvas = SignatureCanvas(self)
        layout.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        self.clear_btn = QPushButton(t("signature.clear"), self)
        self.clear_btn.clicked.connect(self.canvas.clear)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        self.cancel_btn = QPushButton(t("common.cancel"), self)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton(t("signature.insert"), self)
        self.ok_btn.setDefault(True)
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.accept)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.ok_btn)
        layout.addLayout(row)
        self.canvas.changed.connect(
            lambda: self.ok_btn.setEnabled(self.canvas.has_strokes())
        )

    def png_bytes(self) -> bytes:
        return self.canvas.render_png()


class ThumbnailList(QListWidget):
    pageReorderRequested = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._press_row = -1
        self._press_pos = QPointF()
        self._dragging = False
        self._drop_gap = -1

    def _gap_at(self, y: float) -> int:
        count = self.count()
        for row in range(count):
            item = self.item(row)
            if item is None:
                continue
            rect = self.visualItemRect(item)
            if y < rect.center().y():
                return row
        return count

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.indexAt(event.position().toPoint())
            self._press_row = index.row() if index.isValid() else -1
            self._press_pos = event.position()
            self._dragging = False
            self._drop_gap = -1
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._press_row >= 0
            and self.count() > 1
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            if not self._dragging:
                distance = (
                    event.position() - self._press_pos
                ).manhattanLength()
                if distance < QApplication.startDragDistance():
                    super().mouseMoveEvent(event)
                    return
                self._dragging = True
            self._drop_gap = self._gap_at(event.position().y())
            self.viewport().update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            source = self._press_row
            gap = self._gap_at(event.position().y())
            self._dragging = False
            self._press_row = -1
            self._drop_gap = -1
            self.viewport().update()
            count = self.count()
            if 0 <= source < count and gap != source and gap != source + 1:
                order = list(range(count))
                page = order.pop(source)
                insert_at = gap - 1 if gap > source else gap
                order.insert(insert_at, page)
                if sorted(order) == list(range(count)):
                    self.pageReorderRequested.emit(order)
            event.accept()
            return
        self._press_row = -1
        self._dragging = False
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._dragging or not (0 <= self._drop_gap <= self.count()):
            return
        painter = QPainter(self.viewport())
        painter.setPen(QPen(QColor(64, 132, 255), 2))
        if self.count() == 0:
            y = 4
        elif self._drop_gap < self.count():
            item = self.item(self._drop_gap)
            y = (self.visualItemRect(item).top() - 2) if item else 4
        else:
            item = self.item(self.count() - 1)
            y = (self.visualItemRect(item).bottom() + 2) if item else 4
        painter.drawLine(
            QPointF(4, y), QPointF(self.viewport().width() - 4, y)
        )


class SearchResult:
    def __init__(self, page: int, rect: fitz.Rect) -> None:
        self._page = page
        self._rect = rect

    def page(self) -> int:
        return self._page

    def rect(self) -> fitz.Rect:
        return self._rect

    def location(self) -> QPointF:
        return QPointF(self._rect.x0, self._rect.y0)


class PdfSearchModel(QObject):
    countChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._document: PdfDocument | None = None
        self._text = ""
        self._results: list[SearchResult] = []

    def setDocument(self, document: "PdfDocument") -> None:
        self._document = document
        self._text = ""
        self._results = []

    def setSearchString(self, text: str) -> None:
        text = text or ""
        if text == self._text:
            return
        self._text = text
        self._results = []
        document = self._document
        if (
            text
            and document is not None
            and document.status() == PdfStatus.Ready
        ):
            for page_index in range(document.pageCount()):
                try:
                    page = document.page(page_index)
                    quads = page.search_for(text, quads=True)
                    matrix = page.rotation_matrix
                    for quad in quads:
                        rect = quad.rect * matrix
                        if rect.width <= 0 or rect.height <= 0:
                            continue
                        self._results.append(SearchResult(page_index, rect))
                except Exception:
                    continue
        self.countChanged.emit()

    def count(self) -> int:
        return len(self._results)

    def resultAtIndex(self, index: int) -> SearchResult | None:
        if 0 <= index < len(self._results):
            return self._results[index]
        return None

    def results(self) -> list[SearchResult]:
        return self._results


class PdfDocument(QObject):
    statusChanged = Signal(object)
    Status = PdfStatus
    Error = PdfError

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._doc: fitz.Document | None = None
        self._path: str | None = None
        self._password = ""
        self._status = PdfStatus.Null
        self._error = PdfError.None_
        self._char_cache: dict[int, list[tuple]] = {}
        self._auto_outline_cache: list[tuple[int, str, int, QPointF]] | None = None
        self.last_save_ok = True

    def status(self) -> PdfStatus:
        return self._status

    def error(self) -> PdfError:
        return self._error

    def _close_doc_only(self) -> None:
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
        self._doc = None
        self._char_cache.clear()
        self._auto_outline_cache = None

    def _set_status(self, status: PdfStatus, error: PdfError = PdfError.None_) -> None:
        self._status = status
        self._error = error
        self.statusChanged.emit(status)

    def setPassword(self, password: str) -> None:
        self._password = password

    def load(self, path: str) -> None:
        self._close_doc_only()
        self._path = path
        self._set_status(PdfStatus.Loading)
        try:
            doc = fitz.open(path)
        except Exception:
            error = (
                PdfError.FileNotFound
                if not Path(path).is_file()
                else PdfError.InvalidFileFormat
            )
            self._set_status(PdfStatus.Error, error)
            return
        try:
            if doc.needs_pass and not doc.authenticate(self._password or ""):
                doc.close()
                self._set_status(PdfStatus.Error, PdfError.IncorrectPassword)
                return
        except Exception:
            try:
                doc.close()
            except Exception:
                pass
            self._set_status(PdfStatus.Error, PdfError.InvalidFileFormat)
            return
        self._doc = doc
        self._char_cache.clear()
        self._set_status(PdfStatus.Ready)

    def close(self) -> None:
        self._close_doc_only()
        self._password = ""
        self._path = None
        self.last_save_ok = True
        if self._status != PdfStatus.Null:
            self._set_status(PdfStatus.Null)
        self._error = PdfError.None_

    def _ready_doc(self) -> fitz.Document | None:
        if self._doc is None or self._status != PdfStatus.Ready:
            return None
        return self._doc

    def pageCount(self) -> int:
        doc = self._ready_doc()
        if doc is None:
            return 0
        try:
            return len(doc)
        except Exception:
            return 0

    def page(self, index: int) -> fitz.Page:
        doc = self._ready_doc()
        if doc is None:
            raise IndexError("document not ready")
        return doc[index]

    def pagePointSize(self, index: int) -> QSizeF:
        try:
            rect = self.page(index).rect
            return QSizeF(rect.width, rect.height)
        except Exception:
            return QSizeF()

    def pageLabel(self, index: int) -> str:
        try:
            return self.page(index).get_label() or ""
        except Exception:
            return str(index + 1)

    def page_text(self, index: int) -> str:
        try:
            return self.page(index).get_text()
        except Exception:
            return ""

    def render(self, index: int, size: QSize) -> QImage:
        try:
            page = self.page(index)
            rect = page.rect
            width = max(1, size.width())
            height = max(1, size.height())
            if rect.width <= 0 or rect.height <= 0:
                return QImage()
            sx = width / rect.width
            sy = height / rect.height
            pixmap = page.get_pixmap(
                matrix=fitz.Matrix(sx, sy), alpha=False
            )
            image = QImage(
                pixmap.samples,
                pixmap.width,
                pixmap.height,
                pixmap.stride,
                QImage.Format.Format_RGB888,
            ).copy()
            if image.width() != width or image.height() != height:
                image = image.scaled(
                    width,
                    height,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            return image
        except Exception:
            return QImage()

    def outline(self) -> list[tuple[int, str, int, QPointF]]:
        doc = self._ready_doc()
        if doc is None:
            return []
        try:
            toc = doc.get_toc(simple=False)
        except Exception:
            return []
        pages = self.pageCount()
        entries: list[tuple[int, str, int, QPointF]] = []
        for item in toc or []:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            try:
                level = max(1, int(item[0]))
                page_number = int(item[2])
            except (TypeError, ValueError):
                continue
            if page_number < 1 or page_number > pages:
                continue
            page_index = page_number - 1
            title = str(item[1]).strip() or t("outline.untitled")
            location = QPointF(0.0, 0.0)
            try:
                dest = item[3] if len(item) > 3 else None
                if isinstance(dest, dict):
                    to = dest.get("to")
                    page = doc[page_index]
                    if to is not None:
                        point = fitz.Point(to) * page.rotation_matrix
                        rect = page.rect
                        location = QPointF(
                            min(max(point.x, 0.0), rect.width),
                            min(max(point.y, 0.0), rect.height),
                        )
            except Exception:
                location = QPointF(0.0, 0.0)
            entries.append((level, title, page_index, location))
        if entries:
            return entries
        if self._auto_outline_cache is None:
            try:
                self._auto_outline_cache = self._generate_outline(doc)
            except Exception:
                self._auto_outline_cache = []
        return self._auto_outline_cache

    def _generate_outline(
        self, doc: fitz.Document
    ) -> list[tuple[int, str, int, QPointF]]:
        try:
            page_total = len(doc)
        except Exception:
            return []
        if page_total <= 0:
            return []
        size_chars: Counter[float] = Counter()
        text_counts: Counter[str] = Counter()
        page_lines: list[
            tuple[float, list[tuple[str, float, fitz.Rect, bool]]]
        ] = []
        for page_index in range(page_total):
            try:
                page = doc[page_index]
                raw = page.get_text("dict")
                page_height = float(page.rect.height)
                matrix = page.rotation_matrix
            except Exception:
                page_lines.append((0.0, []))
                continue
            lines: list[tuple[str, float, fitz.Rect, bool]] = []
            for block in raw.get("blocks", []) or []:
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []) or []:
                    spans = [
                        span
                        for span in line.get("spans", []) or []
                        if str(span.get("text", "")).strip()
                    ]
                    if not spans:
                        continue
                    text = " ".join(
                        "".join(
                            str(span.get("text", "")) for span in spans
                        ).split()
                    )
                    if not text:
                        continue
                    try:
                        rect = fitz.Rect(line.get("bbox")) * matrix
                    except Exception:
                        continue
                    if rect.width <= 0 or rect.height <= 0:
                        continue
                    sizes: list[float] = []
                    bold = True
                    for span in spans:
                        try:
                            span_size = float(span.get("size", 0.0) or 0.0)
                        except (TypeError, ValueError):
                            span_size = 0.0
                        if span_size > 0:
                            sizes.append(span_size)
                            size_chars[round(span_size, 1)] += len(
                                str(span.get("text", "")).strip()
                            )
                        flags = int(span.get("flags", 0) or 0)
                        font = str(span.get("font", ""))
                        if not (
                            flags & 16 or AUTO_OUTLINE_BOLD_RE.search(font)
                        ):
                            bold = False
                    if not sizes:
                        continue
                    lines.append((text, max(sizes), rect, bold))
                    text_counts[text] += 1
            page_lines.append((page_height, lines))
        if not size_chars:
            return []
        body_size = max(size_chars.items(), key=lambda item: item[1])[0]
        if body_size <= 0:
            return []
        repeated = {
            text
            for text, count in text_counts.items()
            if page_total >= 2
            and count >= max(2, (page_total + 1) // 2)
        }

        def candidates(bold_only: bool) -> list[tuple[int, str, int, QPointF]]:
            result: list[tuple[int, str, int, QPointF]] = []
            for page_index, (page_height, lines) in enumerate(page_lines):
                if not lines or page_height <= 0:
                    continue
                top_limit = page_height * 0.03
                bottom_limit = page_height * 0.97
                found: list[tuple[int, str, float, fitz.Rect]] = []
                for text, size, rect, bold in lines:
                    if size <= 0 or size > 200:
                        continue
                    if len(text) > 120 or AUTO_OUTLINE_PAGE_RE.match(text):
                        continue
                    if text in repeated:
                        continue
                    if rect.y1 < top_limit or rect.y0 > bottom_limit:
                        continue
                    ratio = size / body_size
                    if bold_only:
                        if not bold or size < body_size * 0.95:
                            continue
                        if len(text) > 48:
                            continue
                        if text.endswith(("。", "，", "；", ",", ";", ".", "、")):
                            continue
                        if ratio >= 1.15 and size >= body_size + 1.0:
                            continue
                        level = 1
                    else:
                        if ratio < 1.15 or size < body_size + 1.0:
                            continue
                        level = 1 if ratio >= 1.5 else 2
                    found.append((level, text, size, rect))
                found.sort(key=lambda item: (item[3].y0, item[3].x0))
                groups: list[
                    dict[str, object]
                ] = []
                for level, text, size, rect in found:
                    if groups and groups[-1]["level"] == level:
                        prev = groups[-1]["lines"][-1]  # type: ignore[index]
                        gap = rect.y0 - prev[3].y1
                        if (
                            -2.0 <= gap <= max(prev[2], size) * 1.2
                            and len(groups[-1]["lines"]) < 3  # type: ignore[arg-type]
                        ):
                            groups[-1]["lines"].append(  # type: ignore[union-attr]
                                (level, text, size, rect)
                            )
                            continue
                    groups.append(
                        {"level": level, "lines": [(level, text, size, rect)]}
                    )
                for group in groups:
                    parts = [
                        entry[1] for entry in group["lines"]  # type: ignore[union-attr]
                    ]
                    title = ""
                    for part in parts:
                        if (
                            title
                            and title[-1].isascii()
                            and title[-1].isalnum()
                            and part[0].isascii()
                            and part[0].isalnum()
                        ):
                            title += " " + part
                        else:
                            title += part
                    title = title.strip()
                    if not title:
                        continue
                    first_rect = group["lines"][0][3]  # type: ignore[index]
                    y = max(0.0, float(first_rect.y0) - 8.0)
                    result.append(
                        (
                            int(group["level"]),
                            title,
                            page_index,
                            QPointF(0.0, y),
                        )
                    )
            return result

        entries = candidates(False)
        if not entries:
            entries = candidates(True)
        return entries

    def page_chars(self, index: int) -> list[tuple]:
        if index in self._char_cache:
            return self._char_cache[index]
        page = self.page(index)
        matrix = page.rotation_matrix
        chars: list[tuple] = []
        line_id = 0
        block_id = 0
        raw = page.get_text("rawdict")
        for block in raw.get("blocks", []):
            lines = block.get("lines")
            if not lines:
                continue
            for line in lines:
                has_chars = False
                for span in line.get("spans", []):
                    for char in span.get("chars", []):
                        text = char.get("c", "")
                        if not text or text in "\r\n":
                            continue
                        try:
                            bbox = fitz.Rect(char["bbox"])
                        except Exception:
                            continue
                        if bbox.width <= 0 or bbox.height <= 0:
                            continue
                        chars.append(
                            (text, bbox * matrix, bbox, line_id, block_id)
                        )
                        has_chars = True
                if has_chars:
                    line_id += 1
            block_id += 1
        self._char_cache[index] = chars
        return chars

    def rotate_page(self, index: int, delta: int) -> bool:
        try:
            page = self.page(index)
            page.set_rotation((page.rotation + delta) % 360)
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def add_highlight(self, index: int, rects: list[fitz.Rect]) -> bool:
        quads = []
        for rect in rects:
            try:
                rect = fitz.Rect(rect)
                if rect.width <= 0 or rect.height <= 0:
                    continue
                quads.append(fitz.Quad(rect.quad))
            except Exception:
                continue
        if not quads:
            return False
        try:
            page = self.page(index)
            annot = page.add_highlight_annot(quads=quads)
            if annot is None:
                return False
            annot.set_colors(stroke=(1.0, 1.0, 0.0))
            annot.update()
        except Exception:
            return False
        self._save_changes()
        return True

    @staticmethod
    def _is_wide_char(ch: str) -> bool:
        code = ord(ch)
        return (
            0x2E80 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF
            or 0xFF00 <= code <= 0xFFEF
            or 0x3000 <= code <= 0x303F
            or 0x3040 <= code <= 0x30FF
            or 0x20000 <= code <= 0x2FA1F
        )

    @classmethod
    def _text_runs(cls, text: str) -> list[tuple[str, str]]:
        runs: list[tuple[str, str]] = []
        for ch in text:
            fontname = "china-s" if cls._is_wide_char(ch) else "helv"
            if runs and runs[-1][1] == fontname:
                runs[-1] = (runs[-1][0] + ch, fontname)
            else:
                runs.append((ch, fontname))
        return runs

    def _insert_text_line(
        self,
        page,
        display_point: fitz.Point,
        line: str,
        size: float,
        color: tuple[float, float, float],
    ) -> None:
        rotation = page.rotation % 360
        matrix = page.derotation_matrix
        offset = 0.0
        for run, fontname in self._text_runs(line):
            raw_point = (
                fitz.Point(display_point.x + offset, display_point.y) * matrix
            )
            page.insert_text(
                raw_point,
                run,
                fontsize=size,
                fontname=fontname,
                color=tuple(color),
                rotate=rotation,
            )
            offset += fitz.get_text_length(run, fontname=fontname, fontsize=size)

    @staticmethod
    def _color_to_tuple(rgb: int) -> tuple[float, float, float]:
        return (
            ((rgb >> 16) & 255) / 255.0,
            ((rgb >> 8) & 255) / 255.0,
            (rgb & 255) / 255.0,
        )

    @staticmethod
    def _union_rect(a: fitz.Rect, b: fitz.Rect) -> fitz.Rect:
        return fitz.Rect(
            min(a.x0, b.x0),
            min(a.y0, b.y0),
            max(a.x1, b.x1),
            max(a.y1, b.y1),
        )

    @staticmethod
    def _encode_png(image: QImage) -> bytes:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        buffer.close()
        return bytes(data)

    def page_text_lines(self, index: int) -> list[dict]:
        try:
            page = self.page(index)
            raw = page.get_text("dict")
            matrix = page.rotation_matrix
        except Exception:
            return []
        lines: list[dict] = []
        for block in raw.get("blocks", []):
            for line in block.get("lines", []) or []:
                parts: list[str] = []
                rect: fitz.Rect | None = None
                origin: fitz.Point | None = None
                size = 12.0
                color = (0.0, 0.0, 0.0)
                for span in line.get("spans", []) or []:
                    span_text = span.get("text", "")
                    if not span_text:
                        continue
                    parts.append(span_text)
                    try:
                        srect = fitz.Rect(span["bbox"])
                    except Exception:
                        continue
                    rect = (
                        srect
                        if rect is None
                        else self._union_rect(rect, srect)
                    )
                    if origin is None:
                        try:
                            origin = fitz.Point(span["origin"])
                        except Exception:
                            origin = fitz.Point(srect.x0, srect.y1)
                        try:
                            size = float(span.get("size", 12.0) or 12.0)
                        except (TypeError, ValueError):
                            size = 12.0
                        try:
                            color = self._color_to_tuple(
                                int(span.get("color", 0))
                            )
                        except (TypeError, ValueError):
                            color = (0.0, 0.0, 0.0)
                text = "".join(parts).strip("\r\n")
                if (
                    not text.strip()
                    or rect is None
                    or origin is None
                    or rect.width <= 0
                    or rect.height <= 0
                ):
                    continue
                lines.append(
                    {
                        "text": text,
                        "rect": rect,
                        "origin": origin,
                        "size": size,
                        "color": color,
                        "rot_rect": rect * matrix,
                    }
                )
        return lines

    def line_at(self, index: int, point: QPointF) -> dict | None:
        best: dict | None = None
        best_key = 0.0
        for line in self.page_text_lines(index):
            rot_rect = line["rot_rect"]
            dx = max(
                rot_rect.x0 - point.x(), 0.0, point.x() - rot_rect.x1
            )
            dy = max(
                rot_rect.y0 - point.y(), 0.0, point.y() - rot_rect.y1
            )
            outside = math.hypot(dx, dy)
            if outside > 6.0:
                continue
            if outside == 0.0:
                key = (
                    abs(point.y() - (rot_rect.y0 + rot_rect.y1) / 2.0)
                    * 0.001
                )
            else:
                key = 100.0 + outside
            if best is None or key < best_key:
                best = line
                best_key = key
        return best

    def add_text(
        self,
        index: int,
        point: QPointF,
        text: str,
        fontsize: float = 14.0,
        color: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> bool:
        text = (text or "").strip("\r\n")
        if not text.strip():
            return False
        try:
            page = self.page(index)
            size = min(max(float(fontsize or 14.0), 4.0), 200.0)
            for i, line in enumerate(text.splitlines()):
                if not line:
                    continue
                self._insert_text_line(
                    page,
                    fitz.Point(point.x(), point.y() + i * size * 1.35),
                    line,
                    size,
                    color,
                )
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def replace_text_line(
        self,
        index: int,
        line: dict,
        new_text: str,
        fontsize: float | None = None,
        color: tuple[float, float, float] | None = None,
    ) -> bool:
        try:
            page = self.page(index)
            rect = fitz.Rect(line["rect"])
            rect = fitz.Rect(
                rect.x0 - 0.5,
                rect.y0 - 0.5,
                rect.x1 + 0.5,
                rect.y1 + 0.5,
            )
            page.add_redact_annot(rect, fill=False)
            page.apply_redactions()
            new_text = new_text or ""
            if new_text.strip():
                size = float(fontsize or line.get("size") or 14.0)
                size = min(max(size, 4.0), 200.0)
                origin = fitz.Point(line["origin"])
                display_origin = origin * page.rotation_matrix
                col = (
                    tuple(color)
                    if color is not None
                    else tuple(line.get("color", (0.0, 0.0, 0.0)))
                )
                for i, text_line in enumerate(new_text.splitlines()):
                    if not text_line:
                        continue
                    self._insert_text_line(
                        page,
                        fitz.Point(
                            display_origin.x,
                            display_origin.y + i * size * 1.35,
                        ),
                        text_line,
                        size,
                        col,
                    )
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def add_image(
        self,
        index: int,
        point: QPointF,
        image_path: str | None = None,
        image_bytes: bytes | None = None,
        max_width: float = 200.0,
    ) -> bool:
        if image_bytes is not None:
            source = QImage.fromData(image_bytes)
            raw_bytes: bytes | None = image_bytes
        elif image_path:
            source = QImage(image_path)
            raw_bytes = None
        else:
            return False
        if source.isNull() or source.width() <= 0 or source.height() <= 0:
            return False
        try:
            page = self.page(index)
        except Exception:
            return False
        bounds = page.rect
        if bounds.width <= 0 or bounds.height <= 0:
            return False
        aspect = source.height() / source.width()
        width = min(float(max_width), bounds.width * 0.8)
        height = width * aspect
        max_height = bounds.height * 0.8
        if height > max_height and max_height > 0:
            height = max_height
            width = height / aspect if aspect > 0 else width
        x = min(max(point.x(), 0.0), max(0.0, bounds.width - width))
        y = min(max(point.y(), 0.0), max(0.0, bounds.height - height))
        placed = fitz.Rect(x, y, x + width, y + height)
        raw_rect = placed * page.derotation_matrix
        rotation = page.rotation % 360
        if raw_bytes is None:
            if rotation:
                rotated = source.transformed(
                    QTransform().rotate(-rotation),
                    Qt.TransformationMode.SmoothTransformation,
                )
                raw_bytes = self._encode_png(rotated)
            else:
                try:
                    raw_bytes = Path(image_path).read_bytes()
                except OSError:
                    return False
        elif rotation:
            rotated = source.transformed(
                QTransform().rotate(-rotation),
                Qt.TransformationMode.SmoothTransformation,
            )
            raw_bytes = self._encode_png(rotated)
        try:
            page.insert_image(raw_rect, stream=raw_bytes, keep_proportion=True)
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def _image_placements(
        self, index: int
    ) -> list[tuple[int, fitz.Rect, str]]:
        try:
            page = self.page(index)
            rotation = page.rotation_matrix
            names = {
                int(im[0]): (int(im[2]), int(im[3]), str(im[7]))
                for im in page.get_images(full=True)
            }
            images: list[tuple[int, fitz.Rect, str]] = []
            for info in page.get_image_info(xrefs=True):
                xref = int(info.get("xref", 0) or 0)
                meta = names.get(xref)
                if meta is None:
                    continue
                width, height, name = meta
                if width <= 1 or height <= 1:
                    continue
                bbox = info.get("bbox")
                if not bbox:
                    continue
                images.append((xref, fitz.Rect(bbox) * rotation, name))
            return images
        except Exception:
            return []

    def inserted_images(self, index: int) -> list[tuple[int, fitz.Rect]]:
        return [
            (xref, rect)
            for xref, rect, name in self._image_placements(index)
            if name.startswith("fzImg")
        ]

    def image_at(
        self, index: int, point: QPointF, inserted_only: bool = False
    ) -> tuple[int, fitz.Rect] | None:
        target = fitz.Point(point.x(), point.y())
        placements = self._image_placements(index)
        for xref, rect, name in reversed(placements):
            if inserted_only and not name.startswith("fzImg"):
                continue
            if rect.contains(target):
                return xref, rect
        return None

    def inserted_image_at(
        self, index: int, point: QPointF
    ) -> tuple[int, fitz.Rect] | None:
        return self.image_at(index, point, inserted_only=True)

    def delete_image(self, index: int, xref: int) -> bool:
        try:
            page = self.page(index)
            target = int(xref)
            meta = None
            for im in page.get_images(full=True):
                if int(im[0]) == target:
                    meta = im
                    break
            if (
                meta is None
                or int(meta[2]) <= 1
                or int(meta[3]) <= 1
            ):
                return False
            page.delete_image(target)
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def draw_shape(
        self,
        index: int,
        kind: str,
        p0: QPointF,
        p1: QPointF,
        color: tuple[float, float, float] = (1.0, 0.0, 0.0),
        width: float = 2.0,
    ) -> bool:
        try:
            page = self.page(index)
            matrix = page.derotation_matrix
            a = fitz.Point(p0.x(), p0.y()) * matrix
            b = fitz.Point(p1.x(), p1.y()) * matrix
            rect = fitz.Rect(
                min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)
            )
            if rect.width < 0.5 and rect.height < 0.5:
                return False
            stroke_width = min(max(float(width), 0.5), 20.0)
            col = tuple(float(c) for c in color)
            shape = page.new_shape()
            if kind == "rect":
                shape.draw_rect(rect)
                shape.finish(color=col, width=stroke_width)
            elif kind == "ellipse":
                if rect.width < 0.5 or rect.height < 0.5:
                    return False
                shape.draw_oval(rect)
                shape.finish(color=col, width=stroke_width)
            elif kind == "line":
                if abs(a.x - b.x) + abs(a.y - b.y) < 0.5:
                    return False
                shape.draw_line(a, b)
                shape.finish(color=col, width=stroke_width, closePath=False)
            elif kind == "arrow":
                dx = b.x - a.x
                dy = b.y - a.y
                length = math.hypot(dx, dy)
                if length < 1.0:
                    return False
                shape.draw_line(a, b)
                shape.finish(color=col, width=stroke_width, closePath=False)
                head = min(max(8.0, stroke_width * 3.5), length * 0.5)
                ux, uy = dx / length, dy / length
                base_x = b.x - ux * head
                base_y = b.y - uy * head
                half = head * 0.45
                px, py = -uy * half, ux * half
                shape.draw_polyline(
                    [
                        fitz.Point(b.x, b.y),
                        fitz.Point(base_x + px, base_y + py),
                        fitz.Point(base_x - px, base_y - py),
                    ]
                )
                shape.finish(
                    color=col,
                    fill=col,
                    width=max(0.5, stroke_width * 0.4),
                    closePath=True,
                )
            else:
                return False
            shape.commit()
            doc = self._ready_doc()
            if doc is None:
                return False
            streams = page.get_contents()
            if not streams:
                return False
            xref = int(streams[-1])
            if kind in ("line", "arrow"):
                vals = (p0.x(), p0.y(), p1.x(), p1.y())
            else:
                vals = (
                    min(p0.x(), p1.x()),
                    min(p0.y(), p1.y()),
                    max(p0.x(), p1.x()),
                    max(p0.y(), p1.y()),
                )
            marker = (
                f"/FzShape <</Id ({uuid.uuid4().hex[:12]}) /Kind ({kind}) "
                f"/Vals [{vals[0]:.2f} {vals[1]:.2f} "
                f"{vals[2]:.2f} {vals[3]:.2f}]>> BDC\n"
            ).encode("ascii")
            data = doc.xref_stream(xref) or b""
            doc.update_stream(xref, marker + data + b"\nEMC\n")
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def _shape_marks(
        self, index: int
    ) -> list[tuple[int, str, str, tuple[float, float, float, float]]]:
        doc = self._ready_doc()
        if doc is None:
            return []
        try:
            page = self.page(index)
            marks: list[
                tuple[int, str, str, tuple[float, float, float, float]]
            ] = []
            for raw_xref in page.get_contents():
                xref = int(raw_xref)
                try:
                    data = doc.xref_stream(xref) or b""
                except Exception:
                    continue
                for shape_id, kind, vals, _start, _end in _parse_shape_blocks(
                    data
                ):
                    marks.append((xref, shape_id, kind, vals))
            return marks
        except Exception:
            return []

    def shapes(self, index: int) -> list[tuple[str, str, fitz.Rect]]:
        return [
            (shape_id, kind, _shape_display_rect(kind, vals))
            for _xref, shape_id, kind, vals in self._shape_marks(index)
        ]

    def shape_at(
        self, index: int, point: QPointF
    ) -> tuple[str, str, fitz.Rect] | None:
        target = fitz.Point(point.x(), point.y())
        for _xref, shape_id, kind, vals in reversed(self._shape_marks(index)):
            if _shape_contains(kind, vals, target):
                return shape_id, kind, _shape_display_rect(kind, vals)
        return None

    def delete_shape(self, index: int, shape_id: str) -> bool:
        doc = self._ready_doc()
        if doc is None:
            return False
        target = str(shape_id)
        try:
            page = self.page(index)
            for raw_xref in page.get_contents():
                xref = int(raw_xref)
                try:
                    data = doc.xref_stream(xref) or b""
                except Exception:
                    continue
                for sid, _kind, _vals, start, end in _parse_shape_blocks(data):
                    if sid != target:
                        continue
                    emc = data.find(b"EMC", end)
                    if emc < 0:
                        return False
                    new_data = data[:start] + data[emc + 3 :]
                    doc.update_stream(xref, new_data)
                    self._char_cache.clear()
                    self._save_changes()
                    return True
        except Exception:
            return False
        return False

    def add_redaction(
        self,
        index: int,
        rect_display: fitz.Rect,
        fill: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> bool:
        return self.add_redactions(index, [rect_display], fill)

    def add_redactions(
        self,
        index: int,
        rects_display: list[fitz.Rect],
        fill: tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> bool:
        try:
            page = self.page(index)
            added = False
            for rect_display in rects_display:
                rect = fitz.Rect(rect_display) * page.derotation_matrix
                if rect.width < 1.0 or rect.height < 1.0:
                    continue
                page.add_redact_annot(rect, fill=tuple(fill))
                added = True
            if not added:
                return False
            page.apply_redactions()
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def insert_blank_page(self, after_index: int) -> int:
        doc = self._ready_doc()
        if doc is None:
            return -1
        try:
            count = len(doc)
            after = min(max(int(after_index), -1), count - 1)
            width, height = 595.0, 842.0
            if 0 <= after < count:
                rect = doc[after].rect
                width, height = rect.width, rect.height
            target = after + 1
            doc.new_page(pno=target, width=width, height=height)
        except Exception:
            return -1
        self._char_cache.clear()
        self._save_changes()
        return target

    def duplicate_page(self, index: int) -> int:
        doc = self._ready_doc()
        if doc is None or index < 0 or index >= len(doc):
            return -1
        try:
            doc.fullcopy_page(index, index + 1)
        except Exception:
            return -1
        self._char_cache.clear()
        self._save_changes()
        return index + 1

    def delete_page(self, index: int) -> bool:
        doc = self._ready_doc()
        if doc is None or len(doc) <= 1 or index < 0 or index >= len(doc):
            return False
        try:
            doc.delete_page(index)
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def move_page(self, from_index: int, to_index: int) -> bool:
        doc = self._ready_doc()
        if doc is None:
            return False
        count = len(doc)
        if (
            from_index < 0
            or from_index >= count
            or to_index < 0
            or to_index >= count
            or from_index == to_index
        ):
            return False
        try:
            order = list(range(count))
            order.insert(to_index, order.pop(from_index))
            doc.select(order)
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def reorder_pages(self, order: list[int]) -> bool:
        doc = self._ready_doc()
        if doc is None:
            return False
        count = len(doc)
        if len(order) != count or sorted(order) != list(range(count)):
            return False
        try:
            doc.select(list(order))
        except Exception:
            return False
        self._char_cache.clear()
        self._save_changes()
        return True

    def extract_page(self, index: int, path: str) -> bool:
        doc = self._ready_doc()
        if doc is None or index < 0 or index >= len(doc):
            return False
        try:
            if self._path and Path(path).resolve() == Path(self._path).resolve():
                return False
        except OSError:
            pass
        tmp_path: str | None = None
        out = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                prefix=".farispdf_",
                suffix=".pdf",
                dir=str(Path(path).parent),
            )
            os.close(fd)
            out = fitz.open()
            out.insert_pdf(doc, from_page=index, to_page=index)
            out.save(tmp_path, garbage=3, deflate=True)
            out.close()
            out = None
            os.replace(tmp_path, path)
            tmp_path = None
        except Exception:
            return False
        finally:
            if out is not None:
                try:
                    out.close()
                except Exception:
                    pass
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        return True

    def save_as(self, path: str) -> bool:
        doc = self._doc
        if doc is None or not self._path:
            self.last_save_ok = False
            return False
        target = str(Path(path).expanduser())
        try:
            if Path(target).resolve() == Path(self._path).resolve():
                return self._save_changes()
        except OSError:
            pass
        tmp_path: str | None = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                prefix=".farispdf_",
                suffix=".pdf",
                dir=str(Path(target).parent),
            )
            os.close(fd)
            doc.save(
                tmp_path,
                encryption=fitz.PDF_ENCRYPT_KEEP,
                garbage=3,
                deflate=True,
            )
            os.replace(tmp_path, target)
            tmp_path = None
        except Exception:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            self.last_save_ok = False
            return False
        self._path = target
        try:
            self._reopen_after_save()
        except Exception:
            self._doc = None
            self.last_save_ok = False
            return False
        self.last_save_ok = True
        return True

    def _reopen_after_save(self) -> None:
        self._close_doc_only()
        doc = fitz.open(self._path)
        if doc.needs_pass:
            doc.authenticate(self._password or "")
        self._doc = doc
        self._char_cache.clear()

    def _save_changes(self) -> bool:
        doc = self._doc
        if doc is None or not self._path:
            self.last_save_ok = False
            return False
        try:
            doc.saveIncr()
        except Exception:
            pass
        else:
            try:
                self._reopen_after_save()
            except Exception:
                self.last_save_ok = False
                return False
            self.last_save_ok = True
            return True
        tmp_path: str | None = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                prefix=".farispdf_",
                suffix=".pdf",
                dir=str(Path(self._path).parent),
            )
            os.close(fd)
            doc.save(
                tmp_path,
                encryption=fitz.PDF_ENCRYPT_KEEP,
                garbage=3,
                deflate=True,
            )
        except Exception:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            self.last_save_ok = False
            return False
        try:
            doc.close()
            os.replace(tmp_path, self._path)
            self._reopen_after_save()
            self.last_save_ok = True
            return True
        except Exception:
            try:
                if tmp_path and os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass
            try:
                self._reopen_after_save()
            except Exception:
                self._doc = None
            self.last_save_ok = False
            return False


class PageNavigator(QObject):
    currentPageChanged = Signal(int)

    def __init__(self, view: "PdfView") -> None:
        super().__init__(view)
        self._view = view

    def currentPage(self) -> int:
        return self._view._current_page

    def jump(self, page: int, location: QPointF | None = None) -> None:
        self._view.jump_to(page, location or QPointF(0.0, 0.0))


class PdfView(QAbstractScrollArea):
    PAGE_MARGIN = 6
    PAGE_SPACING = 12
    MAX_RENDER_SIDE = 4096
    PageMode = PageMode

    currentSearchResultIndexChanged = Signal(int)
    selectionChanged = Signal(bool)
    highlightAdded = Signal(int)
    statusMessage = Signal(str)
    rotateRequested = Signal(int)
    addTextRequested = Signal(int, QPointF)
    editTextRequested = Signal(int, object)
    insertImageRequested = Signal(int, QPointF)
    insertSignatureRequested = Signal(int, QPointF)
    deleteImageRequested = Signal(int, int)
    deleteShapeRequested = Signal(int, str)
    shapeRequested = Signal(int, str, QPointF, QPointF)
    redactRequested = Signal(int, object)
    redactionAdded = Signal(int)
    copyPageTextRequested = Signal()
    redactSelectionRequested = Signal()
    selectionUpdated = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document: PdfDocument | None = None
        self._page_mode = PageMode.MultiPage
        self._zoom = 1.0
        self._single_page = 0
        self._current_page = 0
        self._navigator = PageNavigator(self)
        self._search_model: PdfSearchModel | None = None
        self._current_search_index = -1
        self._render_cache: dict[tuple[int, int, int], QPixmap] = {}

        self._selection_page = -1
        self._sel_start = -1
        self._sel_end = -1
        self._selection_active = False
        self._anchor_char = -1
        self._selecting = False
        self._drag_moved = False
        self._press_pos = QPointF()
        self._selected_image: tuple[int, int, fitz.Rect] | None = None
        self._selected_shape: tuple[int, str, fitz.Rect] | None = None

        self._tool = EditTool.Select
        self._shape_start: tuple[int, fitz.Point] | None = None
        self._shape_current: fitz.Point | None = None

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.viewport().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.viewport().customContextMenuRequested.connect(
            self._show_context_menu
        )
        self.horizontalScrollBar().valueChanged.connect(self._on_scroll)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

    def setDocument(self, document: PdfDocument) -> None:
        self._document = document
        document.statusChanged.connect(self._on_document_status)

    def document(self) -> PdfDocument | None:
        return self._document

    def pageNavigator(self) -> PageNavigator:
        return self._navigator

    def pageMode(self) -> PageMode:
        return self._page_mode

    def setPageMode(self, mode: PageMode) -> None:
        if mode == self._page_mode:
            return
        page = self._current_page
        self._clear_selection()
        self._clear_image_selection()
        self._page_mode = mode
        if mode == PageMode.SinglePage:
            self._single_page = page
        self._update_scrollbars()
        self._refresh_current_page(force=True)
        self.viewport().update()

    def zoomFactor(self) -> float:
        return self._zoom

    def setZoomFactor(self, factor: float) -> None:
        self._zoom = float(factor)
        self._update_scrollbars()
        self.viewport().update()

    def documentMargins(self):
        return QMargins(
            self.PAGE_MARGIN,
            self.PAGE_MARGIN,
            self.PAGE_MARGIN,
            self.PAGE_MARGIN,
        )

    def pageSpacing(self) -> int:
        return self.PAGE_SPACING

    def tool(self) -> EditTool:
        return self._tool

    def setTool(self, tool: EditTool) -> None:
        if not isinstance(tool, EditTool):
            tool = EditTool.Select
        if tool == self._tool:
            return
        self._tool = tool
        self._clear_selection()
        self._clear_image_selection()
        self._shape_start = None
        self._shape_current = None
        beam = Qt.CursorShape.IBeamCursor
        self.viewport().setCursor(
            beam
            if tool in (EditTool.Select, EditTool.EditText)
            else Qt.CursorShape.CrossCursor
        )
        self.viewport().update()

    def clear_selection(self) -> None:
        self._clear_selection()
        self._clear_image_selection()

    def setSearchModel(self, model: PdfSearchModel) -> None:
        self._search_model = model
        model.countChanged.connect(self._on_search_results_changed)
        self._current_search_index = -1
        self.viewport().update()

    def currentSearchResultIndex(self) -> int:
        return self._current_search_index

    def setCurrentSearchResultIndex(self, index: int) -> None:
        count = self._search_model.count() if self._search_model else 0
        if index is None or index < 0:
            index = -1
        elif count <= 0:
            index = -1
        elif index >= count:
            index = count - 1
        changed = index != self._current_search_index
        self._current_search_index = index
        self.viewport().update()
        if changed:
            self.currentSearchResultIndexChanged.emit(index)

    def _on_search_results_changed(self) -> None:
        count = self._search_model.count() if self._search_model else 0
        if self._current_search_index >= count:
            self.setCurrentSearchResultIndex(max(count - 1, -1))
        self.viewport().update()

    def _dpi_scale(self) -> float:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return 1.0
        return screen.logicalDotsPerInch() / 72.0

    def _layout(self, zoom: float) -> tuple[list[QRectF], float, float]:
        doc = self._document
        viewport = self.viewport()
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or doc.pageCount() == 0
        ):
            return [], float(viewport.width()), float(viewport.height())
        pages = doc.pageCount()
        scale = zoom * self._dpi_scale()
        margin = float(self.PAGE_MARGIN)
        if self._page_mode == PageMode.SinglePage:
            page = min(max(self._single_page, 0), pages - 1)
            point = doc.pagePointSize(page)
            width = point.width() * scale
            height = point.height() * scale
            content_w = max(viewport.width(), width + 2 * margin)
            content_h = max(viewport.height(), height + 2 * margin)
            x = (content_w - width) / 2
            return [QRectF(x, margin, width, height)], content_w, content_h
        sizes = [doc.pagePointSize(i) * scale for i in range(pages)]
        max_width = max(size.width() for size in sizes)
        content_w = max(viewport.width(), max_width + 2 * margin)
        rects: list[QRectF] = []
        y = margin
        for size in sizes:
            x = (content_w - size.width()) / 2
            rects.append(QRectF(x, y, size.width(), size.height()))
            y += size.height() + self.PAGE_SPACING
        return rects, content_w, max(viewport.height(), y)

    def page_rects(self, zoom: float | None = None) -> list[QRectF]:
        if zoom is None:
            zoom = self._zoom
        return self._layout(zoom)[0]

    def _rect_index_for_page(self, page: int) -> int:
        if self._page_mode == PageMode.SinglePage:
            return 0
        return page

    def _update_scrollbars(self) -> None:
        _, content_w, content_h = self._layout(self._zoom)
        viewport = self.viewport()
        hbar = self.horizontalScrollBar()
        vbar = self.verticalScrollBar()
        hbar.setPageStep(max(1, viewport.width()))
        vbar.setPageStep(max(1, viewport.height()))
        hbar.setSingleStep(24)
        vbar.setSingleStep(24)
        hbar.setRange(0, max(0, math.ceil(content_w - viewport.width())))
        vbar.setRange(0, max(0, math.ceil(content_h - viewport.height())))

    def _compute_current_page(self) -> int:
        doc = self._document
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or doc.pageCount() == 0
        ):
            return 0
        if self._page_mode == PageMode.SinglePage:
            return min(max(self._single_page, 0), doc.pageCount() - 1)
        rects = self.page_rects()
        if not rects:
            return 0
        content_y = float(self.verticalScrollBar().value()) + 1.0

        def vertical_gap(rect: QRectF) -> float:
            if content_y < rect.top():
                return rect.top() - content_y
            if content_y > rect.bottom():
                return content_y - rect.bottom()
            return 0.0

        return min(range(len(rects)), key=lambda i: vertical_gap(rects[i]))

    def _refresh_current_page(self, force: bool = False) -> None:
        page = self._compute_current_page()
        if force or page != self._current_page:
            self._current_page = page
            self._navigator.currentPageChanged.emit(page)

    def _on_scroll(self, *args) -> None:
        self._refresh_current_page()
        self.viewport().update()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        self.viewport().update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_scrollbars()
        self.viewport().update()

    def _on_document_status(self, status) -> None:
        self._render_cache.clear()
        self._clear_selection()
        self._single_page = 0
        self._current_page = 0
        self._current_search_index = -1
        if status == PdfStatus.Ready:
            self._update_scrollbars_silently()
        else:
            self._update_scrollbars_silently()
        self.viewport().update()

    def _update_scrollbars_silently(self) -> None:
        hbar = self.horizontalScrollBar()
        vbar = self.verticalScrollBar()
        hbar.blockSignals(True)
        vbar.blockSignals(True)
        try:
            self._update_scrollbars()
            hbar.setValue(0)
            vbar.setValue(0)
        finally:
            hbar.blockSignals(False)
            vbar.blockSignals(False)

    def handle_page_rotated(self, page: int) -> None:
        self._render_cache.clear()
        self._clear_selection()
        self._clear_image_selection()
        if self._page_mode == PageMode.SinglePage:
            self._single_page = page
        self._update_scrollbars()
        self._refresh_current_page(force=True)
        self.viewport().update()

    def handle_page_edited(self, page: int) -> None:
        self._clear_selection()
        self._clear_image_selection()
        self._invalidate_page_cache(page)
        self._shape_start = None
        self._shape_current = None
        self.viewport().update()

    def reload_layout(self, page: int) -> None:
        doc = self._document
        pages = (
            doc.pageCount()
            if doc is not None and doc.status() == PdfStatus.Ready
            else 0
        )
        self._render_cache.clear()
        self._clear_selection()
        self._clear_image_selection()
        self._shape_start = None
        self._shape_current = None
        self._current_search_index = -1
        self._single_page = min(max(page, 0), max(pages - 1, 0))
        self._current_page = -1
        self._update_scrollbars_silently()
        self.viewport().update()

    def jump_to(self, page: int, location: QPointF) -> None:
        doc = self._document
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or doc.pageCount() == 0
        ):
            return
        page = min(max(int(page), 0), doc.pageCount() - 1)
        if not isinstance(location, QPointF):
            location = QPointF(0.0, 0.0)
        if self._page_mode == PageMode.SinglePage:
            self._single_page = page
            self._update_scrollbars()
        rects = self.page_rects()
        if not rects:
            return
        index = self._rect_index_for_page(page)
        if index >= len(rects):
            return
        rect = rects[index]
        scale = self._zoom * self._dpi_scale()
        hbar = self.horizontalScrollBar()
        vbar = self.verticalScrollBar()
        hbar.setValue(round(rect.x() + location.x() * scale))
        vbar.setValue(round(rect.y() + location.y() * scale))
        changed = self._current_page != page
        self._current_page = page
        if changed:
            self._navigator.currentPageChanged.emit(page)
        self.viewport().update()

    def _page_pixmap(self, page_index: int, rect: QRectF) -> QPixmap | None:
        doc = self._document
        if doc is None:
            return None
        dpr = max(1.0, float(self.viewport().devicePixelRatioF()))
        target_w = max(1, round(rect.width() * dpr))
        target_h = max(1, round(rect.height() * dpr))
        factor = 1.0
        longest = max(target_w, target_h)
        if longest > self.MAX_RENDER_SIDE:
            factor = self.MAX_RENDER_SIDE / longest
        rw = max(1, round(target_w * factor))
        rh = max(1, round(target_h * factor))
        key = (page_index, rw, rh)
        pixmap = self._render_cache.get(key)
        if pixmap is None:
            image = doc.render(page_index, QSize(rw, rh))
            if image.isNull():
                return None
            pixmap = QPixmap.fromImage(image)
            if pixmap.isNull():
                return None
            self._render_cache[key] = pixmap
            while len(self._render_cache) > 16:
                self._render_cache.pop(next(iter(self._render_cache)))
        return pixmap

    def _invalidate_page_cache(self, page: int) -> None:
        for key in [k for k in self._render_cache if k[0] == page]:
            del self._render_cache[key]

    def paintEvent(self, event) -> None:
        painter = QPainter(self.viewport())
        painter.fillRect(
            event.rect(), self.palette().color(QPalette.ColorRole.Window)
        )
        doc = self._document
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or doc.pageCount() == 0
        ):
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rects = self.page_rects()
        hvalue = self.horizontalScrollBar().value()
        vvalue = self.verticalScrollBar().value()
        viewport_rect = QRectF(self.viewport().rect())
        scale = self._zoom * self._dpi_scale()
        visible_pages: set[int] = set()
        for index, rect in enumerate(rects):
            page_index = (
                self._single_page
                if self._page_mode == PageMode.SinglePage
                else index
            )
            view_rect = rect.translated(-hvalue, -vvalue)
            if not view_rect.intersects(viewport_rect):
                continue
            visible_pages.add(page_index)
            pixmap = self._page_pixmap(page_index, rect)
            if pixmap is None or pixmap.isNull():
                continue
            painter.drawPixmap(
                view_rect,
                pixmap,
                QRectF(0.0, 0.0, pixmap.width(), pixmap.height()),
            )

        if self._search_model is not None:
            results = self._search_model.results()
            for i, result in enumerate(results):
                page_index = result.page()
                if page_index not in visible_pages:
                    continue
                rect = rects[self._rect_index_for_page(page_index)]
                hit = result.rect()
                x = rect.x() - hvalue + hit.x0 * scale
                y = rect.y() - vvalue + hit.y0 * scale
                w = (hit.x1 - hit.x0) * scale
                h = (hit.y1 - hit.y0) * scale
                if w <= 0 or h <= 0:
                    continue
                color = (
                    QColor(255, 152, 0, 170)
                    if i == self._current_search_index
                    else QColor(255, 235, 59, 110)
                )
                painter.fillRect(QRectF(x, y, w, h), color)

        if self._selection_page in visible_pages and self.has_selection():
            rect = rects[self._rect_index_for_page(self._selection_page)]
            for rot_rect, _raw_rect in self._selection_groups():
                x = rect.x() - hvalue + rot_rect.x0 * scale
                y = rect.y() - vvalue + rot_rect.y0 * scale
                w = (rot_rect.x1 - rot_rect.x0) * scale
                h = (rot_rect.y1 - rot_rect.y0) * scale
                if w <= 0 or h <= 0:
                    continue
                painter.fillRect(QRectF(x, y, w, h), QColor(64, 132, 255, 96))

        if self._selected_image is not None or self._selected_shape is not None:
            selected_rects: list[tuple[int, fitz.Rect]] = []
            if self._selected_image is not None:
                selected_rects.append(
                    (self._selected_image[0], self._selected_image[2])
                )
            if self._selected_shape is not None:
                selected_rects.append(
                    (self._selected_shape[0], self._selected_shape[2])
                )
            for selected_page, selected_rect in selected_rects:
                if selected_page not in visible_pages:
                    continue
                rect = rects[self._rect_index_for_page(selected_page)]
                x = rect.x() - hvalue + selected_rect.x0 * scale
                y = rect.y() - vvalue + selected_rect.y0 * scale
                w = (selected_rect.x1 - selected_rect.x0) * scale
                h = (selected_rect.y1 - selected_rect.y0) * scale
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(
                    QPen(QColor(64, 132, 255), 2, Qt.PenStyle.DashLine)
                )
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(x, y, w, h))
                painter.restore()

        if self._shape_start is not None and self._shape_current is not None:
            page_index, start = self._shape_start
            if page_index in visible_pages:
                rect = rects[self._rect_index_for_page(page_index)]

                def to_view(point: fitz.Point) -> QPointF:
                    return QPointF(
                        rect.x() - hvalue + point.x * scale,
                        rect.y() - vvalue + point.y * scale,
                    )

                a = to_view(start)
                b = to_view(self._shape_current)
                preview = QRectF(a, b).normalized()
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(
                    QPen(QColor(64, 132, 255), 1.5, Qt.PenStyle.DashLine)
                )
                painter.setBrush(Qt.BrushStyle.NoBrush)
                tool = self._tool
                if tool in (EditTool.Rect, EditTool.Redact):
                    if tool == EditTool.Redact:
                        painter.fillRect(preview, QColor(0, 0, 0, 70))
                    painter.drawRect(preview)
                elif tool == EditTool.Ellipse:
                    painter.drawEllipse(preview)
                elif tool in (EditTool.Line, EditTool.Arrow):
                    painter.drawLine(a, b)
                    if tool == EditTool.Arrow:
                        dx = b.x() - a.x()
                        dy = b.y() - a.y()
                        length = math.hypot(dx, dy)
                        if length > 1.0:
                            head = min(14.0, max(8.0, length * 0.3))
                            ux, uy = dx / length, dy / length
                            base_x = b.x() - ux * head
                            base_y = b.y() - uy * head
                            half = head * 0.45
                            px, py = -uy * half, ux * half
                            painter.drawLine(
                                b, QPointF(base_x + px, base_y + py)
                            )
                            painter.drawLine(
                                b, QPointF(base_x - px, base_y - py)
                            )
                painter.restore()

    @staticmethod
    def _union_rect(a: fitz.Rect, b: fitz.Rect) -> fitz.Rect:
        return fitz.Rect(
            min(a.x0, b.x0),
            min(a.y0, b.y0),
            max(a.x1, b.x1),
            max(a.y1, b.y1),
        )

    def _viewport_to_page(
        self, pos: QPointF
    ) -> tuple[int, QPointF] | None:
        doc = self._document
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or doc.pageCount() == 0
        ):
            return None
        rects = self.page_rects()
        content_x = pos.x() + self.horizontalScrollBar().value()
        content_y = pos.y() + self.verticalScrollBar().value()
        scale = self._zoom * self._dpi_scale()
        if scale <= 0:
            return None
        for index, rect in enumerate(rects):
            if rect.contains(content_x, content_y):
                page_index = (
                    self._single_page
                    if self._page_mode == PageMode.SinglePage
                    else index
                )
                return page_index, QPointF(
                    (content_x - rect.x()) / scale,
                    (content_y - rect.y()) / scale,
                )
        return None

    @staticmethod
    def _nearest_char_index(chars: list[tuple], point: QPointF) -> int:
        best_index = 0
        best_distance = float("inf")
        for i, (_ch, rot_rect, _raw_rect, _line, _block) in enumerate(chars):
            dx = max(rot_rect.x0 - point.x(), 0.0, point.x() - rot_rect.x1)
            dy = max(rot_rect.y0 - point.y(), 0.0, point.y() - rot_rect.y1)
            distance = dx * dx + dy * dy
            if distance == 0:
                center_x = (rot_rect.x0 + rot_rect.x1) / 2
                center_y = (rot_rect.y0 + rot_rect.y1) / 2
                distance = (
                    (point.x() - center_x) ** 2
                    + (point.y() - center_y) ** 2
                ) * 1e-6
            if distance < best_distance:
                best_distance = distance
                best_index = i
        return best_index

    def has_selection(self) -> bool:
        return (
            self._selection_page >= 0
            and self._sel_start >= 0
            and self._sel_end >= self._sel_start
        )

    def _set_selection_state(self, active: bool) -> None:
        if active != self._selection_active:
            self._selection_active = active
            self.selectionChanged.emit(active)

    def _clear_selection(self) -> None:
        had = self.has_selection()
        self._selection_page = -1
        self._sel_start = -1
        self._sel_end = -1
        self._anchor_char = -1
        self._selecting = False
        self._drag_moved = False
        if had or self._selection_active:
            self._set_selection_state(False)
            self.viewport().update()

    def _clear_image_selection(self) -> None:
        had = self._selected_image is not None or self._selected_shape is not None
        self._selected_image = None
        self._selected_shape = None
        if had:
            self.viewport().update()

    def _selection_chars_page(self) -> list[tuple]:
        doc = self._document
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or self._selection_page < 0
            or self._selection_page >= doc.pageCount()
        ):
            return []
        try:
            return doc.page_chars(self._selection_page)
        except Exception:
            return []

    def _selection_groups(self) -> list[tuple[fitz.Rect, fitz.Rect]]:
        if not self.has_selection():
            return []
        chars = self._selection_chars_page()
        if not chars:
            return []
        end = min(self._sel_end, len(chars) - 1)
        start = max(self._sel_start, 0)
        if start > end:
            return []
        groups: list[tuple[fitz.Rect, fitz.Rect]] = []
        current_line = None
        rot_union: fitz.Rect | None = None
        raw_union: fitz.Rect | None = None
        for _ch, rot_rect, raw_rect, line_id, _block in chars[start : end + 1]:
            if line_id != current_line:
                if rot_union is not None and raw_union is not None:
                    groups.append((rot_union, raw_union))
                current_line = line_id
                rot_union = fitz.Rect(rot_rect)
                raw_union = fitz.Rect(raw_rect)
            elif rot_union is not None and raw_union is not None:
                rot_union = self._union_rect(rot_union, rot_rect)
                raw_union = self._union_rect(raw_union, raw_rect)
        if rot_union is not None and raw_union is not None:
            groups.append((rot_union, raw_union))
        return groups

    def selected_text(self) -> str:
        if not self.has_selection():
            return ""
        chars = self._selection_chars_page()
        if not chars:
            return ""
        end = min(self._sel_end, len(chars) - 1)
        start = max(self._sel_start, 0)
        if start > end:
            return ""
        parts: list[str] = []
        previous_line = None
        for ch, _rot, _raw, line_id, _block in chars[start : end + 1]:
            if previous_line is not None and line_id != previous_line:
                parts.append("\n")
            parts.append(ch)
            previous_line = line_id
        return "".join(parts)

    def copy_selection(self) -> bool:
        text = self.selected_text()
        if not text:
            return False
        QGuiApplication.clipboard().setText(text)
        return True

    def highlight_selection(self) -> bool:
        if not self.has_selection():
            return False
        doc = self._document
        if doc is None or doc.status() != PdfStatus.Ready:
            return False
        page = self._selection_page
        raw_rects = [raw for _rot, raw in self._selection_groups()]
        if not raw_rects:
            return False
        ok = doc.add_highlight(page, raw_rects)
        self._clear_selection()
        if ok:
            self._invalidate_page_cache(page)
            self.viewport().update()
            self.highlightAdded.emit(page)
        return ok

    def redact_selection(
        self, fill: tuple[float, float, float] = (0.0, 0.0, 0.0)
    ) -> bool:
        if not self.has_selection():
            return False
        doc = self._document
        if doc is None or doc.status() != PdfStatus.Ready:
            return False
        page = self._selection_page
        rects = [rot for rot, _raw in self._selection_groups()]
        if not rects:
            return False
        ok = doc.add_redactions(page, rects, fill)
        self._clear_selection()
        if ok:
            self._invalidate_page_cache(page)
            self.viewport().update()
            self.redactionAdded.emit(page)
        return ok

    def selection_viewport_rect(self) -> QRectF | None:
        groups = self._selection_groups()
        if not groups:
            return None
        rects = self.page_rects()
        index = self._rect_index_for_page(self._selection_page)
        if index < 0 or index >= len(rects):
            return None
        page_rect = rects[index]
        scale = self._zoom * self._dpi_scale()
        h = self.horizontalScrollBar().value()
        v = self.verticalScrollBar().value()
        union: QRectF | None = None
        for rot, _raw in groups:
            current = QRectF(
                page_rect.x() - h + rot.x0 * scale,
                page_rect.y() - v + rot.y0 * scale,
                (rot.x1 - rot.x0) * scale,
                (rot.y1 - rot.y0) * scale,
            )
            union = current if union is None else union.united(current)
        return union

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            hit = self._viewport_to_page(event.position())
            tool = self._tool
            if tool == EditTool.Select:
                if hit is not None:
                    page_index, point = hit
                    shape = None
                    image = None
                    if self._document is not None:
                        try:
                            shape = self._document.shape_at(
                                page_index, point
                            )
                        except Exception:
                            shape = None
                        if shape is None:
                            try:
                                image = self._document.inserted_image_at(
                                    page_index, point
                                )
                            except Exception:
                                image = None
                    if shape is not None:
                        shape_id, _kind, rect = shape
                        self._clear_selection()
                        self._clear_image_selection()
                        self._selected_shape = (page_index, shape_id, rect)
                        self.viewport().update()
                        self.statusMessage.emit(t("view.shape_selected_hint"))
                        event.accept()
                        return
                    if image is not None:
                        xref, rect = image
                        self._clear_selection()
                        self._clear_image_selection()
                        self._selected_image = (page_index, xref, rect)
                        self.viewport().update()
                        self.statusMessage.emit(t("view.image_selected_hint"))
                        event.accept()
                        return
                    self._clear_image_selection()
                    try:
                        chars = self._document.page_chars(page_index)
                    except Exception:
                        chars = []
                    if chars:
                        self._clear_selection()
                        self._selection_page = page_index
                        self._anchor_char = self._nearest_char_index(
                            chars, point
                        )
                        self._sel_start = -1
                        self._sel_end = -1
                        self._selecting = True
                        self._drag_moved = False
                        self._press_pos = event.position()
                        event.accept()
                        return
                self._clear_selection()
                self._clear_image_selection()
            elif hit is not None:
                page_index, point = hit
                if tool == EditTool.AddText:
                    self._clear_selection()
                    self.addTextRequested.emit(page_index, point)
                    event.accept()
                    return
                if tool == EditTool.EditText:
                    line = None
                    if self._document is not None:
                        try:
                            line = self._document.line_at(page_index, point)
                        except Exception:
                            line = None
                    if line is not None:
                        self._clear_selection()
                        self.editTextRequested.emit(page_index, line)
                    else:
                        self.statusMessage.emit(t("view.no_editable_text"))
                    event.accept()
                    return
                if tool in (EditTool.Image, EditTool.Signature):
                    self._clear_selection()
                    if tool == EditTool.Image:
                        self.insertImageRequested.emit(page_index, point)
                    else:
                        self.insertSignatureRequested.emit(page_index, point)
                    event.accept()
                    return
                if tool in (
                    EditTool.Rect,
                    EditTool.Ellipse,
                    EditTool.Line,
                    EditTool.Arrow,
                    EditTool.Redact,
                ):
                    self._clear_selection()
                    self._shape_start = (
                        page_index,
                        fitz.Point(point.x(), point.y()),
                    )
                    self._shape_current = fitz.Point(point.x(), point.y())
                    event.accept()
                    return
            if tool != EditTool.Select:
                event.accept()
                return
        super().mousePressEvent(event)

    def _clamp_to_page(
        self, page_index: int, pos: QPointF
    ) -> QPointF | None:
        doc = self._document
        if (
            doc is None
            or doc.status() != PdfStatus.Ready
            or page_index < 0
            or page_index >= doc.pageCount()
        ):
            return None
        rects = self.page_rects()
        index = self._rect_index_for_page(page_index)
        if index >= len(rects):
            return None
        rect = rects[index]
        scale = self._zoom * self._dpi_scale()
        if scale <= 0:
            return None
        content_x = pos.x() + self.horizontalScrollBar().value()
        content_y = pos.y() + self.verticalScrollBar().value()
        size = doc.pagePointSize(page_index)
        x = min(max((content_x - rect.x()) / scale, 0.0), size.width())
        y = min(max((content_y - rect.y()) / scale, 0.0), size.height())
        return QPointF(x, y)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._shape_start is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            page_index = self._shape_start[0]
            clamped = self._clamp_to_page(page_index, event.position())
            if clamped is not None:
                self._shape_current = fitz.Point(clamped.x(), clamped.y())
                self.viewport().update()
            event.accept()
            return
        if self._selecting and (event.buttons() & Qt.MouseButton.LeftButton):
            pos = event.position()
            if (
                abs(pos.x() - self._press_pos.x())
                + abs(pos.y() - self._press_pos.y())
                > 3
            ):
                self._drag_moved = True
            if self._drag_moved:
                chars = self._selection_chars_page()
                if chars:
                    hit = self._viewport_to_page(pos)
                    if hit is not None and hit[0] == self._selection_page:
                        index = self._nearest_char_index(chars, hit[1])
                    elif hit is not None and hit[0] > self._selection_page:
                        index = len(chars) - 1
                    elif hit is not None and hit[0] < self._selection_page:
                        index = 0
                    else:
                        rects = self.page_rects()
                        rect_index = self._rect_index_for_page(
                            self._selection_page
                        )
                        if rect_index < len(rects):
                            rect = rects[rect_index]
                            content_y = (
                                pos.y()
                                + self.verticalScrollBar().value()
                            )
                            index = (
                                0
                                if content_y < rect.center().y()
                                else len(chars) - 1
                            )
                        else:
                            index = self._anchor_char
                    self._sel_start = min(self._anchor_char, index)
                    self._sel_end = max(self._anchor_char, index)
                    self._set_selection_state(True)
                    self.selectionUpdated.emit()
                    self.viewport().update()
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if (
            self._shape_start is not None
            and event.button() == Qt.MouseButton.LeftButton
        ):
            page_index, start = self._shape_start
            end = self._shape_current
            self._shape_start = None
            self._shape_current = None
            self.viewport().update()
            if end is not None:
                p0 = QPointF(start.x, start.y)
                p1 = QPointF(end.x, end.y)
                dx = abs(p1.x() - p0.x())
                dy = abs(p1.y() - p0.y())
                tool = self._tool
                if tool == EditTool.Redact:
                    if dx >= 3 and dy >= 3:
                        rect = QRectF(
                            min(p0.x(), p1.x()),
                            min(p0.y(), p1.y()),
                            dx,
                            dy,
                        )
                        self.redactRequested.emit(page_index, rect)
                    else:
                        self.statusMessage.emit(t("view.drag_redact_area"))
                elif tool in (EditTool.Rect, EditTool.Ellipse):
                    if dx >= 3 and dy >= 3:
                        self.shapeRequested.emit(
                            page_index, tool.value, p0, p1
                        )
                    else:
                        self.statusMessage.emit(t("view.drag_draw_shape"))
                elif tool in (EditTool.Line, EditTool.Arrow):
                    if dx + dy >= 3:
                        self.shapeRequested.emit(
                            page_index, tool.value, p0, p1
                        )
                    else:
                        self.statusMessage.emit(t("view.drag_draw_shape"))
            event.accept()
            return
        if (
            self._selecting
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._selecting = False
            if not self._drag_moved:
                self._clear_selection()
            elif not self.has_selection():
                self._clear_selection()
            else:
                self.selectionUpdated.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_context_menu(self, pos) -> None:
        menu = QMenu(self.viewport())
        image_hit: tuple[int, int] | None = None
        shape_hit: tuple[int, str] | None = None
        hit = self._viewport_to_page(QPointF(pos))
        if hit is not None and self._document is not None:
            try:
                found_shape = self._document.shape_at(hit[0], hit[1])
            except Exception:
                found_shape = None
            if found_shape is not None:
                shape_id, _kind, rect = found_shape
                shape_hit = (hit[0], shape_id)
                self._clear_selection()
                self._clear_image_selection()
                self._selected_shape = (hit[0], shape_id, rect)
                self.viewport().update()
            else:
                try:
                    found = self._document.image_at(hit[0], hit[1])
                except Exception:
                    found = None
                if found is not None:
                    xref, rect = found
                    image_hit = (hit[0], xref)
                    self._clear_selection()
                    self._clear_image_selection()
                    self._selected_image = (hit[0], xref, rect)
                    self.viewport().update()
                else:
                    self._clear_image_selection()
        else:
            self._clear_image_selection()
        if shape_hit is not None:
            delete_action = menu.addAction(t("menu.delete_shape"))
            page_index, shape_id = shape_hit
            delete_action.triggered.connect(
                lambda checked=False, p=page_index, s=shape_id: (
                    self.deleteShapeRequested.emit(p, s)
                )
            )
            menu.addSeparator()
        elif image_hit is not None:
            delete_action = menu.addAction(t("menu.delete_image"))
            page_index, xref = image_hit
            delete_action.triggered.connect(
                lambda checked=False, p=page_index, x=xref: (
                    self.deleteImageRequested.emit(p, x)
                )
            )
            menu.addSeparator()
        has_selection = self.has_selection()
        copy_action = menu.addAction(t("menu.copy_selection"))
        copy_action.setEnabled(has_selection)
        copy_action.triggered.connect(self._copy_from_menu)
        highlight_action = menu.addAction(t("menu.highlight_selection"))
        highlight_action.setEnabled(has_selection)
        highlight_action.triggered.connect(self._highlight_from_menu)
        redact_action = menu.addAction(t("menu.redact_selection"))
        redact_action.setEnabled(has_selection)
        redact_action.triggered.connect(
            lambda checked=False: self.redactSelectionRequested.emit()
        )
        menu.addSeparator()
        copy_page = menu.addAction(t("menu.copy_page_text"))
        copy_page.triggered.connect(
            lambda checked=False: self.copyPageTextRequested.emit()
        )
        menu.addSeparator()
        rotate_cw = menu.addAction(t("menu.rotate_cw_page"))
        rotate_cw.triggered.connect(
            lambda checked=False: self.rotateRequested.emit(90)
        )
        rotate_ccw = menu.addAction(t("menu.rotate_ccw_page"))
        rotate_ccw.triggered.connect(
            lambda checked=False: self.rotateRequested.emit(-90)
        )
        menu.exec(self.viewport().mapToGlobal(pos))

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self._selected_shape is not None:
                page_index, shape_id, _rect = self._selected_shape
                self.deleteShapeRequested.emit(page_index, shape_id)
                event.accept()
                return
            if (
                self._tool == EditTool.Select
                and self._selected_image is not None
            ):
                page_index, xref, _rect = self._selected_image
                self.deleteImageRequested.emit(page_index, xref)
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape and (
            self._selected_image is not None or self._selected_shape is not None
        ):
            self._clear_image_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def _copy_from_menu(self) -> None:
        if self.copy_selection():
            self.statusMessage.emit(t("status.copied_selection"))

    def _highlight_from_menu(self) -> None:
        self.highlight_selection()


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle("FarisPDF")
        self.resize(1000, 700)
        self.setAcceptDrops(True)

        self.settings = (
            settings if settings is not None else QSettings("FarisPDF", "FarisPDF")
        )
        saved_language = str(self.settings.value("language", "") or "")
        set_language(
            saved_language if saved_language in LANGUAGES else system_language()
        )
        self._apply_layout_direction()
        self._default_style_name = QApplication.style().objectName()
        self._default_palette = QPalette(QApplication.palette())
        self._current_path: str | None = None
        self._pending_restore: tuple[int, float, bool] | None = None
        self._password_attempts = 0
        self._bookmarks_path = (
            Path(
                QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.AppDataLocation
                )
            )
            / "bookmarks.json"
        )
        self._bookmarks = self._load_bookmarks()

        self.document = PdfDocument(self)

        self.view = PdfView(self)
        self.view.setDocument(self.document)
        self.view.setPageMode(PageMode.MultiPage)
        self.view.setZoomFactor(1.0)
        self.setCentralWidget(self.view)
        self.document.statusChanged.connect(self._on_status_changed)
        self.view.pageNavigator().currentPageChanged.connect(
            self._on_current_page_changed
        )

        self.search_model = PdfSearchModel(self)
        self.search_model.setDocument(self.document)
        self.view.setSearchModel(self.search_model)
        self.search_model.countChanged.connect(self._on_search_count_changed)
        self.view.currentSearchResultIndexChanged.connect(
            self._on_search_index_changed
        )
        self.view.selectionChanged.connect(self._on_selection_changed)
        self.view.selectionUpdated.connect(self._update_selection_bar)
        self.view.highlightAdded.connect(self._on_highlight_added)
        self.view.redactionAdded.connect(self._on_redaction_added)
        self.view.copyPageTextRequested.connect(self._copy_page_text)
        self.view.redactSelectionRequested.connect(
            self._on_redact_selection_requested
        )
        self.view.statusMessage.connect(
            lambda message: self.statusBar().showMessage(message, 2500)
        )
        self.view.rotateRequested.connect(self._rotate_page)
        self.view.addTextRequested.connect(self._on_add_text_requested)
        self.view.editTextRequested.connect(self._on_edit_text_requested)
        self.view.insertImageRequested.connect(self._on_insert_image_requested)
        self.view.insertSignatureRequested.connect(
            self._on_insert_signature_requested
        )
        self.view.deleteImageRequested.connect(self._apply_delete_image)
        self.view.deleteShapeRequested.connect(self._apply_delete_shape)
        self.view.shapeRequested.connect(self._on_shape_requested)
        self.view.redactRequested.connect(self._on_redact_requested)
        self.view.horizontalScrollBar().valueChanged.connect(
            self._on_view_scrolled
        )
        self.view.verticalScrollBar().valueChanged.connect(
            self._on_view_scrolled
        )

        self.bookmark_model = QStandardItemModel(self)

        self._zoom_overlay = ZoomOverlay(self.view.viewport())
        self._zoom_overlay.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        self._overlay_hide_timer = QTimer(self)
        self._overlay_hide_timer.setSingleShot(True)
        self._overlay_hide_timer.timeout.connect(self._on_overlay_timer_done)

        self._pinch_active = False
        self._pinch_base_zoom = 1.0
        self._pinch_target_zoom = 1.0
        self._pinch_anchor = QPointF()
        self._pinch_idle_timer = QTimer(self)
        self._pinch_idle_timer.setSingleShot(True)
        self._pinch_idle_timer.setInterval(PINCH_IDLE_MS)
        self._pinch_idle_timer.timeout.connect(self._finish_pinch)

        self._fit_mode = False
        self._fit_session_active = False
        self._fit_snapshot_base = 1.0
        self._refit_timer = QTimer(self)
        self._refit_timer.setSingleShot(True)
        self._refit_timer.setInterval(REFIT_INTERVAL_MS)
        self._refit_timer.timeout.connect(self._refit)

        self._thumb_box = QSize(120, 160)
        self.thumb_list = ThumbnailList(self)
        self.thumb_list.setToolTip(t("thumb_list.tooltip"))
        self.thumb_list.pageReorderRequested.connect(self._on_pages_reordered)
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setFlow(QListWidget.Flow.TopToBottom)
        self.thumb_list.setWrapping(False)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setIconSize(self._thumb_box)
        self.thumb_list.setSpacing(10)
        self.thumb_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.thumb_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.thumb_list.setMinimumWidth(THUMB_MIN_WIDTH + 26)
        self.thumb_list.currentRowChanged.connect(self._on_thumbnail_row_changed)
        self.thumb_list.viewport().installEventFilter(self)
        self.thumb_list.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.thumb_list.customContextMenuRequested.connect(
            self._show_thumb_context_menu
        )

        self._thumb_resize_timer = QTimer(self)
        self._thumb_resize_timer.setSingleShot(True)
        self._thumb_resize_timer.setInterval(120)
        self._thumb_resize_timer.timeout.connect(self._rerender_thumbnails)

        self.thumb_page = QWidget(self)
        thumb_page_layout = QVBoxLayout(self.thumb_page)
        thumb_page_layout.setContentsMargins(0, 0, 0, 0)
        thumb_page_layout.setSpacing(2)
        thumb_page_layout.addWidget(self.thumb_list, 1)
        self.thumb_button_bar = QWidget(self.thumb_page)
        self.thumb_buttons_layout = QHBoxLayout(self.thumb_button_bar)
        self.thumb_buttons_layout.setContentsMargins(4, 2, 4, 4)
        self.thumb_buttons_layout.setSpacing(2)
        thumb_page_layout.addWidget(self.thumb_button_bar)

        self.thumb_dock = QDockWidget(t("dock.thumbnails"), self)
        self.thumb_dock.setObjectName("thumbnailDock")
        self.thumb_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.thumb_dock.setWidget(self.thumb_page)
        self.thumb_dock.setMaximumWidth(THUMB_DOCK_MAX_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.thumb_dock)
        self.resizeDocks(
            [self.thumb_dock], [THUMB_DOCK_WIDTH], Qt.Orientation.Horizontal
        )

        self.outline_tree = QTreeView(self)
        self.outline_tree.setHeaderHidden(True)
        self.outline_tree.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.outline_tree.setModel(self.bookmark_model)
        self.outline_tree.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.outline_tree.setUniformRowHeights(True)
        self.outline_tree.clicked.connect(self._on_outline_clicked)
        self.outline_empty = QLabel(t("outline.empty"), self)
        self.outline_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.outline_empty.setWordWrap(True)
        self.outline_empty.setEnabled(False)
        outline_page = QWidget(self)
        outline_layout = QVBoxLayout(outline_page)
        outline_layout.setContentsMargins(4, 4, 4, 4)
        outline_layout.addWidget(self.outline_tree)
        outline_layout.addWidget(self.outline_empty)

        self.bookmark_list = QListWidget(self)
        self.bookmark_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.bookmark_list.setUniformItemSizes(True)
        self.bookmark_list.itemClicked.connect(self._on_bookmark_clicked)
        self.add_bookmark_btn = QToolButton(self)
        self.add_bookmark_btn.setText(t("bookmark.add"))
        self.add_bookmark_btn.setToolTip(t("bookmark.add_tooltip"))
        self.add_bookmark_btn.clicked.connect(self._add_bookmark)
        self.rename_bookmark_btn = QToolButton(self)
        self.rename_bookmark_btn.setText(t("bookmark.rename"))
        self.rename_bookmark_btn.clicked.connect(self._rename_bookmark)
        self.delete_bookmark_btn = QToolButton(self)
        self.delete_bookmark_btn.setText(t("bookmark.delete"))
        self.delete_bookmark_btn.clicked.connect(self._delete_bookmark)
        bookmark_buttons = QHBoxLayout()
        bookmark_buttons.setContentsMargins(0, 0, 0, 0)
        bookmark_buttons.addWidget(self.add_bookmark_btn)
        bookmark_buttons.addWidget(self.rename_bookmark_btn)
        bookmark_buttons.addWidget(self.delete_bookmark_btn)
        bookmark_buttons.addStretch(1)
        bookmarks_page = QWidget(self)
        bookmarks_layout = QVBoxLayout(bookmarks_page)
        bookmarks_layout.setContentsMargins(4, 4, 4, 4)
        bookmarks_layout.addWidget(self.bookmark_list)
        bookmarks_layout.addLayout(bookmark_buttons)

        self.bookmark_tabs = QTabWidget(self)
        self.bookmark_tabs.addTab(outline_page, t("bookmark.tab_outline"))
        self.bookmark_tabs.addTab(bookmarks_page, t("bookmark.tab_mine"))
        self.bookmark_tabs.currentChanged.connect(self._expand_outline)
        self.bookmark_dock = QDockWidget(t("dock.bookmarks"), self)
        self.bookmark_dock.setObjectName("bookmarkDock")
        self.bookmark_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.bookmark_dock.setWidget(self.bookmark_tabs)
        self.bookmark_dock.visibilityChanged.connect(self._expand_outline)
        self.bookmark_dock.setMaximumWidth(THUMB_DOCK_MAX_WIDTH)
        self.addDockWidget(
            Qt.DockWidgetArea.LeftDockWidgetArea, self.bookmark_dock
        )
        self.tabifyDockWidget(self.thumb_dock, self.bookmark_dock)
        self.thumb_dock.raise_()

        self.open_action = QAction(t("action.open"), self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._choose_file)

        self.print_action = QAction(t("action.print"), self)
        self.print_action.setShortcut(QKeySequence.StandardKey.Print)
        self.print_action.triggered.connect(self._print_document)

        self.export_action = QAction(t("action.export"), self)
        self.export_action.triggered.connect(self._export_current_page)

        self.find_action = QAction(t("action.find"), self)
        self.find_action.setShortcut(QKeySequence.StandardKey.Find)
        self.find_action.triggered.connect(self._focus_search)

        self.find_next_action = QAction(t("action.find_next"), self)
        self.find_next_action.setShortcut(QKeySequence("F3"))
        self.find_next_action.triggered.connect(self._search_next)

        self.find_prev_action = QAction(t("action.find_prev"), self)
        self.find_prev_action.setShortcut(QKeySequence("Shift+F3"))
        self.find_prev_action.triggered.connect(self._search_previous)

        self.copy_text_action = QAction(t("action.copy_page_text"), self)
        self.copy_text_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.copy_text_action.triggered.connect(self._copy_page_text)

        self.copy_selection_action = QAction(t("action.copy_selection"), self)
        self.copy_selection_action.setShortcut(QKeySequence.StandardKey.Copy)
        self.copy_selection_action.setEnabled(False)
        self.copy_selection_action.triggered.connect(self._copy_selection)

        self.highlight_selection_action = QAction(t("action.highlight_selection"), self)
        self.highlight_selection_action.setShortcut(
            QKeySequence("Ctrl+Shift+H")
        )
        self.highlight_selection_action.setEnabled(False)
        self.highlight_selection_action.triggered.connect(
            self._highlight_selection
        )

        self.redact_selection_action = QAction(t("action.redact_selection"), self)
        self.redact_selection_action.setEnabled(False)
        self.redact_selection_action.triggered.connect(
            self._on_redact_selection_requested
        )

        self.rotate_cw_action = QAction(t("action.rotate_cw"), self)
        self.rotate_cw_action.setShortcut(QKeySequence("Ctrl+R"))
        self.rotate_cw_action.triggered.connect(lambda: self._rotate_page(90))

        self.rotate_ccw_action = QAction(t("action.rotate_ccw"), self)
        self.rotate_ccw_action.setShortcut(QKeySequence("Ctrl+Shift+R"))
        self.rotate_ccw_action.triggered.connect(
            lambda: self._rotate_page(-90)
        )

        self.zoom_out_action = QAction(t("action.zoom_out"), self)
        self.zoom_out_action.setShortcut(QKeySequence.StandardKey.ZoomOut)
        self.zoom_out_action.triggered.connect(self._zoom_out)

        self.zoom_in_action = QAction(t("action.zoom_in"), self)
        self.zoom_in_action.setShortcut(QKeySequence.StandardKey.ZoomIn)
        self.zoom_in_action.triggered.connect(self._zoom_in)

        self.fit_width_action = QAction(t("action.fit_width"), self)
        self.fit_width_action.setShortcut(QKeySequence("Ctrl+0"))
        self.fit_width_action.triggered.connect(self._fit_width)

        self.prev_page_action = QAction("◀", self)
        self.prev_page_action.setToolTip(t("action.prev_page_tip"))
        self.prev_page_action.triggered.connect(
            lambda checked=False: self._step_page(-1)
        )
        self.next_page_action = QAction("▶", self)
        self.next_page_action.setToolTip(t("action.next_page_tip"))
        self.next_page_action.triggered.connect(
            lambda checked=False: self._step_page(1)
        )

        self.page_mode_group = QActionGroup(self)
        self.single_page_action = QAction(t("action.single_page"), self)
        self.single_page_action.setCheckable(True)
        self.single_page_action.triggered.connect(
            lambda: self._set_page_mode(PageMode.SinglePage)
        )
        self.continuous_action = QAction(t("action.continuous"), self)
        self.continuous_action.setCheckable(True)
        self.continuous_action.setChecked(True)
        self.continuous_action.triggered.connect(
            lambda: self._set_page_mode(PageMode.MultiPage)
        )
        self.page_mode_group.addAction(self.single_page_action)
        self.page_mode_group.addAction(self.continuous_action)

        self.fullscreen_action = QAction(t("action.fullscreen"), self)
        self.fullscreen_action.setCheckable(True)
        self.fullscreen_action.setShortcut(QKeySequence.StandardKey.FullScreen)
        self.fullscreen_action.triggered.connect(self._toggle_fullscreen)

        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for key, label_key in (
            ("system", "theme.system"),
            ("light", "theme.light"),
            ("dark", "theme.dark"),
        ):
            action = QAction(t(label_key), self)
            action.setCheckable(True)
            action.triggered.connect(
                lambda checked=False, k=key: self._set_theme(k)
            )
            self.theme_group.addAction(action)
            self.theme_actions[key] = action

        self.thumb_action = QAction(t("action.thumbnails"), self)
        self.thumb_action.setCheckable(True)
        self.thumb_action.setChecked(True)
        self.thumb_action.setShortcut(QKeySequence("Ctrl+B"))
        self.thumb_action.triggered.connect(
            lambda checked=False: self._toggle_dock(self.thumb_dock)
        )
        self.bookmark_action = QAction(t("action.bookmarks"), self)
        self.bookmark_action.setCheckable(True)
        self.bookmark_action.setChecked(True)
        self.bookmark_action.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.bookmark_action.triggered.connect(
            lambda checked=False: self._toggle_dock(self.bookmark_dock)
        )
        self.thumb_dock.visibilityChanged.connect(self._sync_dock_actions)
        self.bookmark_dock.visibilityChanged.connect(self._sync_dock_actions)
        self.add_bookmark_action = QAction(t("action.add_bookmark"), self)
        self.add_bookmark_action.setShortcut(QKeySequence("Ctrl+D"))
        self.add_bookmark_action.triggered.connect(self._add_bookmark)

        self.save_as_action = QAction(t("action.save_as"), self)
        self.save_as_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.save_as_action.triggered.connect(self._save_as)

        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_specs = (
            (EditTool.Select, "tool.select"),
            (EditTool.AddText, "tool.add_text"),
            (EditTool.EditText, "tool.edit_text"),
            (EditTool.Image, "tool.image"),
            (EditTool.Signature, "tool.signature"),
            (EditTool.Rect, "tool.rect"),
            (EditTool.Ellipse, "tool.ellipse"),
            (EditTool.Line, "tool.line"),
            (EditTool.Arrow, "tool.arrow"),
            (EditTool.Redact, "tool.redact"),
        )
        self.tool_actions: dict[EditTool, QAction] = {}
        for tool, key in self._tool_specs:
            action = QAction(t(f"{key}.label"), self)
            action.setCheckable(True)
            action.setToolTip(t(f"{key}.tip"))
            action.setChecked(tool == EditTool.Select)
            action.triggered.connect(
                lambda checked=False, t=tool: self._set_tool(t)
            )
            self.tool_group.addAction(action)
            self.tool_actions[tool] = action

        self.edit_color_combo = QComboBox(self)
        for key, rgb in EDIT_COLORS:
            self.edit_color_combo.addItem(t(f"color.{key}"), rgb)
        self.edit_color_combo.setCurrentIndex(1)
        self.edit_color_combo.setFixedWidth(64)
        self.edit_color_combo.setToolTip(t("edit.color_tip"))
        self.edit_width_spin = QSpinBox(self)
        self.edit_width_spin.setRange(1, 16)
        self.edit_width_spin.setValue(2)
        self.edit_width_spin.setFixedWidth(52)
        self.edit_width_spin.setToolTip(t("edit.width_tip"))

        self.insert_blank_action = QAction(t("page.insert_blank"), self)
        self.insert_blank_action.triggered.connect(self._insert_blank_page)
        self.duplicate_page_action = QAction(t("page.duplicate"), self)
        self.duplicate_page_action.triggered.connect(self._duplicate_page)
        self.delete_page_action = QAction(t("page.delete"), self)
        self.delete_page_action.triggered.connect(self._delete_page)
        self.move_page_up_action = QAction(t("page.move_up"), self)
        self.move_page_up_action.triggered.connect(
            lambda: self._move_page(-1)
        )
        self.move_page_down_action = QAction(t("page.move_down"), self)
        self.move_page_down_action.triggered.connect(lambda: self._move_page(1))
        self.extract_page_action = QAction(t("page.extract"), self)
        self.extract_page_action.triggered.connect(self._extract_page)
        self.page_actions = [
            self.insert_blank_action,
            self.duplicate_page_action,
            self.delete_page_action,
            self.move_page_up_action,
            self.move_page_down_action,
            self.extract_page_action,
        ]
        self._build_thumb_buttons()

        self.file_menu = self.menuBar().addMenu(t("menu.file"))
        self.file_menu.addAction(self.open_action)
        self.recent_menu = self.file_menu.addMenu(t("menu.recent"))
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.save_as_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.print_action)
        self.file_menu.addAction(self.export_action)

        self.edit_menu = self.menuBar().addMenu(t("menu.edit"))
        self.edit_menu.addAction(self.find_action)
        self.edit_menu.addAction(self.find_next_action)
        self.edit_menu.addAction(self.find_prev_action)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.copy_selection_action)
        self.edit_menu.addAction(self.highlight_selection_action)
        self.edit_menu.addAction(self.redact_selection_action)
        self.edit_menu.addAction(self.copy_text_action)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.tool_actions[EditTool.Select])

        self.view_menu = self.menuBar().addMenu(t("menu.view"))
        self.view_menu.addAction(self.zoom_in_action)
        self.view_menu.addAction(self.zoom_out_action)
        self.view_menu.addAction(self.fit_width_action)
        self.view_menu.addSeparator()
        self.page_mode_menu = self.view_menu.addMenu(t("menu.page_modes"))
        self.page_mode_menu.addAction(self.continuous_action)
        self.page_mode_menu.addAction(self.single_page_action)
        self.view_menu.addAction(self.fullscreen_action)
        self.theme_menu = self.view_menu.addMenu(t("menu.appearance"))
        for action in self.theme_actions.values():
            self.theme_menu.addAction(action)
        self.language_menu = self.view_menu.addMenu(t("menu.language"))
        self.language_group = QActionGroup(self)
        self.language_group.setExclusive(True)
        self.language_actions: dict[str, QAction] = {}
        for code, native_name in LANGUAGES.items():
            action = QAction(native_name, self)
            action.setCheckable(True)
            action.setChecked(code == get_language())
            action.triggered.connect(
                lambda checked=False, c=code: self._set_language(c)
            )
            self.language_group.addAction(action)
            self.language_menu.addAction(action)
            self.language_actions[code] = action
        self.view_menu.addSeparator()
        self.view_menu.addAction(self.thumb_action)
        self.view_menu.addAction(self.bookmark_action)
        self.view_menu.addSeparator()
        self.view_menu.addAction(self.add_bookmark_action)

        self.page_menu = self.menuBar().addMenu(t("menu.page"))
        self.page_menu.addAction(self.insert_blank_action)
        self.page_menu.addAction(self.duplicate_page_action)
        self.page_menu.addAction(self.delete_page_action)
        self.page_menu.addSeparator()
        self.page_menu.addAction(self.move_page_up_action)
        self.page_menu.addAction(self.move_page_down_action)
        self.page_menu.addSeparator()
        self.page_menu.addAction(self.extract_page_action)
        self.page_menu.addSeparator()
        self.page_menu.addAction(self.rotate_cw_action)
        self.page_menu.addAction(self.rotate_ccw_action)

        self.zoom_label = QToolButton(self)
        self.zoom_label.setText("100%")
        self.zoom_label.setToolTip(t("zoom.tip"))
        self.zoom_label.setMinimumWidth(62)
        self.zoom_label.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly
        )
        self.zoom_label.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        zoom_menu = QMenu(self.zoom_label)
        zoom_menu.addAction(self.fit_width_action)
        zoom_menu.addSeparator()
        for percent in (50, 75, 100, 125, 150, 200):
            preset = zoom_menu.addAction(f"{percent}%")
            preset.triggered.connect(
                lambda checked=False, value=percent: self._set_zoom_percent(
                    value
                )
            )
        self.zoom_label.setMenu(zoom_menu)

        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.valueChanged.connect(self._jump_to_page)

        self.page_total_label = QLabel()

        self.search_field = QLineEdit(self)
        self.search_field.setPlaceholderText(t("search.placeholder"))
        self.search_field.setClearButtonEnabled(True)
        self.search_field.setFixedWidth(170)
        self.search_field.textChanged.connect(self._on_search_text_changed)
        self.search_field.returnPressed.connect(self._search_next)
        self.search_field.installEventFilter(self)
        self.search_prev_btn = QToolButton(self)
        self.search_prev_btn.setText("▲")
        self.search_prev_btn.setToolTip(t("search.prev_tip"))
        self.search_prev_btn.clicked.connect(self._search_previous)
        self.search_next_btn = QToolButton(self)
        self.search_next_btn.setText("▼")
        self.search_next_btn.setToolTip(t("search.next_tip"))
        self.search_next_btn.clicked.connect(self._search_next)
        self.search_label = QLabel(self)
        self.search_label.setMinimumWidth(52)

        self.main_toolbar = QToolBar(t("toolbar.main"), self)
        self.main_toolbar.setObjectName("mainToolbar")
        self.addToolBar(self.main_toolbar)
        self.main_toolbar.addAction(self.open_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.thumb_action)
        self.main_toolbar.addAction(self.bookmark_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.prev_page_action)
        self.main_toolbar.addWidget(self.page_spin)
        self.main_toolbar.addWidget(self.page_total_label)
        self.main_toolbar.addAction(self.next_page_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.zoom_out_action)
        self.main_toolbar.addWidget(self.zoom_label)
        self.main_toolbar.addAction(self.zoom_in_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addWidget(self.search_field)
        self.main_toolbar.addWidget(self.search_prev_btn)
        self.main_toolbar.addWidget(self.search_next_btn)
        self.main_toolbar.addWidget(self.search_label)
        spacer = QWidget(self.main_toolbar)
        spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.main_toolbar.addWidget(spacer)
        self.main_toolbar.addAction(self.export_action)
        self.main_toolbar.addAction(self.print_action)
        self.main_toolbar.addAction(self.fullscreen_action)

        self.addToolBarBreak()
        edit_toolbar = QToolBar(t("toolbar.edit"), self)
        edit_toolbar.setObjectName("editToolbar")
        self.addToolBar(edit_toolbar)
        self.edit_toolbar = edit_toolbar
        edit_toolbar.addAction(self.tool_actions[EditTool.Select])
        edit_toolbar.addSeparator()
        self.edit_group_text_label = self._group_label(
            t("group.text"), edit_toolbar
        )
        edit_toolbar.addWidget(self.edit_group_text_label)
        edit_toolbar.addAction(self.tool_actions[EditTool.AddText])
        edit_toolbar.addAction(self.tool_actions[EditTool.EditText])
        edit_toolbar.addSeparator()
        self.edit_group_insert_label = self._group_label(
            t("group.insert"), edit_toolbar
        )
        edit_toolbar.addWidget(self.edit_group_insert_label)
        edit_toolbar.addAction(self.tool_actions[EditTool.Image])
        edit_toolbar.addAction(self.tool_actions[EditTool.Signature])
        edit_toolbar.addSeparator()
        self.edit_group_draw_label = self._group_label(
            t("group.draw"), edit_toolbar
        )
        edit_toolbar.addWidget(self.edit_group_draw_label)
        for tool in (
            EditTool.Rect,
            EditTool.Ellipse,
            EditTool.Line,
            EditTool.Arrow,
        ):
            edit_toolbar.addAction(self.tool_actions[tool])
        self.edit_props_sep_start = edit_toolbar.addSeparator()
        self.edit_color_widget = QWidget(self)
        color_layout = QHBoxLayout(self.edit_color_widget)
        color_layout.setContentsMargins(0, 0, 0, 0)
        color_layout.setSpacing(4)
        self.edit_color_label = QLabel(t("label.color"), self.edit_color_widget)
        color_layout.addWidget(self.edit_color_label)
        color_layout.addWidget(self.edit_color_combo)
        self.edit_color_action = edit_toolbar.addWidget(
            self.edit_color_widget
        )
        self.edit_width_widget = QWidget(self)
        width_layout = QHBoxLayout(self.edit_width_widget)
        width_layout.setContentsMargins(0, 0, 0, 0)
        width_layout.setSpacing(4)
        self.edit_width_label = QLabel(t("label.width"), self.edit_width_widget)
        width_layout.addWidget(self.edit_width_label)
        width_layout.addWidget(self.edit_width_spin)
        self.edit_width_action = edit_toolbar.addWidget(
            self.edit_width_widget
        )
        self.edit_props_sep_end = edit_toolbar.addSeparator()
        edit_toolbar.addAction(self.tool_actions[EditTool.Redact])
        self._update_edit_properties(EditTool.Select)
        self._build_selection_bar()

        self._set_document_loaded(False)
        self._rebuild_recent_menu()
        saved_theme = str(self.settings.value("theme", "system"))
        if saved_theme not in self.theme_actions:
            saved_theme = "system"
        self.theme_actions[saved_theme].setChecked(True)
        self._apply_theme(saved_theme)
        self._update_outline_state()
        self._refresh_bookmarks()
        self.statusBar().showMessage(t("status.ready"))
        QTimer.singleShot(0, self._restore_last_session)

    def _set_document_loaded(self, loaded: bool) -> None:
        for widget in (
            self.zoom_in_action,
            self.zoom_out_action,
            self.fit_width_action,
            self.rotate_cw_action,
            self.rotate_ccw_action,
            self.print_action,
            self.export_action,
            self.save_as_action,
            self.copy_text_action,
            self.add_bookmark_action,
            self.prev_page_action,
            self.next_page_action,
            self.page_spin,
            self.search_field,
            self.search_prev_btn,
            self.search_next_btn,
            self.add_bookmark_btn,
            self.rename_bookmark_btn,
            self.delete_bookmark_btn,
            self.edit_color_combo,
            self.edit_width_spin,
            self.thumb_insert_btn,
            self.thumb_duplicate_btn,
            self.thumb_up_btn,
            self.thumb_down_btn,
            self.thumb_delete_btn,
            self.thumb_more_btn,
            *self.tool_actions.values(),
            *self.page_actions,
        ):
            widget.setEnabled(loaded)
        self.copy_selection_action.setEnabled(False)
        self.highlight_selection_action.setEnabled(False)
        self.redact_selection_action.setEnabled(False)
        if not loaded:
            self.selection_bar.hide()
            self.tool_actions[EditTool.Select].setChecked(True)
            self.view.setTool(EditTool.Select)
        self._update_page_navigation()

    @staticmethod
    def _group_label(text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setEnabled(False)
        return label

    def _build_thumb_buttons(self) -> None:
        def make_button(text: str, tip: str, slot) -> QToolButton:
            button = QToolButton(self.thumb_button_bar)
            button.setText(text)
            button.setToolTip(tip)
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda checked=False: slot())
            self.thumb_buttons_layout.addWidget(button)
            return button

        self.thumb_insert_btn = make_button(
            "＋", t("page.insert_blank"), self._insert_blank_page
        )
        self.thumb_duplicate_btn = make_button(
            t("thumb.copy"), t("page.duplicate"), self._duplicate_page
        )
        self.thumb_up_btn = make_button(
            "↑", t("page.move_up"), lambda: self._move_page(-1)
        )
        self.thumb_down_btn = make_button(
            "↓", t("page.move_down"), lambda: self._move_page(1)
        )
        self.thumb_delete_btn = make_button(
            t("thumb.delete"), t("page.delete"), self._delete_page
        )
        self.thumb_more_btn = make_button(
            "⋯", t("thumb.more_tip"), lambda: None
        )
        more_menu = QMenu(self.thumb_more_btn)
        more_menu.addAction(self.extract_page_action)
        more_menu.addSeparator()
        more_menu.addAction(self.rotate_cw_action)
        more_menu.addAction(self.rotate_ccw_action)
        self.thumb_more_btn.setMenu(more_menu)
        self.thumb_more_btn.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.thumb_buttons_layout.addStretch(1)

    def _update_page_navigation(self) -> None:
        count = (
            self.document.pageCount()
            if self.document.status() == PdfDocument.Status.Ready
            else 0
        )
        if count <= 0:
            for widget in (
                self.prev_page_action,
                self.next_page_action,
                self.thumb_up_btn,
                self.thumb_down_btn,
                self.move_page_up_action,
                self.move_page_down_action,
            ):
                widget.setEnabled(False)
            return
        page = min(
            max(self.view.pageNavigator().currentPage(), 0), count - 1
        )
        can_up = page > 0
        can_down = page < count - 1
        self.prev_page_action.setEnabled(can_up)
        self.next_page_action.setEnabled(can_down)
        self.thumb_up_btn.setEnabled(can_up)
        self.thumb_down_btn.setEnabled(can_down)
        self.move_page_up_action.setEnabled(can_up)
        self.move_page_down_action.setEnabled(can_down)

    def _step_page(self, step: int) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or self.document.pageCount() == 0
        ):
            return
        page = max(self.view.pageNavigator().currentPage(), 0) + step
        if 0 <= page < self.document.pageCount():
            self._jump_to_page(page + 1)

    def _set_zoom_percent(self, percent: int) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or self.document.pageCount() == 0
        ):
            return
        self._smooth_zoom_to(percent / 100.0)

    def _show_thumb_context_menu(self, pos) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or self.document.pageCount() == 0
        ):
            return
        item = self.thumb_list.itemAt(pos)
        if item is None:
            return
        row = self.thumb_list.row(item)
        if row >= 0 and row != self.thumb_list.currentRow():
            self.thumb_list.setCurrentRow(row)
        menu = QMenu(self.thumb_list)
        menu.addAction(self.insert_blank_action)
        menu.addAction(self.duplicate_page_action)
        menu.addAction(self.delete_page_action)
        menu.addSeparator()
        menu.addAction(self.move_page_up_action)
        menu.addAction(self.move_page_down_action)
        menu.addAction(self.extract_page_action)
        menu.addSeparator()
        menu.addAction(self.rotate_cw_action)
        menu.addAction(self.rotate_ccw_action)
        menu.exec(self.thumb_list.viewport().mapToGlobal(pos))

    def _build_selection_bar(self) -> None:
        bar = QFrame(self.view.viewport())
        bar.setObjectName("selectionBar")
        bar.setFrameShape(QFrame.Shape.StyledPanel)
        bar.setFrameShadow(QFrame.Shadow.Raised)
        bar.setAutoFillBackground(True)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(2)

        def add_button(text: str, tip: str, slot) -> QPushButton:
            button = QPushButton(text, bar)
            button.setToolTip(tip)
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda checked=False: slot())
            layout.addWidget(button)
            return button

        self.selection_copy_btn = add_button(
            t("sel.copy"), t("sel.copy_tip"), self._copy_selection
        )
        self.selection_highlight_btn = add_button(
            t("sel.highlight"), t("sel.highlight_tip"), self._highlight_selection
        )
        self.selection_redact_btn = add_button(
            t("sel.redact"),
            t("sel.redact_tip"),
            self._on_redact_selection_requested,
        )
        bar.hide()
        self.selection_bar = bar

    def _on_view_scrolled(self, *args) -> None:
        if self.view.has_selection():
            self._update_selection_bar()

    def _update_selection_bar(self) -> None:
        if not hasattr(self, "selection_bar"):
            return
        if not self.view.has_selection():
            self.selection_bar.hide()
            return
        rect = self.view.selection_viewport_rect()
        if rect is None or rect.isEmpty():
            self.selection_bar.hide()
            return
        viewport = self.view.viewport()
        if not rect.intersects(QRectF(viewport.rect())):
            self.selection_bar.hide()
            return
        self.selection_bar.adjustSize()
        width = self.selection_bar.width()
        height = self.selection_bar.height()
        x = rect.center().x() - width / 2.0
        x = max(4.0, min(x, viewport.width() - width - 4.0))
        y = rect.top() - height - 8.0
        if y < 4.0:
            y = min(rect.bottom() + 8.0, viewport.height() - height - 4.0)
        y = max(4.0, y)
        self.selection_bar.move(int(round(x)), int(round(y)))
        self.selection_bar.show()
        self.selection_bar.raise_()

    def _ask_redact_fill(
        self, selection: bool = False
    ) -> tuple[float, float, float] | None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("redact.title"))
        target = t("redact.target_selection" if selection else "redact.target_rect")
        box.setText(t("redact.message", target=target))
        black_btn = box.addButton(t("redact.black"), QMessageBox.ButtonRole.AcceptRole)
        white_btn = box.addButton(t("redact.white"), QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = box.addButton(t("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is black_btn:
            return (0.0, 0.0, 0.0)
        if clicked is white_btn:
            return (1.0, 1.0, 1.0)
        return None

    def _on_redact_selection_requested(self) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or not self.view.has_selection()
        ):
            return
        fill = self._ask_redact_fill(selection=True)
        if fill is None:
            return
        if not self.view.redact_selection(fill):
            self.statusBar().showMessage(t("status.redact_selection_failed"), 3000)

    def _on_redaction_added(self, page: int) -> None:
        self._after_content_edit(page, "edit_action.redact")

    def _update_edit_properties(self, tool: EditTool) -> None:
        show_color = tool in (
            EditTool.AddText,
            EditTool.EditText,
            EditTool.Rect,
            EditTool.Ellipse,
            EditTool.Line,
            EditTool.Arrow,
        )
        show_width = tool in (
            EditTool.Rect,
            EditTool.Ellipse,
            EditTool.Line,
            EditTool.Arrow,
        )
        show_props = show_color or show_width
        self.edit_props_sep_start.setVisible(show_props)
        self.edit_color_action.setVisible(show_color)
        self.edit_color_widget.setVisible(show_color)
        self.edit_width_action.setVisible(show_width)
        self.edit_width_widget.setVisible(show_width)

    def _choose_file(self) -> None:
        start_dir = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        path, _ = QFileDialog.getOpenFileName(
            self, t("file.open_title"), start_dir, t("file.pdf_filter")
        )
        if path:
            self.open_pdf(path)

    def open_pdf(
        self,
        path: str,
        restore_page: int | None = None,
        restore_zoom: float | None = None,
        restore_fit: bool | None = None,
    ) -> None:
        self._pinch_idle_timer.stop()
        self._overlay_hide_timer.stop()
        self._pinch_active = False
        self._zoom_overlay.hide()
        self._refit_timer.stop()
        self._fit_session_active = False
        self._set_tool(EditTool.Select)
        self.document.close()
        self._fit_mode = True
        if (
            restore_page is None
            and restore_zoom is None
            and restore_fit is None
        ):
            self._pending_restore = None
        else:
            self._pending_restore = (
                max(0, restore_page or 0),
                restore_zoom if restore_zoom is not None else 1.0,
                True if restore_fit is None else restore_fit,
            )
        self._password_attempts = 0
        self._current_path = path
        self.bookmark_model.clear()
        self._update_outline_state()
        self.setWindowTitle(f"{Path(path).name} - FarisPDF")
        self.document.load(path)

    def _on_status_changed(self, status: PdfDocument.Status) -> None:
        if status == PdfDocument.Status.Ready:
            self._password_attempts = 0
            pages = self.document.pageCount()
            page0, zoom, fit = self._pending_restore or (0, 1.0, True)
            self._pending_restore = None
            page0 = min(max(page0, 0), max(pages - 1, 0))
            self.page_spin.blockSignals(True)
            self.page_spin.setRange(1, max(pages, 1))
            self.page_spin.setValue(page0 + 1)
            self.page_spin.blockSignals(False)
            self.page_total_label.setText(t("page.total", pages=pages))
            self._load_thumbnails()
            self._refresh_bookmarks()
            self._populate_outline()
            self._update_outline_state()
            self._set_document_loaded(True)
            self._refit_timer.stop()
            self._fit_mode = fit
            self._apply_zoom(self._fit_zoom() if fit else zoom)
            if page0 > 0:
                self.view.pageNavigator().jump(page0, QPointF(0.0, 0.0))
            else:
                self.view.horizontalScrollBar().setValue(0)
                self.view.verticalScrollBar().setValue(0)
            self._sync_thumbnail_selection(page0)
            self._update_zoom_label()
            self._restart_search()
            self._update_page_navigation()
            if self._current_path:
                self._remember_file(self._current_path)
            self._schedule_session_save()
            self.statusBar().showMessage(t("status.page_count", pages=pages))
        elif status == PdfDocument.Status.Error:
            if self.document.error() == PdfDocument.Error.IncorrectPassword:
                self._prompt_password()
                return
            self._reset_after_error()
            QMessageBox.warning(
                self,
                t("error.open_title"),
                t("error.open_message", error=self.document.error().name),
            )

    def _reset_after_error(self) -> None:
        self.thumb_list.clear()
        self.bookmark_list.clear()
        self.bookmark_model.clear()
        self._update_outline_state()
        self._set_document_loaded(False)
        self.page_total_label.clear()
        self.search_label.clear()
        self.statusBar().clearMessage()
        self.setWindowTitle("FarisPDF")
        self._current_path = None

    def _prompt_password(self) -> None:
        path = self._current_path
        if not path:
            return
        if self._password_attempts >= PASSWORD_ATTEMPTS:
            self._password_attempts = 0
            self._reset_after_error()
            QMessageBox.warning(
                self, t("error.open_title"), t("password.too_many")
            )
            return
        self._password_attempts += 1
        password, ok = QInputDialog.getText(
            self,
            t("password.title"),
            t("password.prompt", name=Path(path).name),
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            self._password_attempts = 0
            self._reset_after_error()
            self.statusBar().showMessage(t("status.cancelled_encrypted"), 3000)
            return
        self.document.setPassword(password)
        self.document.load(path)

    def _remember_file(self, path: str) -> None:
        path = str(Path(path).resolve())
        recent = [p for p in self._recent_files() if p != path]
        recent.insert(0, path)
        self.settings.setValue("recentFiles", recent[:RECENT_MAX])
        self._rebuild_recent_menu()

    def _recent_files(self) -> list[str]:
        value = self.settings.value("recentFiles", [])
        if isinstance(value, str):
            return [value] if value else []
        if not value:
            return []
        return [str(item) for item in value]

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        recent = [p for p in self._recent_files() if Path(p).is_file()]
        if not recent:
            empty = self.recent_menu.addAction(t("recent.empty"))
            empty.setEnabled(False)
            return
        for path in recent:
            action = self.recent_menu.addAction(Path(path).name)
            action.setToolTip(path)
            action.triggered.connect(
                lambda checked=False, p=path: self.open_pdf(p)
            )
        self.recent_menu.addSeparator()
        clear_action = self.recent_menu.addAction(t("recent.clear"))
        clear_action.triggered.connect(self._clear_recent)

    def _clear_recent(self) -> None:
        self.settings.setValue("recentFiles", [])
        self._rebuild_recent_menu()

    def _schedule_session_save(self) -> None:
        if not hasattr(self, "_session_timer"):
            self._session_timer = QTimer(self)
            self._session_timer.setSingleShot(True)
            self._session_timer.setInterval(400)
            self._session_timer.timeout.connect(self._save_session_now)
        self._session_timer.start()

    def _save_session_now(self) -> None:
        if (
            not self._current_path
            or self.document.status() != PdfDocument.Status.Ready
        ):
            return
        self.settings.setValue("lastFile", self._current_path)
        self.settings.setValue(
            "lastPage", self.view.pageNavigator().currentPage()
        )
        self.settings.setValue("lastFit", self._fit_mode)
        self.settings.setValue("lastZoom", self._effective_zoom())
        self.settings.sync()

    def _restore_last_session(self) -> None:
        if self._current_path is not None:
            return
        last = str(self.settings.value("lastFile", "") or "")
        if not last or not Path(last).is_file():
            return
        try:
            page = int(self.settings.value("lastPage", 0))
            zoom = float(self.settings.value("lastZoom", 1.0))
            fit = str(self.settings.value("lastFit", "true")).lower() in (
                "true",
                "1",
            )
        except (TypeError, ValueError):
            page, zoom, fit = 0, 1.0, True
        self.open_pdf(
            last,
            restore_page=max(page, 0),
            restore_zoom=zoom,
            restore_fit=fit,
        )

    def closeEvent(self, event) -> None:
        if hasattr(self, "_session_timer"):
            self._session_timer.stop()
        self._save_session_now()
        super().closeEvent(event)

    def _page_label(self, page: int) -> str:
        label = self.document.pageLabel(page)
        return label or str(page + 1)

    def _load_bookmarks(self) -> dict[str, list[dict]]:
        try:
            data = json.loads(
                self._bookmarks_path.read_text(encoding="utf-8")
            )
            if isinstance(data, dict):
                result: dict[str, list[dict]] = {}
                for key, items in data.items():
                    if not isinstance(items, list):
                        continue
                    cleaned = []
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        try:
                            page = int(item.get("page", 0))
                        except (TypeError, ValueError):
                            continue
                        title = str(item.get("title", "")).strip()
                        if title:
                            cleaned.append({"title": title, "page": page})
                    result[str(key)] = cleaned
                return result
        except (OSError, ValueError, TypeError):
            pass
        return {}

    def _save_bookmarks(self) -> None:
        try:
            self._bookmarks_path.parent.mkdir(parents=True, exist_ok=True)
            self._bookmarks_path.write_text(
                json.dumps(self._bookmarks, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _bookmark_key(self) -> str | None:
        if not self._current_path:
            return None
        return str(Path(self._current_path).resolve())

    def _current_bookmarks(self) -> list[dict]:
        key = self._bookmark_key()
        if not key:
            return []
        return self._bookmarks.get(key, [])

    def _refresh_bookmarks(self) -> None:
        self.bookmark_list.clear()
        ready = self.document.status() == PdfDocument.Status.Ready
        pages = self.document.pageCount() if ready else 0
        for index, bookmark in enumerate(self._current_bookmarks()):
            page = bookmark["page"]
            if page < 0 or (pages and page >= pages):
                continue
            item = QListWidgetItem(
                t(
                    "bookmark.item",
                    title=bookmark["title"],
                    page=self._page_label(page),
                )
            )
            item.setSizeHint(QSize(0, max(26, self.fontMetrics().height() + 10)))
            item.setData(Qt.ItemDataRole.UserRole, page)
            item.setData(Qt.ItemDataRole.UserRole + 1, index)
            self.bookmark_list.addItem(item)

    def _populate_outline(self) -> None:
        self.bookmark_model.clear()
        entries = self.document.outline()
        parents: dict[int, QStandardItem] = {}
        for level, title, page_index, location in entries:
            item = QStandardItem(title)
            item.setEditable(False)
            item.setData(page_index, Qt.ItemDataRole.UserRole)
            item.setData(location, Qt.ItemDataRole.UserRole + 1)
            parent: QStandardItem | None = None
            for parent_level in range(level - 1, 0, -1):
                if parent_level in parents:
                    parent = parents[parent_level]
                    break
            if parent is None:
                self.bookmark_model.appendRow(item)
            else:
                parent.appendRow(item)
            parents[level] = item
            for deeper in [key for key in parents if key > level]:
                del parents[deeper]

    def _on_outline_clicked(self, index) -> None:
        page = index.data(Qt.ItemDataRole.UserRole)
        if page is None:
            return
        try:
            page_index = int(page)
        except (TypeError, ValueError):
            return
        if page_index < 0 or page_index >= self.document.pageCount():
            return
        location = index.data(Qt.ItemDataRole.UserRole + 1)
        if not isinstance(location, QPointF):
            location = QPointF(0.0, 0.0)
        self.view.pageNavigator().jump(page_index, location)

    def _dock_is_active(self, dock: QDockWidget) -> bool:
        if dock.isFloating():
            return dock.isVisible()
        # 同一停靠区里被其他标签页盖住的 QDockWidget 仍报告可见，位置会被移到窗口外
        return dock.isVisible() and self.rect().intersects(dock.geometry())

    def _toggle_dock(self, dock: QDockWidget) -> None:
        if self._dock_is_active(dock):
            dock.hide()
        else:
            dock.show()
            dock.raise_()
        self._sync_dock_actions()

    def _sync_dock_actions(self, *args) -> None:
        if hasattr(self, "thumb_action"):
            self.thumb_action.setChecked(self.thumb_dock.isVisible())
            self.bookmark_action.setChecked(self.bookmark_dock.isVisible())

    def _expand_outline(self, *args) -> None:
        if self.outline_tree.isVisible():
            self.outline_tree.expandAll()

    def _update_outline_state(self, *args) -> None:
        has_outline = self.bookmark_model.rowCount(QModelIndex()) > 0
        self.outline_tree.setVisible(has_outline)
        self.outline_empty.setVisible(not has_outline)
        if has_outline:
            self.outline_tree.expandAll()
            QTimer.singleShot(0, self._expand_outline)

    def _on_bookmark_clicked(self, item: QListWidgetItem) -> None:
        page = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(page, int) and 0 <= page < self.document.pageCount():
            self._jump_to_page(page + 1)

    def _add_bookmark(self) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or self.document.pageCount() == 0
        ):
            return
        key = self._bookmark_key()
        if not key:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        default = t("bookmark.default_title", page=self._page_label(page))
        title, ok = QInputDialog.getText(
            self,
            t("bookmark.add_title"),
            t("bookmark.name_prompt"),
            QLineEdit.EchoMode.Normal,
            default,
        )
        if not ok:
            return
        title = title.strip() or default
        self._bookmarks.setdefault(key, []).append(
            {"title": title, "page": page}
        )
        self._save_bookmarks()
        self._refresh_bookmarks()
        self.bookmark_list.setCurrentRow(self.bookmark_list.count() - 1)
        self.bookmark_dock.show()
        self.bookmark_dock.raise_()
        self.statusBar().showMessage(t("status.bookmark_added", title=title), 2500)

    def _rename_bookmark(self) -> None:
        row = self.bookmark_list.currentRow()
        if row < 0:
            return
        item = self.bookmark_list.item(row)
        index = item.data(Qt.ItemDataRole.UserRole + 1)
        bookmarks = self._current_bookmarks()
        if not isinstance(index, int) or not (0 <= index < len(bookmarks)):
            return
        bookmark = bookmarks[index]
        title, ok = QInputDialog.getText(
            self,
            t("bookmark.rename_title"),
            t("bookmark.name_prompt"),
            QLineEdit.EchoMode.Normal,
            bookmark["title"],
        )
        if not ok or not title.strip():
            return
        bookmark["title"] = title.strip()
        self._save_bookmarks()
        self._refresh_bookmarks()
        self.bookmark_list.setCurrentRow(row)

    def _delete_bookmark(self) -> None:
        row = self.bookmark_list.currentRow()
        if row < 0:
            return
        item = self.bookmark_list.item(row)
        index = item.data(Qt.ItemDataRole.UserRole + 1)
        bookmarks = self._current_bookmarks()
        if not isinstance(index, int) or not (0 <= index < len(bookmarks)):
            return
        bookmarks.pop(index)
        key = self._bookmark_key()
        if key and not bookmarks:
            self._bookmarks.pop(key, None)
        self._save_bookmarks()
        self._refresh_bookmarks()

    def _focus_search(self) -> None:
        if not self.search_field.isEnabled():
            return
        self.search_field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_field.selectAll()

    def _on_search_text_changed(self, text: str) -> None:
        self.view.setCurrentSearchResultIndex(-1)
        self.search_model.setSearchString(text)
        if hasattr(self, "_search_pending_timer"):
            self._search_pending_timer.start()
        else:
            self._search_pending_timer = QTimer(self)
            self._search_pending_timer.setSingleShot(True)
            self._search_pending_timer.setInterval(450)
            self._search_pending_timer.timeout.connect(
                self._update_search_label
            )
            self._search_pending_timer.start()
        self._update_search_label()

    def _restart_search(self) -> None:
        text = self.search_field.text()
        self.view.setCurrentSearchResultIndex(-1)
        if text:
            self.search_model.setSearchString("")
            self.search_model.setSearchString(text)
        if hasattr(self, "_search_pending_timer"):
            self._search_pending_timer.start()
        self._update_search_label()

    def _on_search_count_changed(self, *args) -> None:
        if (
            self.search_model.count() > 0
            and self.view.currentSearchResultIndex() < 0
        ):
            self.view.setCurrentSearchResultIndex(0)
        self._update_search_label()

    def _on_search_index_changed(self, index: int) -> None:
        if (
            0 <= index < self.search_model.count()
            and self.document.status() == PdfDocument.Status.Ready
        ):
            result = self.search_model.resultAtIndex(index)
            if result is None:
                self._update_search_label()
                return
            page = result.page()
            if 0 <= page < self.document.pageCount():
                self.view.pageNavigator().jump(page, result.location())
        self._update_search_label()

    def _update_search_label(self) -> None:
        text = self.search_field.text()
        count = self.search_model.count()
        if not text:
            self.search_label.setText("")
            return
        if count <= 0:
            pending = (
                hasattr(self, "_search_pending_timer")
                and self._search_pending_timer.isActive()
            )
            self.search_label.setText("…" if pending else t("search.no_results"))
            return
        index = self.view.currentSearchResultIndex()
        if index < 0 or index >= count:
            index = 0
        self.search_label.setText(f"{index + 1}/{count}")

    def _step_search(self, step: int) -> None:
        count = self.search_model.count()
        if count <= 0:
            return
        current = self.view.currentSearchResultIndex()
        if current < 0 or current >= count:
            index = 0 if step > 0 else count - 1
        else:
            index = (current + step) % count
        self.view.setCurrentSearchResultIndex(index)

    def _search_next(self) -> None:
        self._step_search(1)

    def _search_previous(self) -> None:
        self._step_search(-1)

    def _copy_page_text(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        text = self.document.page_text(page)
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(t("status.copied_page_text", page=page + 1), 2500)

    def _copy_selection(self) -> None:
        if self.view.copy_selection():
            self.statusBar().showMessage(t("status.copied_selection"), 2500)

    def _highlight_selection(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        self.view.highlight_selection()

    def _on_selection_changed(self, has_selection: bool) -> None:
        enabled = (
            has_selection
            and self.document.status() == PdfDocument.Status.Ready
        )
        self.copy_selection_action.setEnabled(enabled)
        self.highlight_selection_action.setEnabled(enabled)
        self.redact_selection_action.setEnabled(enabled)
        if enabled:
            self.statusBar().showMessage(t("status.selection_hint"), 2500)
        self._update_selection_bar()

    def _on_highlight_added(self, page: int) -> None:
        self._refresh_thumbnail_page(page)
        if self.document.last_save_ok:
            self.statusBar().showMessage(t("status.highlight_saved"), 2500)
        else:
            self.statusBar().showMessage(
                t("status.highlight_readonly"), 4000
            )

    def _rotate_page(self, delta: int) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or self.document.pageCount() == 0
        ):
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        if not self.document.rotate_page(page, delta):
            self.statusBar().showMessage(t("status.rotate_failed"), 3000)
            return
        self.view.handle_page_rotated(page)
        if self._fit_mode:
            self._apply_zoom(self._fit_zoom())
        self._restart_search()
        self.view.pageNavigator().jump(page, QPointF(0.0, 0.0))
        self._update_zoom_label()
        self._refresh_thumbnail_page(page)
        self._schedule_session_save()
        if self.document.last_save_ok:
            self.statusBar().showMessage(t("status.rotate_saved"), 2500)
        else:
            self.statusBar().showMessage(
                t("status.rotate_readonly"), 4000
            )

    def _set_tool(self, tool: EditTool) -> None:
        if not isinstance(tool, EditTool):
            tool = EditTool.Select
        if self.document.status() != PdfDocument.Status.Ready:
            tool = EditTool.Select
        action = self.tool_actions.get(tool)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self.view.setTool(tool)
        self._update_edit_properties(tool)
        if tool != EditTool.Select and action is not None:
            self.statusBar().showMessage(action.toolTip(), 4000)

    def _edit_color(self) -> tuple[float, float, float]:
        color = self.edit_color_combo.currentData()
        if isinstance(color, (tuple, list)) and len(color) == 3:
            return (float(color[0]), float(color[1]), float(color[2]))
        return (0.86, 0.15, 0.15)

    def _after_content_edit(
        self, page: int, action_key: str, reset_tool: bool = True
    ) -> None:
        if reset_tool:
            self._set_tool(EditTool.Select)
        self.view.handle_page_edited(page)
        self._refresh_thumbnail_page(page)
        self._restart_search()
        self._schedule_session_save()
        action = t(action_key)
        if self.document.last_save_ok:
            self.statusBar().showMessage(
                t("status.edit_saved", action=action), 2500
            )
        else:
            self.statusBar().showMessage(
                t("status.edit_readonly", action=action), 4000
            )

    def _on_add_text_requested(self, page: int, point: QPointF) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        dialog = TextEditDialog(
            self,
            title=t("text_dialog.add_title"),
            text="",
            fontsize=14.0,
            color=self._edit_color(),
            editing=False,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        text, size, color = dialog.result_values()
        self._apply_add_text(page, point, text, size, color)

    def _apply_add_text(
        self,
        page: int,
        point: QPointF,
        text: str,
        fontsize: float,
        color: tuple[float, float, float],
    ) -> bool:
        if not text.strip():
            self.statusBar().showMessage(t("status.no_text"), 2500)
            return False
        if not self.document.add_text(page, point, text, fontsize, color):
            self.statusBar().showMessage(t("status.add_text_failed"), 3000)
            self._set_tool(EditTool.Select)
            return False
        self._after_content_edit(page, "edit_action.add_text")
        return True

    def _on_edit_text_requested(self, page: int, line) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or not isinstance(line, dict)
        ):
            return
        original = str(line.get("text", ""))
        original_size = float(line.get("size", 14.0) or 14.0)
        dialog = TextEditDialog(
            self,
            title=t("text_dialog.edit_title"),
            text=original,
            fontsize=original_size,
            color=line.get("color", (0.0, 0.0, 0.0)),
            editing=True,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        text, size, color = dialog.result_values()
        if text == original and abs(size - original_size) < 0.01:
            self._set_tool(EditTool.Select)
            return
        self._apply_edit_text(page, line, text, size, color)

    def _apply_edit_text(
        self,
        page: int,
        line: dict,
        text: str,
        fontsize: float,
        color: tuple[float, float, float],
    ) -> bool:
        if not isinstance(line, dict):
            return False
        if not self.document.replace_text_line(
            page, line, text, fontsize, color
        ):
            self.statusBar().showMessage(t("status.edit_text_failed"), 3000)
            self._set_tool(EditTool.Select)
            return False
        self._after_content_edit(
            page,
            "edit_action.edit_text"
            if text.strip()
            else "edit_action.delete_text",
        )
        return True

    def _on_insert_image_requested(self, page: int, point: QPointF) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        if self._current_path:
            start_dir = str(Path(self._current_path).parent)
        else:
            start_dir = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.PicturesLocation
            )
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("file.choose_image"),
            start_dir,
            t("file.image_filter"),
        )
        if not path:
            self._set_tool(EditTool.Select)
            return
        self._apply_insert_image(page, point, path)

    def _apply_insert_image(self, page: int, point: QPointF, path: str) -> bool:
        if not self.document.add_image(page, point, image_path=path):
            self.statusBar().showMessage(t("status.insert_image_failed"), 3000)
            self._set_tool(EditTool.Select)
            return False
        self._after_content_edit(page, "edit_action.insert_image")
        return True

    def _on_insert_signature_requested(
        self, page: int, point: QPointF
    ) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        dialog = SignatureDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self._set_tool(EditTool.Select)
            return
        data = dialog.png_bytes()
        if not data:
            self._set_tool(EditTool.Select)
            return
        self._apply_insert_signature(page, point, data)

    def _apply_insert_signature(
        self, page: int, point: QPointF, image_bytes: bytes
    ) -> bool:
        if not self.document.add_image(
            page, point, image_bytes=image_bytes, max_width=160.0
        ):
            self.statusBar().showMessage(t("status.insert_signature_failed"), 3000)
            self._set_tool(EditTool.Select)
            return False
        self._after_content_edit(page, "edit_action.insert_signature")
        return True

    def _apply_delete_image(self, page: int, xref: int) -> bool:
        if not self.document.delete_image(page, xref):
            self.statusBar().showMessage(t("status.delete_image_failed"), 3000)
            return False
        self._after_content_edit(page, "edit_action.delete_image")
        return True

    def _apply_delete_shape(self, page: int, shape_id: str) -> bool:
        if not self.document.delete_shape(page, shape_id):
            self.statusBar().showMessage(t("status.delete_shape_failed"), 3000)
            return False
        self._after_content_edit(page, "edit_action.delete_shape")
        return True

    def _on_shape_requested(
        self, page: int, kind: str, p0: QPointF, p1: QPointF
    ) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        color = self._edit_color()
        width = float(self.edit_width_spin.value())
        if not self.document.draw_shape(page, kind, p0, p1, color, width):
            self.statusBar().showMessage(t("status.draw_failed"), 3000)
            self._set_tool(EditTool.Select)
            return
        labels = {
            "rect": "edit_action.draw_rect",
            "ellipse": "edit_action.draw_ellipse",
            "line": "edit_action.draw_line",
            "arrow": "edit_action.draw_arrow",
        }
        self._after_content_edit(
            page,
            labels.get(kind, "edit_action.draw_shape"),
            reset_tool=False,
        )

    def _on_redact_requested(self, page: int, rect_display) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        if not isinstance(rect_display, QRectF):
            rect_display = QRectF(rect_display)
        fill = self._ask_redact_fill(selection=False)
        if fill is None:
            self._set_tool(EditTool.Select)
            return
        rect = fitz.Rect(
            rect_display.x(),
            rect_display.y(),
            rect_display.x() + rect_display.width(),
            rect_display.y() + rect_display.height(),
        )
        self._apply_redaction(page, rect, fill)

    def _apply_redaction(
        self, page: int, rect: fitz.Rect, fill: tuple[float, float, float]
    ) -> bool:
        if not self.document.add_redaction(page, rect, fill):
            self.statusBar().showMessage(t("status.redact_region_failed"), 3000)
            self._set_tool(EditTool.Select)
            return False
        self._after_content_edit(page, "edit_action.redact")
        return True

    def _save_as(self) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or not self._current_path
        ):
            return
        base = Path(self._current_path)
        default = str(base.with_name(f"{base.stem}{t('file.copy_suffix')}.pdf"))
        path, _ = QFileDialog.getSaveFileName(
            self, t("file.save_as_title"), default, t("file.pdf_filter")
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        if not self.document.save_as(path):
            QMessageBox.warning(
                self,
                t("error.save_as_title"),
                t("error.save_as_message"),
            )
            return
        self._current_path = str(Path(path).resolve())
        self.setWindowTitle(f"{Path(self._current_path).name} - FarisPDF")
        self._remember_file(self._current_path)
        self._schedule_session_save()
        self.statusBar().showMessage(t("status.saved_as", name=Path(path).name), 3000)

    def _page_structure_changed(
        self, new_page: int, message_key: str
    ) -> None:
        pages = self.document.pageCount()
        new_page = min(max(new_page, 0), max(pages - 1, 0))
        self._set_tool(EditTool.Select)
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, max(pages, 1))
        self.page_spin.setValue(new_page + 1)
        self.page_spin.blockSignals(False)
        self.page_total_label.setText(t("page.total", pages=pages))
        self._load_thumbnails()
        self._populate_outline()
        self._update_outline_state()
        self._refresh_bookmarks()
        if self._fit_mode:
            target = min(max(self._fit_zoom(), ZOOM_MIN), ZOOM_MAX)
            self.view.setZoomFactor(target)
        self.view.reload_layout(new_page)
        self.view.pageNavigator().jump(new_page, QPointF(0.0, 0.0))
        self._sync_thumbnail_selection(new_page)
        self._update_zoom_label()
        self._restart_search()
        self._update_page_navigation()
        self._schedule_session_save()
        message = t(message_key)
        if self.document.last_save_ok:
            self.statusBar().showMessage(
                t("status.page_structure_saved", message=message), 2500
            )
        else:
            self.statusBar().showMessage(
                t("status.page_structure_readonly", message=message), 4000
            )

    def _insert_blank_page(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        new_page = self.document.insert_blank_page(page)
        if new_page < 0:
            self.statusBar().showMessage(t("status.insert_blank_failed"), 3000)
            return
        self._page_structure_changed(new_page, "page.inserted_message")

    def _duplicate_page(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        new_page = self.document.duplicate_page(page)
        if new_page < 0:
            self.statusBar().showMessage(t("status.duplicate_failed"), 3000)
            return
        self._page_structure_changed(new_page, "page.duplicated_message")

    def _delete_page(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        if self.document.pageCount() <= 1:
            self.statusBar().showMessage(t("status.delete_last"), 3000)
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        answer = QMessageBox.question(
            self,
            t("delete.title"),
            t("delete.message", page=page + 1),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not self.document.delete_page(page):
            self.statusBar().showMessage(t("status.delete_failed"), 3000)
            return
        new_page = min(page, self.document.pageCount() - 1)
        self._page_structure_changed(new_page, "page.deleted_message")

    def _move_page(self, step: int) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        target = page + step
        if target < 0 or target >= self.document.pageCount():
            return
        if not self.document.move_page(page, target):
            self.statusBar().showMessage(t("status.move_failed"), 3000)
            return
        self._page_structure_changed(target, "page.moved_message")

    def _on_pages_reordered(self, order) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        count = self.document.pageCount()
        try:
            order = [int(index) for index in order]
        except (TypeError, ValueError):
            return
        if len(order) != count or sorted(order) != list(range(count)):
            return
        current = max(self.view.pageNavigator().currentPage(), 0)
        new_page = order.index(current) if current in order else 0
        if not self.document.reorder_pages(order):
            self.statusBar().showMessage(t("status.reorder_failed"), 3000)
            return
        self._page_structure_changed(new_page, "page.reordered_message")

    def _extract_page(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        page_name = t("file.page_name", page=page + 1)
        if self._current_path:
            base = Path(self._current_path)
            default = str(base.with_name(f"{base.stem}_{page_name}.pdf"))
        else:
            default = f"{page_name}.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self,
            t("file.extract_title"),
            default,
            t("file.pdf_filter"),
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        if not self.document.extract_page(page, path):
            QMessageBox.warning(
                self,
                t("error.extract_title"),
                t("error.extract_message"),
            )
            return
        self.statusBar().showMessage(
            t(
                "status.extracted",
                page=page + 1,
                name=Path(path).name,
            ),
            3000,
        )

    def _set_page_mode(self, mode: PageMode) -> None:
        if self.view.pageMode() == mode:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        self._pinch_idle_timer.stop()
        self._overlay_hide_timer.stop()
        self._pinch_active = False
        self._zoom_overlay.hide()
        self._fit_session_active = False
        self.view.setPageMode(mode)
        if self._fit_mode:
            self._apply_zoom(self._fit_zoom())
        self.view.pageNavigator().jump(page, QPointF(0.0, 0.0))
        self._update_zoom_label()
        self._schedule_session_save()

    def _current_page_anchor(self) -> tuple[int, QPointF] | None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or self.document.pageCount() == 0
        ):
            return None
        page = max(self.view.pageNavigator().currentPage(), 0)
        zoom = self.view.zoomFactor()
        rects = self._page_rects(zoom)
        index = 0 if self.view.pageMode() == PageMode.SinglePage else page
        if index >= len(rects):
            return None
        rect = rects[index]
        scale = zoom * QGuiApplication.primaryScreen().logicalDotsPerInch() / 72.0
        if scale <= 0:
            return None
        x = (self.view.horizontalScrollBar().value() - rect.x()) / scale
        y = (self.view.verticalScrollBar().value() - rect.y()) / scale
        x = min(max(x, 0.0), rect.width() / scale)
        y = min(max(y, 0.0), rect.height() / scale)
        return page, QPointF(x, y)

    def _restore_page_anchor(self, anchor: tuple[int, QPointF] | None) -> None:
        if anchor is None or self.document.status() != PdfDocument.Status.Ready:
            return
        page, location = anchor
        if 0 <= page < self.document.pageCount():
            self.view.pageNavigator().jump(page, location)

    def _toggle_fullscreen(self, checked: bool) -> None:
        anchor = self._current_page_anchor()
        if checked:
            self.showFullScreen()
        else:
            self.showNormal()
        if anchor is not None:
            QTimer.singleShot(0, lambda a=anchor: self._restore_page_anchor(a))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.view.tool() != EditTool.Select:
                self._set_tool(EditTool.Select)
                event.accept()
                return
            if self.view.has_selection():
                self.view.clear_selection()
                event.accept()
                return
            if self.isFullScreen():
                self.fullscreen_action.setChecked(False)
                self._toggle_fullscreen(False)
                event.accept()
                return
        super().keyPressEvent(event)

    def _apply_layout_direction(self) -> None:
        direction = (
            Qt.LayoutDirection.RightToLeft
            if is_rtl()
            else Qt.LayoutDirection.LeftToRight
        )
        app = QApplication.instance()
        if app is not None:
            app.setLayoutDirection(direction)
        self.setLayoutDirection(direction)

    def _set_language(self, code: str) -> None:
        old_ready = t("status.ready")
        code = set_language(code)
        self.settings.setValue("language", code)
        self.settings.sync()
        self._apply_layout_direction()
        self._retranslate()
        bar = self.statusBar()
        if bar.currentMessage() == old_ready:
            bar.showMessage(t("status.ready"))

    def _retranslate(self) -> None:
        self.thumb_list.setToolTip(t("thumb_list.tooltip"))
        self.thumb_dock.setWindowTitle(t("dock.thumbnails"))
        self.bookmark_dock.setWindowTitle(t("dock.bookmarks"))
        self.outline_empty.setText(t("outline.empty"))
        self.add_bookmark_btn.setText(t("bookmark.add"))
        self.add_bookmark_btn.setToolTip(t("bookmark.add_tooltip"))
        self.rename_bookmark_btn.setText(t("bookmark.rename"))
        self.delete_bookmark_btn.setText(t("bookmark.delete"))
        self.bookmark_tabs.setTabText(0, t("bookmark.tab_outline"))
        self.bookmark_tabs.setTabText(1, t("bookmark.tab_mine"))

        action_texts = (
            (self.open_action, "action.open"),
            (self.print_action, "action.print"),
            (self.export_action, "action.export"),
            (self.find_action, "action.find"),
            (self.find_next_action, "action.find_next"),
            (self.find_prev_action, "action.find_prev"),
            (self.copy_text_action, "action.copy_page_text"),
            (self.copy_selection_action, "action.copy_selection"),
            (self.highlight_selection_action, "action.highlight_selection"),
            (self.redact_selection_action, "action.redact_selection"),
            (self.rotate_cw_action, "action.rotate_cw"),
            (self.rotate_ccw_action, "action.rotate_ccw"),
            (self.zoom_out_action, "action.zoom_out"),
            (self.zoom_in_action, "action.zoom_in"),
            (self.fit_width_action, "action.fit_width"),
            (self.single_page_action, "action.single_page"),
            (self.continuous_action, "action.continuous"),
            (self.fullscreen_action, "action.fullscreen"),
            (self.thumb_action, "action.thumbnails"),
            (self.bookmark_action, "action.bookmarks"),
            (self.add_bookmark_action, "action.add_bookmark"),
            (self.save_as_action, "action.save_as"),
            (self.insert_blank_action, "page.insert_blank"),
            (self.duplicate_page_action, "page.duplicate"),
            (self.delete_page_action, "page.delete"),
            (self.move_page_up_action, "page.move_up"),
            (self.move_page_down_action, "page.move_down"),
            (self.extract_page_action, "page.extract"),
        )
        for action, key in action_texts:
            action.setText(t(key))

        self.prev_page_action.setToolTip(t("action.prev_page_tip"))
        self.next_page_action.setToolTip(t("action.next_page_tip"))
        for key, label_key in (
            ("system", "theme.system"),
            ("light", "theme.light"),
            ("dark", "theme.dark"),
        ):
            self.theme_actions[key].setText(t(label_key))
        for tool, key in self._tool_specs:
            action = self.tool_actions[tool]
            action.setText(t(f"{key}.label"))
            action.setToolTip(t(f"{key}.tip"))
        self.edit_color_combo.setToolTip(t("edit.color_tip"))
        for index, (key, _rgb) in enumerate(EDIT_COLORS):
            self.edit_color_combo.setItemText(index, t(f"color.{key}"))
        self.edit_width_spin.setToolTip(t("edit.width_tip"))

        self.file_menu.setTitle(t("menu.file"))
        self.recent_menu.setTitle(t("menu.recent"))
        self.edit_menu.setTitle(t("menu.edit"))
        self.view_menu.setTitle(t("menu.view"))
        self.page_mode_menu.setTitle(t("menu.page_modes"))
        self.theme_menu.setTitle(t("menu.appearance"))
        self.language_menu.setTitle(t("menu.language"))
        self.page_menu.setTitle(t("menu.page"))
        for code, action in self.language_actions.items():
            action.setChecked(code == get_language())

        self.zoom_label.setToolTip(t("zoom.tip"))
        self.search_field.setPlaceholderText(t("search.placeholder"))
        self.search_prev_btn.setToolTip(t("search.prev_tip"))
        self.search_next_btn.setToolTip(t("search.next_tip"))
        self.main_toolbar.setWindowTitle(t("toolbar.main"))
        self.edit_toolbar.setWindowTitle(t("toolbar.edit"))
        self.edit_group_text_label.setText(t("group.text"))
        self.edit_group_insert_label.setText(t("group.insert"))
        self.edit_group_draw_label.setText(t("group.draw"))
        self.edit_color_label.setText(t("label.color"))
        self.edit_width_label.setText(t("label.width"))

        self.thumb_insert_btn.setToolTip(t("page.insert_blank"))
        self.thumb_duplicate_btn.setText(t("thumb.copy"))
        self.thumb_duplicate_btn.setToolTip(t("page.duplicate"))
        self.thumb_up_btn.setToolTip(t("page.move_up"))
        self.thumb_down_btn.setToolTip(t("page.move_down"))
        self.thumb_delete_btn.setText(t("thumb.delete"))
        self.thumb_delete_btn.setToolTip(t("page.delete"))
        self.thumb_more_btn.setToolTip(t("thumb.more_tip"))

        self.selection_copy_btn.setText(t("sel.copy"))
        self.selection_copy_btn.setToolTip(t("sel.copy_tip"))
        self.selection_highlight_btn.setText(t("sel.highlight"))
        self.selection_highlight_btn.setToolTip(t("sel.highlight_tip"))
        self.selection_redact_btn.setText(t("sel.redact"))
        self.selection_redact_btn.setToolTip(t("sel.redact_tip"))
        self._update_selection_bar()

        self._rebuild_recent_menu()
        if self.document.status() == PdfDocument.Status.Ready:
            self.page_total_label.setText(
                t("page.total", pages=self.document.pageCount())
            )
            self._populate_outline()
        self._update_outline_state()
        self._refresh_bookmarks()
        self._update_search_label()

    def _set_theme(self, theme: str) -> None:
        self._apply_theme(theme)
        self.settings.setValue("theme", theme)
        if theme in self.theme_actions:
            self.theme_actions[theme].setChecked(True)

    def _apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        hints = QGuiApplication.styleHints()
        if theme == "dark":
            hints.setColorScheme(Qt.ColorScheme.Dark)
            app.setStyle(QStyleFactory.create("Fusion"))
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, DARK_BG)
            palette.setColor(QPalette.ColorRole.WindowText, DARK_TEXT)
            palette.setColor(QPalette.ColorRole.Base, DARK_BASE)
            palette.setColor(
                QPalette.ColorRole.AlternateBase, QColor(40, 40, 44)
            )
            palette.setColor(QPalette.ColorRole.ToolTipBase, DARK_BG)
            palette.setColor(QPalette.ColorRole.ToolTipText, DARK_TEXT)
            palette.setColor(QPalette.ColorRole.Text, DARK_TEXT)
            palette.setColor(QPalette.ColorRole.Button, QColor(54, 54, 58))
            palette.setColor(QPalette.ColorRole.ButtonText, DARK_TEXT)
            palette.setColor(QPalette.ColorRole.BrightText, QColor(255, 90, 90))
            palette.setColor(QPalette.ColorRole.Link, QColor(110, 170, 255))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(64, 132, 255))
            palette.setColor(
                QPalette.ColorRole.HighlightedText, Qt.GlobalColor.white
            )
            palette.setColor(QPalette.ColorRole.PlaceholderText, DARK_MUTED)
            for role in (
                QPalette.ColorRole.Text,
                QPalette.ColorRole.ButtonText,
                QPalette.ColorRole.WindowText,
            ):
                palette.setColor(QPalette.ColorGroup.Disabled, role, DARK_MUTED)
            app.setPalette(palette)
        elif theme == "light":
            hints.setColorScheme(Qt.ColorScheme.Light)
            app.setStyle(QStyleFactory.create("Fusion"))
            app.setPalette(app.style().standardPalette())
        else:
            hints.setColorScheme(Qt.ColorScheme.Unknown)
            style_key = "Fusion"
            for key in QStyleFactory.keys():
                if key.lower() == self._default_style_name.lower():
                    style_key = key
                    break
            app.setStyle(QStyleFactory.create(style_key))
            app.setPalette(self._default_palette)

    def _print_document(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if self._current_path:
            printer.setDocName(Path(self._current_path).stem)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle(t("print.title"))
        if not dialog.exec():
            return
        try:
            self._print_to_printer(printer)
        except RuntimeError as exc:
            QMessageBox.warning(
                self,
                t("print.failed_title"),
                t("print.failed_message", error=exc),
            )
        else:
            self.statusBar().showMessage(t("status.print_sent"), 2500)

    def _print_to_printer(self, printer: QPrinter) -> None:
        painter = QPainter(printer)
        if not painter.isActive():
            raise RuntimeError(t("print.start_failed"))
        try:
            rect = printer.pageRect(QPrinter.Unit.DevicePixel)
            for page in range(self.document.pageCount()):
                if page > 0 and not printer.newPage():
                    break
                point = self.document.pagePointSize(page)
                if point.width() <= 0 or point.height() <= 0:
                    continue
                fit_scale = min(
                    rect.width() / point.width(), rect.height() / point.height()
                )
                target_w = point.width() * fit_scale
                target_h = point.height() * fit_scale
                render_scale = min(fit_scale, 150.0 / 72.0)
                width = max(1, round(point.width() * render_scale))
                height = max(1, round(point.height() * render_scale))
                image = self._render_page(page, QSize(width, height))
                if image.isNull():
                    continue
                x = rect.x() + (rect.width() - target_w) / 2
                y = rect.y() + (rect.height() - target_h) / 2
                painter.drawImage(QRectF(x, y, target_w, target_h), image)
        finally:
            painter.end()

    def _export_current_page(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        page = max(self.view.pageNavigator().currentPage(), 0)
        page_name = t("file.page_name", page=page + 1)
        if self._current_path:
            base = Path(self._current_path)
            default = str(base.with_name(f"{base.stem}_{page_name}.png"))
        else:
            default = f"{page_name}.png"
        path, selected = QFileDialog.getSaveFileName(
            self,
            t("file.export_title"),
            default,
            t("file.export_filter"),
        )
        if not path:
            return
        if "." not in Path(path).name:
            path += ".jpg" if "JPEG" in selected else ".png"
        if not self._export_page_to(path, page):
            QMessageBox.warning(
                self,
                t("error.export_title"),
                t("error.export_message"),
            )
            return
        self.statusBar().showMessage(t("status.exported", path=path), 3000)

    def _render_page(self, page: int, size: QSize) -> QImage:
        image = self.document.render(page, size)
        if image.isNull() or not image.hasAlphaChannel():
            return image
        canvas = QImage(image.size(), QImage.Format.Format_RGB32)
        canvas.fill(Qt.GlobalColor.white)
        painter = QPainter(canvas)
        painter.drawImage(0, 0, image)
        painter.end()
        return canvas

    def _export_page_to(self, path: str, page: int) -> bool:
        point = self.document.pagePointSize(page)
        scale = 150.0 / 72.0
        width = max(1, round(point.width() * scale))
        height = max(1, round(point.height() * scale))
        image = self._render_page(page, QSize(width, height))
        return not image.isNull() and image.save(path)

    def _load_thumbnails(self) -> None:
        self.thumb_list.blockSignals(True)
        self.thumb_list.clear()
        self.thumb_list.blockSignals(False)
        self._update_thumbnail_size()
        for page in range(self.document.pageCount()):
            item = QListWidgetItem(str(page + 1), self.thumb_list)
            item.setSizeHint(
                QSize(self._thumb_box.width(), self._thumb_box.height() + THUMB_LABEL_HEIGHT)
            )
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self._set_thumbnail_icon(page)

    def _set_thumbnail_icon(self, page: int) -> None:
        if page < 0 or page >= self.document.pageCount():
            return
        item = self.thumb_list.item(page)
        if item is None:
            return
        image = self.document.render(page, self._thumbnail_render_size(page))
        if image.isNull():
            return
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            return
        pixmap.setDevicePixelRatio(THUMB_SCALE)
        item.setIcon(QIcon(pixmap))

    def _refresh_thumbnail_page(self, page: int) -> None:
        if (
            self.document.status() != PdfDocument.Status.Ready
            or page < 0
            or page >= self.document.pageCount()
        ):
            return
        self._set_thumbnail_icon(page)

    def _thumbnail_render_size(self, page: int) -> QSize:
        point = self.document.pagePointSize(page)
        if point.width() <= 0 or point.height() <= 0:
            return QSize(1, 1)
        box_w = self._thumb_box.width() * THUMB_SCALE
        box_h = self._thumb_box.height() * THUMB_SCALE
        scale = min(box_w / point.width(), box_h / point.height())
        return QSize(
            max(1, round(point.width() * scale)),
            max(1, round(point.height() * scale)),
        )

    def _update_thumbnail_size(self) -> None:
        spacing = self.thumb_list.spacing()
        avail = self.thumb_list.viewport().width() - 2 * spacing - 4
        width = max(THUMB_MIN_WIDTH, min(THUMB_MAX_WIDTH, avail))
        width -= width % 2
        height = round(width * THUMB_ASPECT)
        height -= height % 2
        box = QSize(width, height)
        if box == self._thumb_box:
            return
        self._thumb_box = box
        self.thumb_list.setIconSize(box)
        for row in range(self.thumb_list.count()):
            item = self.thumb_list.item(row)
            item.setSizeHint(QSize(box.width(), box.height() + THUMB_LABEL_HEIGHT))
        if (
            self.document.status() == PdfDocument.Status.Ready
            and self.document.pageCount() > 0
        ):
            self._thumb_resize_timer.start()

    def _rerender_thumbnails(self) -> None:
        if self.document.status() != PdfDocument.Status.Ready:
            return
        for page in range(self.document.pageCount()):
            self._set_thumbnail_icon(page)

    def _on_thumbnail_row_changed(self, row: int) -> None:
        if row >= 0:
            self.view.pageNavigator().jump(row, QPointF(0.0, 0.0))

    def _sync_thumbnail_selection(self, page: int) -> None:
        if self.thumb_list.currentRow() == page:
            return
        self.thumb_list.blockSignals(True)
        self.thumb_list.setCurrentRow(page)
        self.thumb_list.blockSignals(False)
        item = self.thumb_list.item(page)
        if item is not None:
            self.thumb_list.scrollToItem(
                item, QAbstractItemView.ScrollHint.EnsureVisible
            )

    def _effective_zoom(self) -> float:
        return self.view.zoomFactor()

    def _fit_zoom(self) -> float:
        pages = self.document.pageCount()
        if pages == 0:
            return 1.0
        page_width = max(
            self.document.pagePointSize(i).width() for i in range(pages)
        )
        dpi_scale = QGuiApplication.primaryScreen().logicalDotsPerInch() / 72.0
        return self.view.viewport().width() / page_width / dpi_scale

    def _refit(self) -> None:
        if (
            not self._fit_mode
            or self.document.status() != PdfDocument.Status.Ready
        ):
            return
        target = min(max(self._fit_zoom(), ZOOM_MIN), ZOOM_MAX)
        if abs(target - self._effective_zoom()) >= 1e-4:
            self._apply_zoom(target, QPointF(0.0, 0.0))

    def _on_viewport_resized_fit(self) -> None:
        if not self._fit_session_active:
            if self._zoom_overlay.isVisible():
                self._zoom_overlay.hide()
            base = self._effective_zoom()
            snapshot = self.view.viewport().grab()
            self._fit_session_active = True
            self._fit_snapshot_base = base
            self._zoom_overlay.start(snapshot, 1.0)
        self._zoom_overlay.setGeometry(self.view.viewport().rect())
        target = min(max(self._fit_zoom(), ZOOM_MIN), ZOOM_MAX)
        self._zoom_overlay.set_transform(target / self._fit_snapshot_base)
        if not self._refit_timer.isActive():
            self._refit_timer.start()
        self._overlay_hide_timer.start(FIT_HOLD_MS)

    def _on_overlay_timer_done(self) -> None:
        self._fit_session_active = False
        self._zoom_overlay.hide()

    def _page_rects(self, zoom: float) -> list[QRectF]:
        return self.view.page_rects(zoom)

    def _page_index_at(self, rects: list[QRectF], anchor: QPointF) -> int:
        content_y = self.view.verticalScrollBar().value() + anchor.y()

        def vertical_gap(rect: QRectF) -> float:
            if content_y < rect.top():
                return rect.top() - content_y
            if content_y > rect.bottom():
                return content_y - rect.bottom()
            return 0.0

        return min(range(len(rects)), key=lambda i: vertical_gap(rects[i]))

    def _anchored_scroll(self, zoom: float, anchor: QPointF) -> tuple[int, int]:
        hbar = self.view.horizontalScrollBar()
        vbar = self.view.verticalScrollBar()
        old_zoom = self._effective_zoom()
        old_rects = self._page_rects(old_zoom)
        new_rects = self._page_rects(zoom)
        content_x = hbar.value() + anchor.x()
        content_y = vbar.value() + anchor.y()
        index = self._page_index_at(old_rects, anchor)
        ratio = zoom / old_zoom
        old_rect = old_rects[index]
        new_rect = new_rects[index]
        new_x = new_rect.x() + (content_x - old_rect.x()) * ratio
        new_y = new_rect.y() + (content_y - old_rect.y()) * ratio
        return round(new_x - anchor.x()), round(new_y - anchor.y())

    def _apply_zoom(self, factor: float, anchor: QPointF | None = None) -> None:
        factor = min(max(factor, ZOOM_MIN), ZOOM_MAX)
        hbar = self.view.horizontalScrollBar()
        vbar = self.view.verticalScrollBar()
        if anchor is None:
            anchor = QPointF(
                self.view.viewport().width() / 2,
                self.view.viewport().height() / 2,
            )
        old_zoom = self._effective_zoom()
        if self.document.pageCount() > 0 and old_zoom > 0:
            target_h, target_v = self._anchored_scroll(factor, anchor)
        else:
            h_extent = hbar.maximum() + hbar.pageStep()
            v_extent = vbar.maximum() + vbar.pageStep()
            rx = (hbar.value() + anchor.x()) / h_extent if h_extent else 0.0
            ry = (vbar.value() + anchor.y()) / v_extent if v_extent else 0.0
            target_h = round(
                rx * (hbar.maximum() + hbar.pageStep()) - anchor.x()
            )
            target_v = round(
                ry * (vbar.maximum() + vbar.pageStep()) - anchor.y()
            )

        self.view.setUpdatesEnabled(False)
        try:
            self.view.setZoomFactor(factor)
            hbar.setValue(target_h)
            vbar.setValue(target_v)
        finally:
            self.view.setUpdatesEnabled(True)
        self.view.viewport().update()
        self._update_zoom_label()

    def _smooth_zoom_to(self, factor: float, fit_mode: bool = False) -> None:
        if self.document.pageCount() == 0:
            return
        anchor = QPointF(
            self.view.viewport().width() / 2,
            self.view.viewport().height() / 2,
        )
        self._fit_session_active = False
        self._refit_timer.stop()
        self._overlay_hide_timer.stop()
        if self._zoom_overlay.isVisible():
            self._zoom_overlay.hide()
        base = self._effective_zoom()
        target = min(max(factor, ZOOM_MIN), ZOOM_MAX)
        base_rects = self._page_rects(base)
        page = self._page_index_at(base_rects, anchor)
        base_rect = base_rects[page]
        base_origin = QPointF(
            base_rect.x() - self.view.horizontalScrollBar().value(),
            base_rect.y() - self.view.verticalScrollBar().value(),
        )
        snapshot = self.view.viewport().grab()
        self._fit_mode = fit_mode
        self._apply_zoom(target, anchor)
        scale = target / base
        new_rect = self._page_rects(target)[page]
        new_origin = QPointF(
            new_rect.x() - self.view.horizontalScrollBar().value(),
            new_rect.y() - self.view.verticalScrollBar().value(),
        )
        self._zoom_overlay.start(
            snapshot, scale, new_origin - base_origin * scale
        )
        self._overlay_hide_timer.start(OVERLAY_HOLD_MS)
        self._schedule_session_save()

    def _zoom_in(self) -> None:
        self._smooth_zoom_to(self._effective_zoom() * ZOOM_STEP)

    def _zoom_out(self) -> None:
        self._smooth_zoom_to(self._effective_zoom() / ZOOM_STEP)

    def _fit_width(self) -> None:
        self._smooth_zoom_to(self._fit_zoom(), fit_mode=True)

    def _update_zoom_label(self) -> None:
        self.zoom_label.setText(f"{round(self._effective_zoom() * 100)}%")

    def _jump_to_page(self, page: int) -> None:
        self.view.pageNavigator().jump(page - 1, QPointF(0.0, 0.0))

    def _on_current_page_changed(self, page: int) -> None:
        if page + 1 != self.page_spin.value():
            self.page_spin.blockSignals(True)
            self.page_spin.setValue(page + 1)
            self.page_spin.blockSignals(False)
        self._sync_thumbnail_selection(page)
        self._update_page_navigation()
        self._schedule_session_save()

    def _handle_pinch(self, anchor: QPointF, value: float) -> None:
        if self.document.pageCount() == 0:
            return
        if not self._pinch_active:
            self._pinch_active = True
            self._overlay_hide_timer.stop()
            self._refit_timer.stop()
            self._fit_mode = False
            self._fit_session_active = False
            if self._zoom_overlay.isVisible():
                self._zoom_overlay.hide()
            self._pinch_anchor = anchor
            self._pinch_base_zoom = self._effective_zoom()
            self._pinch_target_zoom = self._pinch_base_zoom
            base_rects = self._page_rects(self._pinch_base_zoom)
            self._pinch_page = self._page_index_at(base_rects, anchor)
            base_rect = base_rects[self._pinch_page]
            self._pinch_origin = QPointF(
                base_rect.x() - self.view.horizontalScrollBar().value(),
                base_rect.y() - self.view.verticalScrollBar().value(),
            )
            self._zoom_overlay.start(self.view.viewport().grab())
        self._pinch_anchor = anchor
        self._pinch_target_zoom = min(
            max(self._pinch_target_zoom * (1.0 + value), ZOOM_MIN), ZOOM_MAX
        )
        self._apply_zoom(self._pinch_target_zoom, anchor)
        self._update_pinch_overlay()
        self._pinch_idle_timer.start()

    def _update_pinch_overlay(self) -> None:
        zoom = self._effective_zoom()
        rect = self._page_rects(zoom)[self._pinch_page]
        origin = QPointF(
            rect.x() - self.view.horizontalScrollBar().value(),
            rect.y() - self.view.verticalScrollBar().value(),
        )
        scale = zoom / self._pinch_base_zoom
        self._zoom_overlay.set_transform(
            scale, origin - self._pinch_origin * scale
        )

    def _finish_pinch(self) -> None:
        if not self._pinch_active:
            return
        self._pinch_active = False
        self._pinch_idle_timer.stop()
        self._fit_mode = False
        self._apply_zoom(self._pinch_target_zoom, self._pinch_anchor)
        self._update_pinch_overlay()
        self._overlay_hide_timer.start(OVERLAY_HOLD_MS)
        self._schedule_session_save()

    def eventFilter(self, watched, event) -> bool:
        if watched in (self.view.viewport(), self._zoom_overlay):
            if (
                event.type() == QEvent.Type.NativeGesture
                and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
            ):
                event.accept()
                self._handle_pinch(event.position(), event.value())
                return True
            if (
                event.type() == QEvent.Type.NativeGesture
                and event.gestureType() == Qt.NativeGestureType.EndNativeGesture
                and self._pinch_active
            ):
                event.accept()
                self._finish_pinch()
                return True
            if (
                watched is self.view.viewport()
                and event.type() == QEvent.Type.Resize
                and self._fit_mode
                and self.document.status() == PdfDocument.Status.Ready
            ):
                self._on_viewport_resized_fit()
            if (
                watched is self.view.viewport()
                and event.type() == QEvent.Type.Resize
            ):
                self._update_selection_bar()
        thumb_viewport = getattr(self, "thumb_list", None)
        if (
            thumb_viewport is not None
            and watched is thumb_viewport.viewport()
            and event.type() == QEvent.Type.Resize
        ):
            self._update_thumbnail_size()
        if (
            watched is getattr(self, "search_field", None)
            and event.type() == QEvent.Type.KeyPress
        ):
            if event.key() == Qt.Key.Key_Escape:
                self.search_field.clear()
                self.view.setFocus()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    self._search_previous()
                else:
                    self._search_next()
                return True
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._dragged_pdf(event) is not None:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        path = self._dragged_pdf(event)
        if path is not None:
            self.open_pdf(path)

    @staticmethod
    def _dragged_pdf(event: QDragEnterEvent | QDropEvent) -> str | None:
        mime = event.mimeData()
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            path = url.toLocalFile()
            if path.lower().endswith(".pdf"):
                return path
        return None


def main() -> None:
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "icon.png")))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
