"""Searchable cover grid, with demand-driven thumbnail loading."""

from collections import OrderedDict
from functools import partial
from urllib.parse import urlencode

from PyQt5.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListView, QPushButton,
    QStyle, QStyledItemDelegate, QTabBar, QVBoxLayout, QWidget,
)

from lan import parse_library, parse_list


class Galleries(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.entries = []
        self.visible = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        entry = self.visible[index.row()]
        if role == Qt.DisplayRole:
            return entry.title
        if role == Qt.UserRole:
            return entry
        return None

    def filter(self, text):
        query = text.strip().casefold()
        self.beginResetModel()
        self.visible = [
            item for item in self.entries
            if query in item.title.casefold() or query in item.alternate.casefold()
            or query in str(item.gid)
        ]
        self.endResetModel()


class CoverDelegate(QStyledItemDelegate):
    def __init__(self, library):
        super().__init__(library)
        self.library = library

    def sizeHint(self, option, index):
        return self.library.tile_size()

    def paint(self, painter, option, index):
        item = index.data(Qt.UserRole)
        rect = option.rect.adjusted(10, 8, -10, -86)
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if option.state & (QStyle.State_MouseOver | QStyle.State_Selected):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#dceee9"))
            painter.drawRoundedRect(option.rect.adjusted(2, 0, -2, -1), 12, 12)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(rect), 9, 9)
        painter.setClipPath(clip)
        cover = self.library.cover(item.gid)
        if cover:
            size = rect.size().scaled(cover.size(), Qt.KeepAspectRatio)
            source = QRect(0, 0, size.width(), size.height())
            source.moveCenter(cover.rect().center())
            painter.drawPixmap(rect, cover, source)
        else:
            painter.fillRect(rect, QColor("#e4eae8"))
            painter.setPen(QColor("#778580"))
            painter.drawText(rect, Qt.AlignCenter, str(item.gid))
        painter.setClipping(False)
        painter.setPen(QColor("#1c2c29"))
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        title = " ".join(item.title.split())
        for line in range(2):
            part = metrics.elidedText(title, Qt.ElideRight, rect.width())
            if not line and part != title:
                part = part.rstrip("…")
            painter.drawText(QRect(rect.x(), rect.bottom() + 8 + line * 21, rect.width(), 22),
                             Qt.AlignVCenter, part)
            title = title[len(part):]
            if not title:
                break
        font.setBold(False)
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor("#60736e"))
        painter.drawText(QRect(rect.x(), rect.bottom() + 53, rect.width(), 22),
                         Qt.AlignVCenter, item.description)
        painter.restore()


class Library(QWidget):
    opened = pyqtSignal(object)
    disconnected = pyqtSignal()
    sources = ("downloads", "online", "favorites")

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.covers = OrderedDict()
        self.loading = set()
        self.wanted = set()
        self.load_timer = QTimer(self, singleShot=True, interval=15)
        self.load_timer.timeout.connect(self.load_covers)
        self.model = Galleries(self)

        self.tabs = QTabBar()
        for label in ("手机下载", "在线浏览", "手机收藏"):
            self.tabs.addTab(label)
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(self.switch_source)
        self.cursor_stack = [None]
        self.next_cursor = None
        self.query = ""
        self.count = QLabel(objectName="muted")
        self.search = QLineEdit(placeholderText="搜索标题或画册 ID", clearButtonEnabled=True)
        self.search.setMaxLength(1024)
        self.search.textChanged.connect(self.text_changed)
        self.search.returnPressed.connect(self.search_now)
        self.submit = QPushButton("搜索")
        self.submit.clicked.connect(self.search_now)
        self.refresh = QPushButton("刷新")
        self.refresh.clicked.connect(self.reload)
        self.previous = QPushButton("上一页")
        self.following = QPushButton("下一页")
        self.previous.clicked.connect(lambda: self.load(self.query, self.cursor_stack[:-1]))
        self.following.clicked.connect(lambda: self.load(self.query, self.cursor_stack + [self.next_cursor]))
        disconnect = QPushButton("断开连接")
        disconnect.clicked.connect(self.disconnected)
        header = QHBoxLayout()
        header.addWidget(self.tabs)
        header.addStretch()
        header.addWidget(disconnect)
        tools = QHBoxLayout()
        tools.addWidget(self.search, 1)
        for button in (self.submit, self.refresh, self.count, self.previous, self.following):
            tools.addWidget(button)
        self.status = QLabel(objectName="message", wordWrap=True)
        self.status.hide()
        self.grid = QListView()
        self.grid.setModel(self.model)
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setItemDelegate(CoverDelegate(self))
        self.grid.setMouseTracking(True)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.grid.setSpacing(0)
        self.grid.clicked.connect(self.open_item)
        self.grid.activated.connect(self.open_item)
        self.empty = QLabel(alignment=Qt.AlignCenter, objectName="muted")
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 24, 24, 10)
        layout.addLayout(header)
        layout.addLayout(tools)
        layout.addWidget(self.status)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.grid, 1)

    @property
    def source(self):
        return self.sources[self.tabs.currentIndex()]

    def start(self, entries):
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(0)
        for index in (1, 2):
            self.tabs.setTabVisible(index, self.client.phone_library)
        self.tabs.blockSignals(False)
        self.reset_search()
        self.set_entries(entries)

    def reset_search(self):
        self.cursor_stack = [None]
        self.next_cursor = None
        self.query = ""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.submit.setVisible(self.source != "downloads")
        self.search.setPlaceholderText({
            "downloads": "搜索标题或画册 ID",
            "online": "搜索在线画册",
            "favorites": "搜索手机本地收藏",
        }[self.source])

    def switch_source(self):
        self.reset_search()
        self.set_entries([])
        self.reload()

    def text_changed(self, text):
        if self.source == "downloads":
            self.filter()
        elif not text and (self.query or not self.refresh.isEnabled()):
            self.search_now()

    def search_now(self):
        if self.source != "downloads":
            self.load(self.search.text().strip(), [None])

    def open_item(self, index):
        if not self.isVisible() or not index.isValid() or not self.refresh.isEnabled():
            return
        item = index.data(Qt.UserRole)
        if item.archived:
            self.message("这本画册已归档，手机端暂不支持逐页共享。")
        else:
            self.opened.emit(item)

    def message(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def pause(self):
        self.load_timer.stop()
        self.wanted.clear()
        self.loading.clear()
        self.client.cancel_all()
        self.refresh.setEnabled(True)
        self.message("")

    def reload(self):
        self.load(self.query, self.cursor_stack)

    def load(self, query, stack):
        self.pause()
        self.refresh.setEnabled(False)
        self.previous.setEnabled(False)
        self.following.setEnabled(False)
        self.message("正在通过手机载入…")
        self.empty.hide()
        if not self.client.phone_library:
            self.client.get("downloads", self.set_entries, parse_list)
            return
        params = {"source": self.source, "q": query}
        if stack[-1]:
            params["next"] = stack[-1]

        def loaded(result, error):
            if error:
                self.set_entries(None, error)
                return
            entries, self.next_cursor = result
            self.query = query
            self.cursor_stack = stack
            self.set_entries(entries)

        self.client.get("phone/library?" + urlencode(params), loaded, parse_library)

    def set_entries(self, entries, error=""):
        self.refresh.setEnabled(True)
        self.message(error)
        paged = self.source != "downloads" and (len(self.cursor_stack) > 1 or bool(self.next_cursor))
        self.previous.setVisible(paged)
        self.following.setVisible(paged)
        self.previous.setEnabled(len(self.cursor_stack) > 1)
        self.following.setEnabled(bool(self.next_cursor))
        if not error:
            self.covers.clear()
            self.model.entries = entries
            self.filter()

    def filter(self):
        self.model.filter(self.search.text() if self.source == "downloads" else "")
        count = len(self.model.visible)
        self.count.setText(f"{count} 本" if self.source == "downloads" else f"第 {len(self.cursor_stack)} 页")
        if self.source == "downloads":
            self.empty.setText("没有匹配的画册" if self.model.entries else "手机上暂无下载记录")
        else:
            self.empty.setText("暂无本地收藏" if self.source == "favorites" and not self.query else "没有找到画册")
        self.empty.setVisible(not count)
        self.grid.setVisible(bool(count))
        self.grid.scrollToTop()

    def cover(self, gid):
        if gid in self.covers:
            self.covers.move_to_end(gid)
            return self.covers[gid]
        if gid not in self.loading:
            self.wanted.add(gid)
            if not self.load_timer.isActive():
                self.load_timer.start()
        return None

    def tile_size(self):
        # QListView wraps a tile that ends exactly at the viewport edge.
        width = self.grid.viewport().width() - 1
        column = max(120, width // max(1, width // 176))
        return QSize(column, int((column - 20) * 1.32) + 94)

    def load_covers(self):
        if not self.isVisible() or not self.refresh.isEnabled():
            return
        while self.wanted and len(self.loading) < 4:
            gid = self.wanted.pop()
            self.loading.add(gid)
            prefix = "phone/" if self.client.phone_library else ""
            self.client.get(f"{prefix}thumb/{gid}", partial(self.cover_ready, gid), thumbnail=True)
        # The next repaint queues only covers that are still on screen.
        self.wanted.clear()

    def cover_ready(self, gid, image, error):
        self.loading.remove(gid)
        self.covers[gid] = None if error else QPixmap.fromImage(image)
        # Keep the whole viewport plus partially visible rows and in-flight requests.
        # Otherwise eviction triggers another fetch on each repaint on large screens.
        viewport = self.grid.viewport()
        tile = self.tile_size()
        columns = max(1, viewport.width() // tile.width())
        rows = viewport.height() // tile.height() + 2
        while len(self.covers) > max(64, columns * rows + 4):
            self.covers.popitem(last=False)
        self.grid.viewport().update()
