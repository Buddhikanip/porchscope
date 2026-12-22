import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from unittest.mock import Mock, patch
from viewer import QApplication, Viewer, Feed, QImage
from camera_panel import CameraPanel

app = QApplication([])
with patch('viewer.QSettings') as settings:
    settings.return_value.value.return_value = False
    w = Viewer()
w.feed = Feed('rtsp://127.0.0.1:12345/cam/test')
frame = QImage(4,2,QImage.Format_RGB888)
frame.fill(0xff0000)
frame.setPixel(0,0,0x0000ff)
w.feed.latest = frame
w.refresh()
p = CameraPanel(w,Feed,lambda _:False)
p.ready = True
p.enable_moves()
p.camera = Mock()
p.show()
app.processEvents()
with patch('camera_panel.threading.Thread') as thread:
    thread.side_effect = lambda target,daemon: Mock(start=target)
    for sign in [1,-1]:
        for button,(x,y) in zip(p.moves,[(-1,0),(0,1),(0,-1),(1,0)]):
            button.click()
            assert p.commands.get_nowait()==(sign*x,sign*y)
            p.messages.put(("move","Live preview"))
            p.refresh()
        assert w.last.pixel(0,0)==frame.pixel(0 if sign==1 else 3,0)
        assert p.video.pixmap().toImage().pixel(0,0)==w.last.pixel(0,0)
        p.rotate.click()
        assert w.rotate.isChecked()==p.rotate.isChecked()
        p.refresh()
    p.flip.setChecked(True)
    for sign in [-1,1]:
        for button,(x,y) in zip(p.moves,[(-1,0),(0,1),(0,-1),(1,0)]):
            button.click()
            assert p.commands.get_nowait()==(sign*x,sign*y)
            p.messages.put(("move","Live preview"))
            p.refresh()
        p.rotate.click()
p.reject()
w.close()
print('Rotation, shared preview and sixteen directional checks passed')
