"""One gallery's in-memory page window. All mutations run on the Qt GUI thread."""

from collections import OrderedDict
from functools import partial

from PyQt5.QtGui import QPixmap


class PageBuffer:
    MAX_PAGES = 10
    MAX_BYTES = 128 * 1024 * 1024
    MAX_REQUESTS = 2  # The phone has two page slots, also used by Save.

    def __init__(self, client, changed):
        self.client = client
        self.changed = changed
        self.cache = OrderedDict()
        self.loading = {}
        self.errors = {}
        self.reset()

    def reset(self):
        for request in self.loading.values():
            self.client.cancel(request)
        self.loading.clear()
        self.errors.clear()
        self.cache.clear()
        self.pages = []
        self.visible = ()
        self.ahead = []
        self.current = None
        self.paused = False

    def open(self, gid, pages):
        self.pages = pages
        self.prefix = f"{'phone/' if self.client.phone_library else ''}page/{gid}/"

    def focus(self, current, visible, direction, depth):
        # Keep the visible set in document order. A reversed key layout only
        # changes how the user navigates, never how pages are numbered.
        edge = visible[-1] if direction > 0 else visible[0]
        ahead = [edge + step * direction for step in range(1, depth + 1)]
        ahead = [i for i in ahead if 0 <= i < len(self.pages) and self.pages[i]]
        if (current, visible, ahead) != (self.current, self.visible, self.ahead):
            self.paused = False
        self.current, self.visible, self.ahead = current, visible, ahead
        for i in list(self.errors):
            if i not in visible:
                del self.errors[i]
        for i in visible:
            if i in self.cache:
                self.cache.move_to_end(i)
            elif not self.pages[i] and i not in self.loading:
                self.errors.setdefault(i, "这一页尚未下载或文件已丢失，可跳过或重试。")
        self.trim()
        self.schedule()

    def trim(self):
        # Never evict a displayed image. With large images the viewport itself
        # can exceed the target, in which case no speculative pages are kept.
        def size(p):
            return p.width() * p.height() * ((p.depth() + 7) // 8)

        used = sum(map(size, self.cache.values()))
        old = [i for i in self.cache if i not in self.visible and i not in self.ahead]
        for i in old + list(reversed(self.ahead)):
            if used <= self.MAX_BYTES and len(self.cache) <= self.MAX_PAGES:
                break
            if i in self.cache:
                used -= size(self.cache.pop(i))
                if i in self.ahead:
                    self.paused = True
        if used >= self.MAX_BYTES:
            self.paused = True

    def schedule(self):
        # Promote an in-flight prefetch when it becomes visible. Give reads on
        # screen both slots, but only use one slot for speculative network I/O.
        missing = [i for i in self.visible if i not in self.cache and i not in self.errors]
        wanted = sorted(missing, key=lambda i: abs(i - self.current))[:self.MAX_REQUESTS]
        if not wanted and self.current in self.cache and not self.paused:
            wanted = [i for i in self.ahead if i not in self.cache][:1]
        for i in list(self.loading):
            if i not in wanted:
                self.client.cancel(self.loading.pop(i))
        for i in wanted:
            if i not in self.loading:
                self.loading[i] = self.client.get(self.prefix + str(i), partial(self.ready, i))

    def retry(self, index):
        if index in self.visible and index in self.errors:
            del self.errors[index]
            self.schedule()

    def ready(self, index, image, error):
        del self.loading[index]
        if not error:
            pixmap = QPixmap.fromImage(image)
            if pixmap.isNull():
                error = "图片无法载入，请重试。"
            else:
                self.cache[index] = pixmap
                if not self.pages[index]:
                    self.pages[index] = True  # A missing phone download has completed.
        if index in self.visible:
            if error:
                self.errors[index] = error
            # The image's actual size can change which other pages are visible.
            # The reader recomputes the window before scheduling any more work.
            self.changed(index)
        else:
            if error:
                self.paused = True
            self.trim()
            self.schedule()
