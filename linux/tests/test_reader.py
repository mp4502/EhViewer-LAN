"""Exercise the Qt event loop and real HTTP client against a small LAN v1 phone."""

import json
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from PyQt5.QtCore import QBuffer, QEvent, QIODevice, QPoint, QPointF, Qt
from PyQt5.QtGui import QImage, QMouseEvent, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from main import Window


class Phone(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        payload = None
        status = 200
        if self.headers.get("X-Auth-Token") != "pair+%!" or self.server.expired.is_set():
            status = 401
        elif self.path == "/api/ping":
            payload = {"name": "EhViewerLAN", "version": 1}
            if self.server.enhanced:
                payload["phoneLibrary"] = True
        elif self.path == "/api/phone/library?source=downloads":
            payload = {"items": [{"state": -1, "info": {"gid": 7, "title": "山海", "pages": 5}}]}
        elif self.path == "/api/phone/reader/7":
            payload = {"pages": 5, "progress": 2}
        elif self.path.startswith("/api/phone/page/7/"):
            index = int(self.path.rsplit("/", 1)[1])
            self.server.page_requests.append(index)
            if index == self.server.fail_page:
                status = 503
            payload = self.server.image
        elif self.path == "/api/downloads":
            payload = [{"state": 3, "info": {"gid": 7, "titleJpn": "山海", "pages": 4}}]
        elif self.path == "/api/gallery/7/pages":
            payload = {"extensions": ["jpg", None, "png", "png"]}
        elif self.path == "/api/page/7/0":
            self.server.fetching.set()
            self.server.release.wait(5)
            status = 401
        elif self.path == "/api/page/7/2":
            status = 503 if self.server.offline.is_set() else 200
            payload = self.server.image
        else:
            status = 404
        self.reply(status, payload)

    def do_POST(self):
        if self.headers.get("X-Auth-Token") != "pair+%!":
            return self.reply(401, {})
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.writes.append((self.path, payload))
        if self.path == "/api/phone/7/progress" and payload["page"] == 2:
            self.server.fetching.set()
            self.server.release.wait(12)
        self.reply(200, {"ok": not self.server.offline.is_set()})

    def reply(self, status, payload):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass


class ReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.phone = ThreadingHTTPServer(("127.0.0.1", 0), Phone)
        self.phone.enhanced = False
        self.phone.writes = []
        self.phone.page_requests = []
        self.phone.fail_page = None
        self.phone.offline = Event()
        self.phone.expired = Event()
        self.phone.fetching = Event()
        self.phone.release = Event()
        image = QImage(24, 32, QImage.Format_RGB32)
        image.fill(Qt.blue)
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        self.assertTrue(image.save(buffer, "PNG"))
        self.phone.image = bytes(buffer.data())
        Thread(target=self.phone.serve_forever, daemon=True).start()
        self.window = Window()
        self.window.show()

    def connect(self):
        form = self.window.form
        form.address.setText(f"127.0.0.1:{self.phone.server_port}")
        form.token.setText("pair+%!")
        form.submit.click()
        self.wait_for(self.window.library.grid.isVisible)

    def tearDown(self):
        self.phone.release.set()
        self.window.close()
        # Window.close() waits asynchronously for the phone's last ACK.
        # Keep the server and Qt event loop alive until the window closes.
        self.wait_for(lambda: not self.window.isVisible())
        self.phone.shutdown()
        self.phone.server_close()

    def wait_for(self, condition):
        end = time.monotonic() + 5
        while not condition() and time.monotonic() < end:
            QTest.qWait(15)
        self.assertTrue(condition())

    def test_skip_missing_page_retry_and_ignore_stale_unauthorized(self):
        self.connect()
        library = self.window.library
        self.assertEqual(library.model.entries[0].title, "山海")
        library.open_item(library.model.index(0))
        self.wait_for(self.phone.fetching.is_set)
        reader = self.window.reader
        reader.next.click()
        self.assertTrue(reader.retry.isVisible())
        self.assertEqual(reader.number.value(), 2)
        self.phone.offline.set()
        reader.next.click()
        self.wait_for(reader.retry.isVisible)
        self.phone.release.set()
        self.phone.offline.clear()
        reader.retry.click()
        self.wait_for(reader.view.isVisible)
        self.assertEqual(reader.number.value(), 3)
        self.assertEqual(reader.cache[2].size().width(), 24)
        self.phone.expired.set()
        reader.number.setValue(1)
        self.wait_for(self.window.form.isVisible)
        self.assertFalse(self.window.client.pending)
        self.assertFalse(reader.cache)
        self.assertFalse(library.model.entries)
        self.assertFalse(self.window.client.token)

    def test_phone_actions_and_ordered_progress_when_leaving(self):
        self.phone.enhanced = True
        self.connect()
        library = self.window.library
        library.open_item(library.model.index(0))
        reader = self.window.reader
        self.wait_for(self.phone.fetching.is_set)
        self.assertEqual(reader.index, 2)
        self.phone.offline.set()
        reader.favorite.click()
        self.wait_for(lambda: not reader.busy)
        self.assertFalse(reader.gallery.favorite)
        self.phone.offline.clear()
        reader.favorite.click()
        self.wait_for(lambda: reader.gallery.favorite)
        reader.download.click()
        self.wait_for(lambda: reader.gallery.state == 1)
        reader.save.click()
        reader.next.click()
        self.wait_for(lambda: reader.latest_page == 3 and not reader.busy)
        reader.number.setValue(1)
        self.wait_for(lambda: reader.latest_page == 0)
        reader.leave()
        self.assertTrue(reader.isVisible())
        self.phone.release.set()
        self.wait_for(library.isVisible)
        self.assertEqual(self.phone.writes, [
            ("/api/phone/7/progress", {"page": 2}),
            ("/api/phone/7/favorite", {"favorite": True}),
            ("/api/phone/7/favorite", {"favorite": True}),
            ("/api/phone/7/download", {}),
            ("/api/phone/7/save", {"page": 2}),
            ("/api/phone/7/progress", {"page": 0}),
        ])

    def open_reader(self, mode, preload=0):
        self.phone.enhanced = True
        self.phone.release.set()
        self.connect()
        reader = self.window.reader
        reader.mode.setCurrentIndex(mode)
        reader.preload.setCurrentIndex(reader.preload.findData(preload))
        library = self.window.library
        library.open_item(library.model.index(0))
        self.wait_for(lambda: reader.latest_page == 2 and not reader.sending_progress)
        return reader

    def test_keys_swipe_and_prefetch_do_not_advance_saved_page(self):
        reader = self.open_reader(0, 3)
        self.wait_for(lambda: 4 in reader.cache)
        self.assertEqual(self.phone.page_requests, [2, 3, 4])
        self.assertEqual(self.phone.writes, [("/api/phone/7/progress", {"page": 2})])
        QTest.keyClick(reader.view, Qt.Key_Right)
        self.assertEqual(reader.index, 3)
        reader.mode.setCurrentIndex(1)
        QTest.keyClick(reader.view, Qt.Key_Left)
        self.assertEqual(reader.index, 4)
        QTest.keyClick(reader.view, Qt.Key_Right)
        self.assertEqual(reader.index, 3)
        target = reader.view.viewport()
        QTest.mousePress(target, Qt.LeftButton, pos=QPoint(90, 80))
        QTest.mouseRelease(target, Qt.LeftButton, pos=QPoint(210, 80))
        self.assertEqual(reader.index, 4)
        QTest.keyClick(reader.view, Qt.Key_Space, Qt.ShiftModifier)
        self.assertEqual(reader.index, 3)
        self.assertEqual(self.phone.page_requests.count(3), 1)
        reader.leave()
        self.wait_for(self.window.library.isVisible)
        self.assertFalse(reader.buffer.loading)
        self.assertFalse(reader.cache)

    def test_continuous_wheel_drag_keys_and_mode_switch(self):
        reader = self.open_reader(2)
        strip = reader.strip
        self.assertTrue(strip.isVisible())
        self.assertEqual(self.phone.page_requests, [2])
        bar = strip.verticalScrollBar()
        before = bar.value()
        QTest.keyClick(strip, Qt.Key_Down)
        self.assertGreater(bar.value(), before)
        target = strip.viewport()
        before = bar.value()
        start = QPoint(220, 240)
        QTest.mousePress(target, Qt.LeftButton, pos=start)
        move = QMouseEvent(QEvent.MouseMove, QPointF(220, 120), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(target, move)
        QTest.mouseRelease(target, Qt.LeftButton, pos=QPoint(220, 120))
        self.assertEqual(bar.value(), before + 120)
        self.app.sendEvent(target, QWheelEvent(
            QPointF(start), QPointF(target.mapToGlobal(start)), QPoint(0, -90), QPoint(),
            Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False,
        ))
        self.assertEqual(bar.value(), before + 210)
        # Reveal only the top of the next page. It should load without being
        # marked as read until it reaches the centre of the viewport.
        bar.setValue(strip.tops[3] - 100)
        self.wait_for(lambda: 3 in reader.cache)
        self.assertEqual(reader.index, 2)
        self.assertEqual(len(self.phone.writes), 1)
        QTest.keyClick(strip, Qt.Key_Space)
        self.wait_for(lambda: reader.latest_page == 3 and not reader.sending_progress)
        self.assertEqual(reader.number.value(), 4)
        strip.magnify(1.25)
        self.window.resize(740, 570)
        QTest.qWait(30)
        self.assertEqual(reader.index, 3)
        reader.save.click()
        self.wait_for(lambda: not reader.busy)
        self.assertEqual(self.phone.writes[-1], ("/api/phone/7/save", {"page": 3}))
        reader.mode.setCurrentIndex(0)
        self.assertTrue(reader.view.isVisible())
        self.assertEqual(reader.index, 3)
        self.assertEqual(self.phone.page_requests.count(3), 1)
        QTest.keyClick(reader.view, Qt.Key_Home)
        self.wait_for(lambda: reader.latest_page == 0)
        reader.mode.setCurrentIndex(2)
        QTest.keyClick(strip, Qt.Key_End)
        self.wait_for(lambda: reader.latest_page == 4 and not reader.sending_progress)
        self.assertFalse(reader.next.isEnabled())
        self.window.disconnect_phone()
        self.assertFalse(reader.cache)
        self.assertFalse(strip.tops)
        self.assertFalse(self.window.client.pending)

    def test_continuous_failure_does_not_save_or_record_missing_page(self):
        reader = self.open_reader(2)
        self.phone.fail_page = 3
        reader.next.click()
        self.wait_for(reader.retry_inline.isVisible)
        self.assertTrue(reader.strip.isVisible())
        self.assertFalse(reader.save.isEnabled())
        self.assertEqual(reader.latest_page, 2)
        self.assertEqual(self.phone.page_requests, [2, 3])
        self.phone.fail_page = None
        QTest.keyClick(reader.strip, Qt.Key_R)
        self.wait_for(lambda: reader.latest_page == 3)
        self.assertTrue(reader.save.isEnabled())
        self.assertFalse(reader.retry_inline.isVisible())
        self.assertEqual(self.phone.page_requests, [2, 3, 3])
