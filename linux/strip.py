"""A virtual vertical strip. Only pages intersecting the viewport are painted."""

from bisect import bisect_right
from itertools import accumulate

from PyQt5.QtCore import QRect, QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QAbstractScrollArea, QScroller


class StripView(QAbstractScrollArea):
    changed = pyqtSignal()
    GAP = 8

    def __init__(self, buffer):
        super().__init__(objectName="strip")
        self.buffer = buffer
        self.ratios = {}
        self.tops = []
        self.zoom = 1.0
        self.drag = None
        self.setFrameShape(self.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.setFocusPolicy(Qt.StrongFocus)
        self.verticalScrollBar().valueChanged.connect(self.scrolled)
        QScroller.grabGesture(self.viewport(), QScroller.TouchGesture)

    def clear(self):
        self.tops = []
        QScroller.scroller(self.viewport()).stop()
        self.drag = None
        self.viewport().unsetCursor()
        self.ratios.clear()
        self.zoom = 1.0
        self.verticalScrollBar().setRange(0, 0)
        self.horizontalScrollBar().setRange(0, 0)
        self.viewport().update()

    def start(self, index):
        self.pinned = True
        self.layout_pages(index, 0.5)

    def index_at(self, y):
        return max(0, min(len(self.tops) - 2, bisect_right(self.tops, y) - 1))

    def page_window(self):
        # Scroll value is the document coordinate at the viewport's centre.
        centre = self.verticalScrollBar().value()
        top = centre - self.viewport().height() // 2
        first = self.index_at(top)
        last = self.index_at(top + self.viewport().height() - 1)
        if first < last and top >= self.tops[first + 1] - self.GAP:
            first += 1
        return self.index_at(centre), tuple(range(first, last + 1))

    def extent(self, i):
        return self.tops[i + 1] - self.tops[i] - self.GAP

    def align(self, index):
        return self.tops[index] + min(self.extent(index), self.viewport().height()) // 2

    def jump(self, index):
        QScroller.scroller(self.viewport()).stop()
        self.pinned = True
        with QSignalBlocker(self):
            self.verticalScrollBar().setValue(self.align(index))
        self.viewport().update()

    def scrolled(self):
        if self.tops and not self.signalsBlocked():
            self.pinned = False
            if self.page_window() != (self.buffer.current, self.buffer.visible):
                self.changed.emit()

    def scrollContentsBy(self, dx, dy):
        # Reuse the pixels already painted on a slow device. Loading/error
        # captions follow the viewport and need repainting instead of shifting.
        if self.signalsBlocked():
            return
        if self.tops and all(i in self.buffer.cache for i in self.page_window()[1]):
            self.viewport().scroll(dx, dy)
        else:
            self.viewport().update()

    def refresh(self):
        # A preloaded page may have become visible without a new network reply.
        if any(i not in self.ratios for i in self.buffer.cache):
            self.reflow()
        self.viewport().update()

    def reflow(self):
        if not self.tops:
            return
        centre = self.verticalScrollBar().value()
        index = self.index_at(centre)
        fraction = (centre - self.tops[index]) / self.extent(index)
        self.layout_pages(index, min(1.0, fraction))

    def layout_pages(self, index, fraction):
        width, height = self.viewport().width(), self.viewport().height()
        self.column = max(1, round(width * self.zoom))
        count = len(self.buffer.pages)
        # Reserve space before decoding. Keep only aspect ratios after eviction.
        # Limit very wide panoramas to a handful of visible slots, and ensure
        # even long galleries fit in a Qt scrollbar's signed integer range.
        minimum = max(128, (height + 3) // 4)
        maximum = (2**31 - 1) // count - self.GAP

        def slot(ratio):
            return min(maximum, max(minimum, round(self.column * ratio))) + self.GAP

        for i, image in self.buffer.cache.items():
            self.ratios[i] = image.height() / image.width()
        heights = [slot(1.4)] * count
        for i, ratio in self.ratios.items():
            heights[i] = slot(ratio)
        self.tops = list(accumulate(heights, initial=0))
        bar = self.verticalScrollBar()
        last = self.tops[-1] - self.GAP - min(self.extent(count - 1), height) // 2
        # Suppress our navigation signals, not the scrollbars' signals. Qt
        # needs the latter to calculate the next incremental pixel movement.
        with QSignalBlocker(self):
            bar.setPageStep(height)
            bar.setSingleStep(48)
            bar.setRange(self.align(0), last)
            bar.setValue(self.align(index) if self.pinned else
                         self.tops[index] + round(self.extent(index) * fraction))
            horizontal = self.horizontalScrollBar()
            position = horizontal.value() / horizontal.maximum() if horizontal.maximum() else 0.5
            horizontal.setRange(0, max(0, self.column - width))
            horizontal.setPageStep(width)
            horizontal.setValue(round(position * horizontal.maximum()))
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.tops:
            self.reflow()
            self.changed.emit()

    def move_by(self, pixels):
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + pixels)

    def fit(self):
        self.magnify(1 / self.zoom)

    def magnify(self, factor):
        if self.tops:
            self.zoom = min(4.0, max(0.4, self.zoom * factor))
            self.reflow()
            self.changed.emit()

    def wheelEvent(self, event):
        pixels = event.pixelDelta().y()
        delta = pixels or event.angleDelta().y()
        if event.modifiers() & Qt.ControlModifier and delta:
            self.magnify(1.25 if delta > 0 else 0.8)
        elif pixels:
            self.move_by(-pixels)
        else:
            super().wheelEvent(event)
            return
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag = event.pos()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag is not None and event.buttons() & Qt.LeftButton:
            delta = self.drag - event.pos()
            self.drag = event.pos()
            self.move_by(delta.y())
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() + delta.x())
            event.accept()

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.viewport().unsetCursor()
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.fillRect(event.rect(), QColor("#141817"))
        if not self.tops:
            return
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        width, height = self.viewport().width(), self.viewport().height()
        top = self.verticalScrollBar().value() - height // 2
        left = max(0, (width - self.column) // 2) - self.horizontalScrollBar().value()
        _, visible = self.page_window()
        for i in visible:
            rect = QRect(left, self.tops[i] - top, self.column, self.extent(i))
            image = self.buffer.cache.get(i)
            if image is not None:
                target = image.rect()
                target.setSize(image.size().scaled(rect.size(), Qt.KeepAspectRatio))
                target.moveCenter(rect.center())
                painter.drawPixmap(target, image)
            else:
                error = self.buffer.errors.get(i)
                painter.fillRect(rect, QColor("#202725"))
                painter.setPen(QColor("#ffb9a4" if error else "#b0c6bf"))
                box = rect.intersected(self.viewport().rect()).adjusted(12, 0, -12, 0)
                painter.drawText(box, Qt.AlignCenter | Qt.TextWordWrap,
                                 f"第 {i + 1} 页   {error or '正在载入…'}")
