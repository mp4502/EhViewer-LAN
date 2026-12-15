"""Keyboard, swipe and continuous reading of a paired phone's gallery."""

from functools import partial

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QKeySequence, QPainter
from PyQt5.QtWidgets import (
    QComboBox, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QPushButton,
    QShortcut, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from lan import parse_pages, parse_reader
from pages import PageBuffer
from strip import StripView


class PageView(QGraphicsView):
    turned = pyqtSignal(int)
    swiped = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.zoom = 1.0
        self.pressed = None
        self.wheel_distance = 0

    def display(self, pixmap):
        self.pressed = None
        self.scene().clear()
        self.scene().addPixmap(pixmap)
        self.setSceneRect(0, 0, pixmap.width(), pixmap.height())
        self.fit()

    def fit(self):
        self.zoom = 1.0
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def magnify(self, factor):
        if self.sceneRect().isEmpty():
            return
        target = min(8, max(1, self.zoom * factor))
        self.scale(target / self.zoom, target / self.zoom)
        self.zoom = target

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.sceneRect().isEmpty():
            self.fit()

    def wheelEvent(self, event):
        motion = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta()
        horizontal = abs(motion.x()) > abs(motion.y())
        delta = motion.x() if horizontal else motion.y()
        if not delta:
            return
        if event.modifiers() & Qt.ControlModifier:
            self.magnify(1.25 if delta > 0 else 0.8)
        elif self.zoom > 1:
            super().wheelEvent(event)
        else:
            if delta * self.wheel_distance < 0 or event.phase() == Qt.ScrollBegin:
                self.wheel_distance = 0
            self.wheel_distance += delta
            if abs(self.wheel_distance) >= 100:
                self.wheel_distance = 0
                (self.swiped if horizontal else self.turned).emit(-1 if delta > 0 else 1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.zoom == 1:
            self.pressed = event.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        start, self.pressed = self.pressed, None
        super().mouseReleaseEvent(event)
        if start is not None and self.zoom == 1:
            delta = event.pos() - start
            if abs(delta.x()) > max(48, abs(delta.y())):
                self.swiped.emit(-1 if delta.x() > 0 else 1)


class Reader(QWidget):
    closed = pyqtSignal()

    def __init__(self, client):
        super().__init__(objectName="reader")
        self.setAttribute(Qt.WA_StyledBackground)
        self.client = client
        self.gallery = None
        self.pages = []
        self.index = 0
        self.direction = 1
        self.buffer = PageBuffer(client, self.refresh)
        self.cache = self.buffer.cache
        self.leaving = False
        self.busy = False
        self.sending_progress = False
        self.latest_page = None
        self.client.writes_finished.connect(self.writes_finished)

        back = QPushButton("‹  画册")
        back.clicked.connect(self.leave)
        self.title = QLabel(textFormat=Qt.PlainText)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.mode = QComboBox()
        self.mode.addItems(["单页正向", "单页反向", "连续滚动"])
        self.mode.setToolTip("正向按 → 翻到下一页，反向按 ← 翻到下一页。连续模式支持纵向滑动和空格滚动。")
        self.mode.currentIndexChanged.connect(self.switch_mode)
        self.fit = QPushButton("适应窗口")
        smaller = QPushButton("−")
        larger = QPushButton("+")
        fullscreen = QPushButton("全屏")
        fullscreen.setToolTip("切换全屏 (F11)")
        fullscreen.clicked.connect(self.toggle_fullscreen)
        header = QHBoxLayout()
        header.addWidget(back)
        header.addSpacing(8)
        header.addWidget(self.title, 1)
        for button in (self.mode, smaller, self.fit, larger, fullscreen):
            header.addWidget(button)

        self.actions = QWidget()
        actions = QHBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.download = QPushButton()
        self.favorite = QPushButton()
        self.save = QPushButton("保存此页到手机")
        self.download.clicked.connect(lambda: self.submit("download", {}))
        self.favorite.clicked.connect(lambda: self.submit("favorite", {"favorite": not self.gallery.favorite}))
        self.save.clicked.connect(lambda: self.submit("save", {"page": self.index}))
        self.feedback = QLabel(textFormat=Qt.PlainText, objectName="feedback", wordWrap=True)
        self.progress_retry = QPushButton("重试同步进度")
        self.progress_retry.clicked.connect(self.sync_progress)
        for control in (self.download, self.favorite, self.save):
            actions.addWidget(control)
        actions.addWidget(self.feedback, 1)

        self.view = PageView()
        self.view.turned.connect(self.turn)
        self.view.swiped.connect(self.horizontal_turn)
        self.strip = StripView(self.buffer)
        self.strip.changed.connect(self.refresh)
        self.fit.clicked.connect(lambda: self.canvas.fit())
        smaller.clicked.connect(lambda: self.canvas.magnify(0.8))
        larger.clicked.connect(lambda: self.canvas.magnify(1.25))
        self.message = QLabel(alignment=Qt.AlignCenter, wordWrap=True, textFormat=Qt.PlainText)
        self.retry = QPushButton("重试")
        self.retry.clicked.connect(self.retry_page)
        info = QWidget()
        center = QVBoxLayout(info)
        center.addStretch()
        center.addWidget(self.message)
        center.addSpacing(12)
        center.addWidget(self.retry, 0, Qt.AlignCenter)
        center.addStretch()
        self.content = QStackedWidget()
        self.content.addWidget(info)
        self.content.addWidget(self.view)
        self.content.addWidget(self.strip)

        self.previous = QPushButton("上一页")
        self.previous.clicked.connect(lambda: self.turn(-1))
        self.next = QPushButton("下一页")
        self.next.clicked.connect(lambda: self.turn(1))
        self.number = QSpinBox(keyboardTracking=False)
        self.number.setButtonSymbols(QSpinBox.NoButtons)
        self.number.setAlignment(Qt.AlignCenter)
        self.number.setFixedWidth(68)
        self.number.valueChanged.connect(lambda value: self.show_page(value - 1))
        self.total = QLabel()
        self.preload = QComboBox()
        for count in (0, 1, 3, 5):
            self.preload.addItem(f"预载 {count} 页" if count else "关闭预载", count)
        self.preload.setCurrentIndex(2)
        self.preload.setToolTip("沿阅读方向提前载入，图片只缓存在内存中。")
        self.preload.currentIndexChanged.connect(self.refresh)
        self.retry_inline = QPushButton("重试此页")
        self.retry_inline.clicked.connect(self.retry_page)
        self.retry_inline.hide()
        footer = QHBoxLayout()
        footer.addWidget(self.preload)
        footer.addStretch()
        for control in (self.previous, self.number, self.total, self.next):
            footer.addWidget(control)
        footer.addStretch()
        footer.addWidget(self.retry_inline)
        footer.addWidget(self.progress_retry)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.addLayout(header)
        layout.addWidget(self.actions)
        layout.addWidget(self.content, 1)
        layout.addLayout(footer)
        for key, action in (
            ("Left", lambda: self.horizontal_turn(-1)), ("Right", lambda: self.horizontal_turn(1)),
            ("Up", lambda: self.advance(-1, True)), ("Down", lambda: self.advance(1, True)),
            ("PgUp", lambda: self.advance(-1)), ("PgDown", lambda: self.advance(1)),
            ("Shift+Space", lambda: self.advance(-1)), ("Space", lambda: self.advance(1)),
            ("Home", lambda: self.show_page(0)), ("End", lambda: self.show_page(len(self.pages) - 1)),
            ("R", self.retry_page),
            ("F11", self.toggle_fullscreen), ("Escape", self.escape),
        ):
            shortcut = QShortcut(QKeySequence(key), self, activated=action)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)

    @property
    def canvas(self):
        return self.strip if self.mode.currentIndex() == 2 else self.view

    def horizontal_turn(self, delta):
        self.turn(-delta if self.mode.currentIndex() == 1 else delta)

    def advance(self, delta, small=False):
        if self.canvas is self.strip:
            step = 80 if small else round(self.strip.viewport().height() * 0.9)
            self.strip.move_by(delta * step)
        else:
            self.turn(delta)

    def switch_mode(self):
        self.fit.setText("适应宽度" if self.canvas is self.strip else "适应窗口")
        if self.pages:
            self.show_page(self.index)

    def toggle_fullscreen(self):
        window = self.window()
        if window.isFullScreen():
            window.showNormal()
        else:
            window.showFullScreen()

    def escape(self):
        if self.window().isFullScreen():
            self.toggle_fullscreen()
        else:
            self.leave()

    def leave(self):
        self.leaving = True
        self.client.cancel_all()
        if self.client.writes:
            self.feedback.setText("正在等待手机确认…")
        self.setEnabled(False)
        self.writes_finished()

    def writes_finished(self):
        if self.leaving and not self.client.writes:
            self.closed.emit()

    def reset(self):
        self.client.cancel_all()
        self.strip.clear()
        self.buffer.reset()
        self.gallery = None
        self.leaving = False
        self.busy = False
        self.sending_progress = False
        self.latest_page = None
        self.setEnabled(True)
        self.progress_retry.hide()
        self.retry_inline.hide()
        self.feedback.clear()
        self.pages = []
        self.index = 0
        self.direction = 1
        self.view.scene().clear()
        self.view.wheel_distance = 0
        self.title.clear()

    def open_gallery(self, gallery):
        self.reset()
        self.gallery = gallery
        self.actions.setVisible(self.client.phone_library)
        self.title.setText(gallery.title)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.number.setEnabled(False)
        self.number.setRange(0, 0)
        self.total.setText("/ —")
        self.notice("正在读取页面清单…")
        self.request_manifest()

    def request_manifest(self):
        if self.client.phone_library:
            self.client.get(f"phone/reader/{self.gallery.gid}", self.manifest_ready, parse_reader)
        else:
            self.client.get(f"gallery/{self.gallery.gid}/pages", self.manifest_ready, parse_pages)

    def notice(self, text, failed=False):
        self.message.setText(text)
        self.retry.setVisible(failed)
        self.content.setCurrentIndex(0)
        self.update_actions()

    def manifest_ready(self, result, error):
        if error:
            self.notice(error, True)
            return
        pages, start = result
        self.pages = pages
        self.buffer.open(self.gallery.gid, pages)
        self.total.setText(f"/ {len(pages)}")
        self.number.setEnabled(True)
        self.number.blockSignals(True)
        self.number.setRange(1, len(pages))
        self.number.blockSignals(False)
        self.show_page(start)

    def update_actions(self):
        gallery = self.gallery
        states = {1: "手机已排队", 2: "手机下载中", 3: "手机已下载"}
        self.download.setText(states.get(gallery.state, "下载到手机"))
        self.favorite.setText("取消手机收藏" if gallery.favorite else "收藏到手机")
        self.download.setEnabled(not self.busy and gallery.state not in states)
        self.favorite.setEnabled(not self.busy)
        self.save.setEnabled(not self.busy and self.index in self.cache)

    def submit(self, action, payload):
        if self.busy or self.leaving:
            return
        self.busy = True
        self.update_actions()
        self.feedback.setText("正在等待手机确认…")
        self.client.post(self.gallery.gid, action, payload, partial(self.submitted, action, payload))

    def submitted(self, action, payload, _, error):
        self.busy = False
        if error:
            message = error
        elif action == "favorite":
            self.gallery.favorite = payload["favorite"]
            message = "已加入手机本地收藏" if self.gallery.favorite else "已取消手机本地收藏"
        elif action == "download":
            self.gallery.state = 1
            message = "手机已接收下载任务"
        else:
            message = f"第 {payload['page'] + 1} 页已保存到手机相册"
        self.feedback.setStyleSheet("color: #ffb9a4" if error else "")
        self.feedback.setText(message)
        self.update_actions()

    def sync_progress(self):
        if self.sending_progress or self.latest_page is None:
            return
        self.sending_progress = True
        self.progress_retry.hide()
        page = self.latest_page
        self.client.post(self.gallery.gid, "progress", {"page": page}, partial(self.progress_done, page))

    def progress_done(self, page, _, error):
        self.sending_progress = False
        # Serialize writes and coalesce fast turns, including a jump back to an earlier page.
        if self.latest_page != page:
            self.sync_progress()
        elif error:
            self.progress_retry.setToolTip(error)
            self.progress_retry.show()

    def turn(self, delta):
        self.show_page(self.index + delta)

    def show_page(self, index):
        if self.leaving or not 0 <= index < len(self.pages):
            return
        if self.canvas is self.strip:
            if self.content.currentWidget() is not self.strip:
                self.view.scene().clear()
                self.content.setCurrentWidget(self.strip)
                self.strip.start(index)
            else:
                self.strip.jump(index)
        else:
            self.strip.clear()
            self.set_index(index)
        self.refresh()
        if self.content.currentWidget() is self.canvas:
            self.canvas.setFocus()

    def set_index(self, index):
        if index != self.index:
            self.direction = 1 if index > self.index else -1
        self.index = index
        self.number.blockSignals(True)
        self.number.setValue(index + 1)
        self.number.blockSignals(False)
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index + 1 < len(self.pages))

    def refresh(self, _=None):
        if self.leaving or not self.pages:
            return
        continuous = self.canvas is self.strip
        if continuous:
            self.strip.refresh()
            current, visible = self.strip.page_window()
            if self.buffer.current is None or current != self.index or self.number.value() != current + 1:
                self.set_index(current)
        else:
            visible = (self.index,)
        previous = self.buffer.current
        self.buffer.focus(self.index, visible, self.direction, self.preload.currentData())
        error = self.buffer.errors.get(self.index)
        self.retry_inline.setVisible(continuous and bool(error))
        if not continuous:
            if self.index not in self.cache:
                self.view.scene().clear()
                self.notice(error or "正在载入图片…", bool(error))
                return
            if previous != self.index or self.content.currentWidget() is not self.view:
                self.content.setCurrentWidget(self.view)
                self.view.display(self.cache[self.index])
                self.view.setFocus()
        self.update_actions()
        if self.client.phone_library and self.index in self.cache and self.latest_page != self.index:
            self.latest_page = self.index
            self.sync_progress()

    def retry_page(self):
        if self.leaving:
            return
        if not self.pages and self.retry.isVisible():
            self.notice("正在读取页面清单…")
            self.request_manifest()
        elif self.index in self.buffer.errors:
            self.buffer.retry(self.index)
            self.refresh()
