"""Drive the page window with explicit, out-of-order phone replies."""

import unittest

from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QApplication

from pages import PageBuffer


class FakeClient:
    phone_library = True

    def __init__(self):
        self.paths = []
        self.pending = {}

    def get(self, path, callback):
        index = int(path.rsplit("/", 1)[1])
        if index in self.pending:
            raise AssertionError(f"Duplicate request for page {index}")
        self.paths.append(path)
        self.pending[index] = callback
        return index, callback

    def cancel(self, request):
        index, callback = request
        if self.pending.pop(index) is not callback:
            raise AssertionError("Cancelled a replacement request")

    def finish(self, index, error=""):
        image = QImage(16, 24, QImage.Format_RGB32)
        image.fill(0)
        self.pending.pop(index)(None if error else image, error)


class PageBufferTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.client = FakeClient()
        self.changed = []
        self.buffer = PageBuffer(self.client, self.page_changed)
        self.buffer.open(7, [True] * 8)

    def focus(self, current, visible=None, direction=1, depth=2):
        self.window = (current, visible or (current,), direction, depth)
        self.buffer.focus(*self.window)

    def page_changed(self, index):
        self.changed.append(index)
        self.buffer.focus(*self.window)

    def test_prefetch_follows_direction_and_skips_cached_pages(self):
        self.focus(3)
        for index in (3, 4, 5):
            self.assertEqual(list(self.client.pending), [index])
            self.client.finish(index)
        self.assertFalse(self.client.pending)
        self.assertEqual(self.changed, [3])
        self.focus(4, direction=-1)
        self.client.finish(2)
        self.assertEqual(self.client.paths, [f"phone/page/7/{i}" for i in (3, 4, 5, 2)])
        self.assertFalse(self.client.pending)

    def test_visible_pages_take_both_slots_and_reuse_pending_prefetch(self):
        self.focus(2)
        self.client.finish(2)
        self.focus(4, (3, 4, 5))
        self.assertEqual(set(self.client.pending), {3, 4})
        self.client.finish(3)
        self.assertEqual(set(self.client.pending), {4, 5})
        self.client.finish(5)
        self.assertEqual(list(self.client.pending), [4])
        self.client.finish(4)
        self.assertEqual(list(self.client.pending), [6])
        self.assertEqual(self.client.paths.count("phone/page/7/3"), 1)
        self.assertEqual(self.changed, [2, 3, 5, 4])

    def test_disable_prefetch_and_reset_during_a_jump(self):
        self.focus(1)
        self.client.finish(1)
        self.assertIn(2, self.client.pending)
        self.focus(1, depth=0)
        self.assertFalse(self.client.pending)
        self.focus(2, depth=0)
        self.client.finish(2)
        self.assertFalse(self.client.pending)
        self.focus(4, (4, 5))
        self.focus(7, (6, 7))
        self.assertEqual(set(self.client.pending), {6, 7})
        self.buffer.reset()
        self.assertFalse(self.client.pending)
        self.assertFalse(self.buffer.cache)
        self.assertFalse(self.buffer.loading)
        self.assertFalse(self.buffer.pages)

    def test_prefetch_failure_is_quiet_and_visible_failure_needs_retry(self):
        self.focus(6)
        self.client.finish(6)
        self.client.finish(7, "offline")
        self.focus(6)
        self.assertFalse(self.client.pending)
        self.assertFalse(self.buffer.errors)
        self.assertEqual(self.changed, [6])
        self.focus(7)
        self.client.finish(7, "timeout")
        self.assertEqual(self.buffer.errors, {7: "timeout"})
        self.assertFalse(self.client.pending)
        self.buffer.retry(7)
        self.client.finish(7)
        self.assertIn(7, self.buffer.cache)
        self.assertFalse(self.buffer.errors)
        self.assertFalse(self.client.pending)

    def test_legacy_missing_page_can_be_retried_after_download(self):
        self.client.phone_library = False
        self.buffer.open(8, ["jpg", None, "png"])
        self.focus(0)
        self.client.finish(0)
        self.assertEqual(self.client.paths, ["page/8/0", "page/8/2"])
        self.focus(1, depth=0)
        self.assertIn(1, self.buffer.errors)
        self.buffer.retry(1)
        self.client.finish(1)
        self.assertTrue(self.buffer.pages[1])
        self.assertIn(1, self.buffer.cache)
        self.assertFalse(self.buffer.errors)

    def test_count_limit_keeps_nearest_pages_without_refetching_evictions(self):
        self.buffer.MAX_PAGES = 2
        self.focus(0)
        for i in (0, 1, 2):
            self.client.finish(i)
        self.focus(0)
        self.assertEqual(set(self.buffer.cache), {0, 1})
        self.assertFalse(self.client.pending)
        self.focus(1, depth=1)
        self.client.finish(2)
        self.assertEqual(set(self.buffer.cache), {1, 2})

    def test_byte_budget_may_be_exceeded_only_by_visible_pages(self):
        self.focus(0)
        self.client.finish(0)
        pixmap = self.buffer.cache[0]
        self.buffer.MAX_BYTES = pixmap.width() * pixmap.height() * pixmap.depth() // 8 + 1
        self.client.finish(1)
        self.focus(0)
        self.assertEqual(set(self.buffer.cache), {0})
        self.assertFalse(self.client.pending)
        self.focus(1, (0, 1))
        self.client.finish(1)
        self.assertEqual(set(self.buffer.cache), {0, 1})
        self.assertFalse(self.client.pending)
