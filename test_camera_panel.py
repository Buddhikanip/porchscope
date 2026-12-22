import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from unittest.mock import patch
from xml.etree import ElementTree as ET
from viewer import Viewer, Feed, QApplication
from camera_panel import CameraPanel, alerts, clip_url, Camera
from datetime import datetime

batch = ET.fromstring('<r><NotificationMessage><Topic>cam:Motion</Topic><Message><Message UtcTime="2026-12-21T05:00:00Z" PropertyOperation="Changed"><Data><SimpleItem Name="State" Value="true"/></Data></Message></Message></NotificationMessage></r>')
stamp,topic = next(alerts(batch))
assert stamp.hour == 10 and stamp.minute == 30 and topic == 'Motion'
batch.find('.//Message/Message').set('PropertyOperation','Initialized')
assert not list(alerts(batch))
assert 'starttime=2026_12_21_10_30_00' in clip_url('rtsp://localhost/cam/test',stamp,stamp)
c=Camera('localhost','test','test')
with patch.object(c,'call',side_effect=[ET.fromstring('<r><Profiles token="one"><PTZConfiguration/></Profiles></r>'),None]) as call:
    c.nudge(-1,0)
    assert 'x="-0.04"' in call.call_args.args[1]
app=QApplication([])
w=Viewer()
w.feed=Feed('rtsp://127.0.0.1:12345/cam/test')
p=CameraPanel(w,Feed,lambda _:False)
p.show()
p.messages.put(('event',(stamp,topic)))
p.refresh()
assert p.list.count()==1 and not p.moves[0].isEnabled()
p.review(p.list.item(0))
assert '10_29_55' in p.clip.url
p.reject()
assert p.stop.is_set()
print('Panel checks passed')
from events import add_event
from PySide6.QtGui import QImage
image=QImage(160,90,QImage.Format_RGB888)
image.fill(0)
add_event(w.events.list,stamp,'VideoSource/MotionAlarm',image)
item=w.events.list.item(0)
assert 'Motion detected' in item.text() and not item.icon().isNull()
with patch('camera_panel.threading.Thread'):
    panel=CameraPanel(w,Feed,lambda port:False)
    panel.review(item)
    panel.jump(45)
    assert '10_30_40' in panel.clip.url
    panel.audio.click()
    assert panel.clip.listen
    panel.pause.click()
    assert panel.clip.stop.is_set()
    panel.pause.click()
    assert not panel.clip.stop.is_set()
    panel.speed.setCurrentIndex(1)
    assert not panel.clip.listen
    panel.live()
    assert not panel.clip
    panel.reject()
print('Event preview and SD transport checks passed')
