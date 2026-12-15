"""Session-only desktop client for the phone's EhViewerLAN API."""

import json
import re
from dataclasses import dataclass
from typing import Callable, Optional

from PyQt5.QtCore import (
    QBuffer, QIODevice, QObject, QRunnable, QSize, Qt, QThreadPool, QUrl, pyqtSignal,
)
from PyQt5.QtGui import QImage, QImageReader
from PyQt5.QtNetwork import (
    QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest,
)


@dataclass
class Gallery:
    gid: int
    title: str
    alternate: str
    pages: int
    state: int
    archived: bool
    favorite: bool = False

    @property
    def description(self):
        if self.archived:
            return "已归档 · 暂不支持阅读"
        status = {0: "已暂停", 1: "等待中", 2: "下载中", 3: "已下载", 4: "下载失败"}
        count = f"{self.pages} 页" if self.pages else ""
        return " · ".join(filter(None, [count, status.get(self.state), "已收藏" if self.favorite else ""]))


def pairing(address, token):
    address = address.strip()
    if "://" not in address:
        address = "http://" + address
    url = QUrl(address, QUrl.StrictMode)
    if (not url.isValid() or url.scheme() != "http" or not url.host()
            or url.userInfo() or url.path() not in ("", "/")
            or url.hasQuery() or url.hasFragment() or url.port() == 0):
        raise ValueError("请填写手机显示的 HTTP 地址和端口。")
    url.setPath("")
    if url.port() == -1:
        url.setPort(8347)
    token = token.strip()
    if not re.fullmatch(r"[!-~]{1,128}", token):
        raise ValueError("请填写 1–128 位配对令牌，仅限英文、数字和英文符号。")
    return url.toString(), token.encode("ascii")


def parse_ping(data):
    if not isinstance(data, dict) or data.get("name") != "EhViewerLAN" or data.get("version") != 1:
        raise ValueError("请确认手机已开启 EhViewer 局域网共享，且协议版本为 1。")
    return data.get("phoneLibrary") is True


def parse_gallery(entry):
    info = entry["info"]
    gid = info["gid"]
    if type(gid) is not int or gid <= 0:
        raise TypeError
    alternate = (info.get("titleJpn") or "").strip()
    title = (info.get("title") or "").strip() or alternate or f"画册 {gid}"
    pages = info.get("pages", 0)
    state = entry["state"]
    if type(pages) is not int or type(state) is not int:
        raise TypeError
    return Gallery(gid, title, alternate, pages, state, entry.get("archived", False), entry.get("favorite") is True)


def parse_list(data):
    if not isinstance(data, list):
        raise TypeError
    return [parse_gallery(entry) for entry in data]


def parse_library(data):
    cursor = data.get("next")
    if cursor is not None and not isinstance(cursor, str):
        raise TypeError
    return parse_list(data["items"]), cursor


def parse_reader(data):
    pages, progress = data["pages"], data["progress"]
    if type(pages) is not int or not 0 < pages <= 100_000 or type(progress) is not int:
        raise TypeError
    return [True] * pages, progress if 0 <= progress < pages else 0


def parse_result(data):
    if data.get("ok") is not True:
        raise ValueError("手机未确认操作，请刷新后检查。")
    return True


def parse_pages(data):
    pages = data["extensions"]
    if not isinstance(pages, list) or any(p is not None and not isinstance(p, str) for p in pages):
        raise TypeError
    if not any(pages):
        raise ValueError("画册暂无可读页面，请检查手机上的下载文件。")
    return pages, 0


@dataclass(eq=False)
class Request:
    callback: Callable
    reply: Optional[QNetworkReply] = None


class DecodeImage(QRunnable):
    """Workers only read immutable input. The GUI thread owns requests and pixmaps."""

    def __init__(self, raw, thumbnail, request, completed):
        super().__init__()
        self.raw = raw
        self.thumbnail = thumbnail
        self.request = request
        self.completed = completed

    def run(self):
        buffer = QBuffer(self.raw)
        buffer.open(QIODevice.ReadOnly)
        reader = QImageReader(buffer)
        reader.setAutoTransform(True)
        size = reader.size()
        image = QImage()
        error = "图片无法解码，请检查文件或系统的图像格式插件。"
        if size.width() * size.height() > 64_000_000:
            error = "图片尺寸过大，请在手机上查看。"
        elif size.width() > 0 and size.height() > 0:
            bounds = QSize(400, 520) if self.thumbnail else QSize(4096, 4096)
            if size.width() > bounds.width() or size.height() > bounds.height():
                reader.setScaledSize(size.scaled(bounds, Qt.KeepAspectRatio))
            image = reader.read()
        self.completed.emit(self.request, image, error if image.isNull() else "")


class Client(QObject):
    unauthorized = pyqtSignal()
    decoded = pyqtSignal(object, QImage, str)
    writes_finished = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.network.setRedirectPolicy(QNetworkRequest.ManualRedirectPolicy)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.decoded.connect(self._deliver, Qt.QueuedConnection)
        self.pending = set()
        self.writes = set()
        self.phone_library = False
        self.address = ""
        self.token = b""

    def cancel_all(self):
        # Retire the screen immediately. Let Qt dispose of the replies on its event
        # loop so a queued HTTP error cannot race an explicit abort on the same reply.
        pending, self.pending = self.pending, set()
        self.pool.clear()
        for request in pending:
            if request.reply is not None:
                request.reply.deleteLater()

    def cancel(self, request):
        """Retire one GET before Qt can deliver its HTTP or decode result."""
        if request in self.pending:
            self.pending.remove(request)
            if request.reply is not None:
                request.reply.deleteLater()
            if not self.pending:
                self.pool.clear()

    def disconnect_phone(self):
        self.pending.update(self.writes)
        self.writes.clear()
        self.cancel_all()
        self.phone_library = False
        self.address = ""
        self.token = b""

    def _deliver(self, request, value, error):
        if request in self.pending:
            self.pending.remove(request)
            request.callback(value, error)
        elif request in self.writes:
            self.writes.remove(request)
            request.callback(value, error)
            if not self.writes:
                self.writes_finished.emit()

    def get(self, path, callback, parser=None, thumbnail=False):
        return self._send(path, callback, parser, thumbnail)

    def post(self, gid, action, payload, callback):
        self._send(f"phone/{gid}/{action}", callback, parse_result, False, payload)

    def _send(self, path, callback, parser, thumbnail, payload=None):
        query = QNetworkRequest(QUrl(self.address + "/api/" + path))
        query.setRawHeader(b"X-Auth-Token", self.token)
        query.setAttribute(QNetworkRequest.CookieSaveControlAttribute, QNetworkRequest.Manual)
        query.setTransferTimeout(30000 if path.startswith("phone/") or not parser else 10000)
        if payload is None:
            reply = self.network.get(query)
            pending = self.pending
        else:
            # Paging cancels image requests only. Writes stay bound to this phone
            # until acknowledged, explicitly disconnected or timed out.
            query.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
            reply = self.network.post(query, json.dumps(payload).encode())
            pending = self.writes
        request = Request(callback, reply)
        pending.add(request)
        limit = (8 if thumbnail else 48) * 1024 * 1024
        reply.setReadBufferSize(limit + 1)

        def check_size():
            if reply.bytesAvailable() > limit:
                reply.abort()

        def finished():
            reply.deleteLater()
            if request not in self.pending and request not in self.writes:
                return
            request.reply = None
            status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
            if status == 401:
                pending.remove(request)
                self.unauthorized.emit()
                return
            if status == 404:
                error = "手机上找不到此文件。"
            elif status == 410:
                error = "手机共享会话已更新，请返回列表刷新后重试。"
            elif status == 409:
                error = "手机未能完成操作，请检查下载队列或存储权限。"
            elif status == 502:
                error = "手机处理失败，请检查手机上的登录状态和网络。"
            elif status == 400:
                error = "手机无法识别请求，请刷新后重试。"
            elif reply.bytesAvailable() > limit:
                error = "文件过大，无法载入。"
            elif status != 200 or reply.error() != QNetworkReply.NoError:
                error = "无法连接手机，请检查网络并将手机上的 EhViewer 保持在前台。"
            else:
                raw = reply.readAll()
                if parser is None:
                    self.pool.start(DecodeImage(raw, thumbnail, request, self.decoded))
                    return
                try:
                    value = parser(json.loads(bytes(raw)))
                except (json.JSONDecodeError, UnicodeError, TypeError, KeyError, AttributeError, RecursionError):
                    error = "手机返回的数据格式异常，请检查共享版本。"
                except ValueError as exc:
                    error = str(exc)
                else:
                    self._deliver(request, value, "")
                    return
            self._deliver(request, None, error)

        reply.readyRead.connect(check_size)
        reply.finished.connect(finished)
        return request
