import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
import av
from viewer import Viewer, Feed, QApplication, QImage
from camera_panel import CameraPanel
from events import Motion
from PySide6.QtGui import QPainter, QColor

app=QApplication([])
w=Viewer()
w.feed=Feed('rtsp://127.0.0.1:12345/cam/test')
w.show()
w.note('Saved')
assert w.notice_timer.isActive()
w.notice_timer.timeout.emit()
assert not w.notice.isVisible()
detector=Motion()
def frame(offset):
    im=QImage(320,180,QImage.Format_RGB888)
    im.fill(0)
    painter=QPainter(im)
    painter.fillRect(offset,60,50,50,QColor('white'))
    painter.end()
    return im
assert not detector.sample(frame(0),0)
assert not detector.sample(frame(0),1)
assert not detector.sample(frame(40),2)
assert detector.sample(frame(80),3)
assert not detector.sample(frame(120),4)
with TemporaryDirectory() as folder, patch('camera_panel.destination',side_effect=lambda suffix:Path(folder)/('check'+suffix)):
    p=CameraPanel(w,Feed,lambda _:False,playback=True)
    p.show()
    app.processEvents()
    assert not p.moves[0].isVisible() and p.date.isVisible()
    with patch('camera_panel.threading.Thread'):
        p.play()
    p.clip.decoded=True
    p.clip.latest=frame(10)
    p.refresh()
    p.refresh()
    p.snapshot.click()
    p.record.click()
    for i in range(6):
        time.sleep(.05)
        p.clip.latest=frame(i*10)
        p.refresh()
    p.pause.click()
    assert p.recorder is None
    assert QImage(folder+'/check.png').width()==320
    with av.open(folder+'/check.mp4') as source:
        assert len(list(source.decode(video=0)))>=3
    p.reject()
p=CameraPanel(w,Feed,lambda _:False)
p.show()
app.processEvents()
assert p.moves[0].isVisible() and not p.date.isVisible()
p.camera=Mock()
p.commands.put((1,0))
p.commands.put((-1,0))
p.commands.put(None)
p.monitor()
p.camera.assert_called_once()
p.camera.return_value.prepare_ptz.assert_called_once()
assert p.camera.return_value.nudge.call_count==2
p.reject()
w.close()
print('Playback PNG and MP4, toast, split panels, motion and reused PTZ session passed')
