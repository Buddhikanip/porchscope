from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QFrame, QVBoxLayout, QPushButton

STYLE = """
QWidget {color:#edf3fa; font-size:14px}
QWidget#viewer,QDialog {background:#0d121b}
QFrame#card {background:#161f2d;border:1px solid #273448;border-radius:16px}
QLabel#title {font-size:23px;font-weight:700}
QLabel#section {font-size:16px;font-weight:600}
QLabel#hint,QCheckBox {color:#a5b6cc;font-size:13px}
QLabel#badge {background:#163833;color:#65e5c6;padding:6px 12px;border-radius:12px;font-weight:600}
QLabel#video {background:#05090f;color:#9eafc5;border-radius:14px;padding:2px}
QPushButton,QLineEdit,QComboBox,QDateTimeEdit,QListWidget {
 background:#202d40;border:1px solid #334259;border-radius:9px;padding:9px 12px}
QPushButton {font-weight:500;min-height:18px}
QPushButton:hover {background:#2d4058;border-color:#59718d}
QPushButton:pressed,QPushButton:checked {color:#80f1d7;background:#16453f;border-color:#49bba7}
QPushButton:disabled {color:#7789a3;background:#161e2b;border-color:#243044}
QPushButton#primary {color:#062c27;background:#61e1c4;border-color:#61e1c4;font-weight:700}
QPushButton#primary:hover {background:#91f3db}
QPushButton#record:checked {background:#682f3b;border-color:#fb8294;color:#fff}
QPushButton#arrow {min-height:40px;min-width:40px;border-radius:20px;padding:0}
QPushButton#link {background:transparent;color:#9db9d8;border:none;padding:3px}
QLineEdit,QComboBox,QDateTimeEdit,QListWidget {background:#0e1622;selection-background-color:#21695f}
QLineEdit:focus,QComboBox:focus,QDateTimeEdit:focus,QPushButton:focus {border:1px solid #60d8c0}
QComboBox QAbstractItemView,QCalendarWidget QWidget,QToolTip {background:#1b293a;color:#edf3fa;selection-background-color:#236158}
QListWidget::item {padding:7px;border-radius:6px}
QListWidget::item:selected {background:#224d52}
QListWidget::item:hover {background:#26394e}
"""
PATHS = {
 'rotate':'M3 4v6h6 M3 10a9 9 0 1 1 1 7',
 'camera':'M3 6h12v12H3z M15 10l6-4v12l-6-4',
 'record':'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
 'photo':'M2 7h5l2-3h6l2 3h5v13H2z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
 'full':'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5',
 'sound':'M3 9h4l5-4v14l-5-4H3z M16 8q4 4 0 8 M19 5q7 7 0 14',
 'left':'M20 12H4l7-7 M4 12l7 7','right':'M4 12h16l-7-7 M20 12l-7 7',
 'up':'M12 20V4l-7 7 M12 4l7 7','down':'M12 4v16l-7-7 M12 20l7-7',
}
def icon(name):
    pix = QPixmap(40,40)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[name]}" fill="none" stroke="#c0d7e8" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pix)

def label(text, role='hint'):
    widget = QLabel(text)
    widget.setObjectName(role)
    return widget

def card():
    frame = QFrame()
    frame.setObjectName('card')
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18,18,18,18)
    layout.setSpacing(10)
    return frame,layout

def rotation_button():
    button = QPushButton(icon('rotate'),'Rotate 180°')
    button.setCheckable(True)
    button.setToolTip('Turn the picture upside down and reverse pan and tilt')
    button.toggled.connect(lambda on: button.setText('Reset rotation' if on else 'Rotate 180°'))
    return button
