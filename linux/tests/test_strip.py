"""Geometry regressions for a strip with unknown page sizes."""

import unittest
from types import SimpleNamespace

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QApplication, QWidget

from strip import StripView


class StripTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.model = SimpleNamespace(pages=[True] * 8, cache={}, errors={}, current=None, visible=())
        self.strip = StripView(self.model)
        self.strip.resize(720, 540)
        self.strip.show()
        self.app.processEvents()

    def tearDown(self):
        self.strip.close()

    def add_image(self, page, width, height):
        image = QPixmap(width, height)
        image.fill(Qt.darkGreen)
        self.model.cache[page] = image
        self.strip.refresh()

    def test_backfill_preserves_vertical_and_horizontal_position(self):
        view = self.strip
        view.start(4)
        self.add_image(4, 120, 190)
        view.magnify(1.5)
        view.move_by(170)
        horizontal = view.horizontalScrollBar()
        horizontal.setValue(37)
        offset = view.verticalScrollBar().value() - view.tops[4]
        self.add_image(3, 210, 64)
        self.assertEqual(view.page_window()[0], 4)
        self.assertEqual(view.verticalScrollBar().value() - view.tops[4], offset)
        self.assertEqual(horizontal.value(), 37)
        self.model.cache.pop(3)
        view.refresh()
        self.assertEqual(view.verticalScrollBar().value() - view.tops[4], offset)

    def test_short_first_and_last_pages_can_each_be_selected(self):
        view = self.strip
        for i in range(8):
            self.add_image(i, 800, 36)
        view.start(0)
        for index in (0, 1, 6, 7, 0):
            view.jump(index)
            current, visible = view.page_window()
            self.assertEqual(index, current)
            self.assertIn(index, visible)
            self.assertLessEqual(len(visible), 5)
        view.clear()
        self.model.pages = [True]
        self.model.cache.clear()
        view.start(0)
        self.add_image(0, 640, 80)
        self.assertEqual(view.page_window(), (0, (0,)))

    def test_large_gallery_only_materializes_visible_pages(self):
        self.model.pages = [True] * 100_000
        child_count = len(self.strip.findChildren(QWidget))
        self.strip.start(50_000)
        self.strip.magnify(4)
        self.add_image(50_000, 8, 4096)
        self.assertEqual(self.strip.page_window()[0], 50_000)
        self.strip.jump(99_999)
        self.assertEqual(self.strip.page_window()[0], 99_999)
        self.assertEqual(len(self.strip.findChildren(QWidget)), child_count)
