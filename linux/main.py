"""EhViewer LAN desktop entry point."""

import sys
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from lan import Client, pairing, parse_library, parse_list, parse_ping
from library import Library
from reader import Reader


STYLE = """
QWidget { font-size: 14px; color: #192f2b; }
QStackedWidget#window { background: #f3f6f5; }
QFrame#card { background: #ffffff; border-radius: 20px; border: 1px solid #dce5e1; }
QLabel#title { font-size: 23px; font-weight: bold; }
QLabel#muted, QCheckBox { color: #536b66; }
QLabel#message { color: #a03c28; font-size: 13px; }
QTabBar::tab { color: #516561; padding: 10px 15px; border-bottom: 3px solid transparent; }
QTabBar::tab:selected { color: #00614e; border-bottom-color: #08745f; font-weight: bold; }
QTabBar::tab:hover { background: #dfede9; }
QLineEdit, QSpinBox {
    background: #fafcfb; border: 1px solid #c7d5d1; padding: 9px 12px;
    border-radius: 8px; selection-background-color: #077864;
}
QLineEdit:focus, QSpinBox:focus { border-color: #077864; background: #ffffff; }
QPushButton {
    color: #0b5549; background: #dfede9; padding: 9px 16px; border-radius: 8px;
    border: 1px solid transparent;
}
QPushButton:focus { border-color: #077864; }
QPushButton:hover { background: #cde5dd; }
QPushButton:pressed { background: #b3dacd; }
QPushButton#primary { color: white; background: #096e5b; font-weight: bold; padding: 12px; }
QPushButton#primary:hover { background: #055b4c; }
QPushButton#primary:pressed { background: #064c40; }
QListView { background: transparent; border: 0; outline: 0; }
QWidget#reader, QGraphicsView { background: #141817; }
QWidget#reader QLabel { color: #f3f6f5; }
QWidget#reader QPushButton, QWidget#reader QSpinBox, QWidget#reader QComboBox {
    color: #eef3f1; background: #2d3634; border-color: #36423f;
}
QWidget#reader QPushButton:hover { background: #45534f; }
QWidget#reader QPushButton:disabled { color: #82918c; background: #202725; }
QWidget#reader QLabel#feedback { color: #9adac6; font-size: 13px; }
QWidget#reader QPushButton { padding: 8px 11px; }
QWidget#reader QComboBox { padding: 8px; border: 1px solid #45534f; border-radius: 8px; }
QWidget#reader QComboBox:hover { border-color: #9adac6; }
QWidget#reader QComboBox QAbstractItemView {
    background: #2d3634; color: #eef3f1; selection-background-color: #096e5b;
    selection-color: white; outline: 0; padding: 4px;
}
QPushButton:disabled { color: #738580; background: #e8eeeb; }
"""


class PairingForm(QWidget):
    def __init__(self):
        super().__init__()
        card = QFrame(objectName="card")
        card.setFixedWidth(464)
        form = QVBoxLayout(card)
        form.setContentsMargins(36, 30, 36, 32)
        form.setSpacing(9)
        logo = QLabel()
        logo.setPixmap(QApplication.windowIcon().pixmap(58, 58))
        brand = QHBoxLayout()
        brand.addWidget(logo)
        brand.addWidget(QLabel("EhViewer LAN", objectName="title"))
        brand.addStretch()
        form.addLayout(brand)
        form.addSpacing(6)
        form.addWidget(QLabel(
            "让两台设备连接同一局域网。在手机 EhViewer 下载页顶部点局域网图标，开启共享并保持应用在前台。",
            objectName="muted", wordWrap=True,
        ))
        form.addSpacing(12)
        form.addWidget(QLabel("手机地址"))
        self.address = QLineEdit(placeholderText="例如 192.168.1.10:8347", clearButtonEnabled=True)
        form.addWidget(self.address)
        form.addSpacing(8)
        token_header = QHBoxLayout()
        token_header.addWidget(QLabel("配对令牌"))
        token_header.addStretch()
        self.reveal = QCheckBox("显示")
        self.reveal.toggled.connect(self.toggle_token)
        token_header.addWidget(self.reveal)
        form.addLayout(token_header)
        self.token = QLineEdit(placeholderText="输入手机上显示的令牌", echoMode=QLineEdit.Password)
        form.addWidget(self.token)
        self.error = QLabel(objectName="message", textFormat=Qt.PlainText, wordWrap=True)
        self.error.hide()
        form.addWidget(self.error)
        form.addSpacing(10)
        self.submit = QPushButton("连接手机", objectName="primary")
        form.addWidget(self.submit)
        layout = QVBoxLayout(self)
        layout.addWidget(card, 0, Qt.AlignCenter)

    def toggle_token(self, visible):
        self.token.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)

    def update_state(self, busy=False, error=""):
        self.error.setText(error)
        self.error.setVisible(bool(error))
        self.address.setEnabled(not busy)
        self.token.setEnabled(not busy)
        self.submit.setText("取消连接" if busy else "连接手机")


class Window(QStackedWidget):
    def __init__(self):
        super().__init__(objectName="window")
        self.setWindowTitle("EhViewer LAN")
        self.resize(1060, 740)
        self.setMinimumSize(580, 520)
        self.client = Client(self)
        self.closing = False
        self.form = PairingForm()
        self.library = Library(self.client)
        self.reader = Reader(self.client)
        self.addWidget(self.form)
        self.addWidget(self.library)
        self.addWidget(self.reader)
        self.form.submit.clicked.connect(self.connect_phone)
        self.form.address.returnPressed.connect(self.form.token.setFocus)
        self.form.token.returnPressed.connect(self.connect_phone)
        self.client.unauthorized.connect(self.auth_failed)
        self.library.disconnected.connect(self.disconnect_phone)
        self.library.opened.connect(self.open_gallery)
        self.reader.closed.connect(self.close_gallery)
        self.form.address.setFocus()

    def connect_phone(self):
        if self.client.address:
            self.disconnect_phone()
            return
        try:
            address, token = pairing(self.form.address.text(), self.form.token.text())
        except ValueError as exc:
            self.form.update_state(error=str(exc))
            return
        self.client.address = address
        self.client.token = token
        self.form.update_state(busy=True)
        self.client.get("ping", self.ping_ready, parse_ping)

    def ping_ready(self, enhanced, error):
        if error:
            self.connection_failed(error)
        elif enhanced:
            self.client.phone_library = True
            self.client.get("phone/library?source=downloads", self.list_ready, parse_library)
        else:
            self.client.get("downloads", self.list_ready, parse_list)

    def connection_failed(self, error):
        self.client.disconnect_phone()
        self.form.update_state(error=error)

    def list_ready(self, entries, error):
        if error:
            self.connection_failed(error)
            return
        self.form.reveal.setChecked(False)
        self.form.token.clear()
        self.form.update_state()
        self.library.start(entries[0] if self.client.phone_library else entries)
        self.setCurrentWidget(self.library)
        self.library.search.setFocus()
        self.setWindowTitle(f"EhViewer LAN  ·  {self.client.address}")

    def auth_failed(self):
        self.disconnect_phone()
        self.form.update_state(error="配对令牌无效或已更换，请重新输入。")
        self.form.token.setFocus()

    def disconnect_phone(self):
        if self.isFullScreen():
            self.showNormal()
        self.client.disconnect_phone()
        self.reader.reset()
        self.library.pause()
        self.library.start([])
        self.form.token.clear()
        self.form.reveal.setChecked(False)
        self.form.update_state()
        self.setCurrentWidget(self.form)
        self.setWindowTitle("EhViewer LAN")
        if self.closing:
            self.close()

    def open_gallery(self, gallery):
        self.library.pause()
        self.setCurrentWidget(self.reader)
        self.reader.open_gallery(gallery)

    def close_gallery(self):
        if self.closing:
            self.close()
            return
        if self.isFullScreen():
            self.showNormal()
        refresh_favorites = self.library.source == "favorites" and not self.reader.gallery.favorite
        self.reader.reset()
        self.setCurrentWidget(self.library)
        if refresh_favorites:
            self.library.reload()
        else:
            self.library.grid.viewport().update()
        self.library.grid.setFocus()

    def closeEvent(self, event):
        if self.client.writes:
            event.ignore()
            self.closing = True
            self.reader.leave()
            return
        self.client.disconnect_phone()
        self.reader.reset()
        self.client.pool.waitForDone()
        super().closeEvent(event)


def app_icon():
    folder = Path(__file__).resolve().parent
    installed = folder.parent / "icons/hicolor/512x512/apps/ehviewer-lan.png"
    if installed.exists():
        return QIcon(str(installed))
    return QIcon(str(folder.parent / "fastlane/metadata/android/en-US/images/icon.png"))


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setApplicationName("EhViewer LAN")
    app.setDesktopFileName("ehviewer-lan")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(app_icon())
    window = Window()
    window.show()
    sys.exit(app.exec_())
