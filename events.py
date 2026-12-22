import queue
import threading
import time
import subprocess
import sys
from urllib.parse import urlsplit
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QImage
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QCheckBox, QSystemTrayIcon
from ui import card, label, icon
from playback import local_camera


def title(topic):
    return {'LocalMotion':'Motion · Live video','MotionAlarm':'Motion detected','Motion':'Motion detected',
            'Crossed':'Line crossed','ObjectsInside':'Activity in zone',
            'DetectedSound':'Sound detected','Tamper':'Camera tampering',
            'DigitalInput':'Alarm input','AnalyticsService':'Scene changed',
            'Human':'Person detected','Pet':'Pet detected'}.get(topic.split('/')[-1],'Camera activity')


def add_event(view, stamp, topic, image=None):
    item = QListWidgetItem(title(topic)+'\n'+stamp.strftime('%d %b   ·   %H:%M:%S'))
    item.setToolTip('Open SD playback from five seconds before this alert')
    item.setData(Qt.UserRole,int(stamp.timestamp()))
    if image is not None:
        item.setIcon(QIcon(QPixmap.fromImage(image.scaled(112,64,Qt.KeepAspectRatio,Qt.SmoothTransformation))))
    view.insertItem(0,item)
    if view.count()>100:
        view.takeItem(100)


def listen(host, login, stop, output):
    from camera_api import Camera
    from camera_panel import alerts
    while not stop.is_set():
        try:
            if local_camera()!=host:
                raise ValueError
            camera=Camera(host,*login)
            camera.discover()
            for batch in camera.events(stop):
                output.put('Listening · Select an alert to replay')
                for event in alerts(batch):
                    output.put(event)
        except Exception:
            output.put('Events unavailable · Retrying in 30 seconds')
            stop.wait(30)


class Motion:
    """Detect sustained changes in a small luminance sample, in memory only."""
    def __init__(self):
        self.previous = None
        self.streak = 0
        self.next_sample = self.cooldown = 0

    def sample(self, image, now):
        if now < self.next_sample or image is None:
            return False
        self.next_sample = now + .4
        small = image.scaled(96,54,Qt.IgnoreAspectRatio,Qt.SmoothTransformation).convertToFormat(QImage.Format_Grayscale8)
        # Ignore the timestamp and channel name at the picture edges.
        pixels = bytes(small.constBits())[96*5:-96*5]
        prior,self.previous = self.previous,pixels
        if prior is None:
            return False
        changed = sum(abs(a-b)>28 for a,b in zip(pixels,prior))
        self.streak = self.streak+1 if 24 <= changed < len(pixels)*.45 else 0
        if self.streak>=2 and now>=self.cooldown:
            self.cooldown = now+20
            return True
        return False


class Events:
    def __init__(self, viewer):
        self.viewer=viewer
        self.frame, layout=card()
        self.frame.setFixedWidth(330)
        layout.addWidget(label('Front Door events','section'))
        self.notify=QCheckBox('Desktop notifications')
        self.notify.setChecked(viewer.settings.value('notifications',True,type=bool))
        self.notify.toggled.connect(lambda on: viewer.settings.setValue('notifications',on))
        layout.addWidget(self.notify)
        self.motion = QCheckBox('Detect motion in live video')
        self.motion.setChecked(viewer.settings.value('localMotion',True,type=bool))
        self.motion.toggled.connect(lambda on: viewer.settings.setValue('localMotion',on))
        layout.addWidget(self.motion)
        hint = label('Live video alerts are detected on this computer. DMSS history is separate.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.state=label('Connect on home Wi-Fi to receive alerts.')
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.list=QListWidget()
        self.list.setIconSize(QSize(100,56))
        layout.addWidget(self.list)
        self.frame.hide()
        self.tray=QSystemTrayIcon(icon('camera'),viewer)
        self.reset()

    def reset(self):
        if hasattr(self,'stop'):
            self.stop.set()
        self.stop=threading.Event()
        self.output=queue.Queue()
        self.host=None
        self.detector=Motion()
        self.recent={}
        self.list.clear()
        self.viewer.events_button.setText('Events')
        self.state.setText('Connect on home Wi-Fi to receive alerts.')

    def update(self,feed):
        host=urlsplit(feed.url).hostname
        if host!=self.host:
            self.reset()
            self.host=host
            if host=='127.0.0.1':
                self.state.setText('Relay · Camera alerts require home Wi-Fi')
            else:
                self.state.setText('Connecting to camera alerts…')
                login=(self.viewer.user.text().strip(),self.viewer.password.text())
                threading.Thread(target=listen,args=(host,login,self.stop,self.output),daemon=True).start()
        if self.motion.isChecked() and self.detector.sample(feed.latest,time.monotonic()):
            from camera_panel import ZONE
            from datetime import datetime
            self.output.put((datetime.now(ZONE),'LocalMotion'))
        while not self.output.empty():
            event=self.output.get_nowait()
            if isinstance(event,str):
                self.state.setText(event)
                continue
            stamp,topic=event
            name=title(topic)
            if stamp.timestamp()-self.recent.get(name,0)<5:
                continue
            self.recent[name]=stamp.timestamp()
            image = feed.latest
            add_event(self.list,stamp,topic,self.viewer.oriented(image) if image is not None else None)
            self.viewer.events_button.setText(f'Events  ·  {self.list.count()}')
            if self.notify.isChecked():
                try:
                    if sys.platform=='darwin':
                        subprocess.Popen(['/usr/bin/osascript','-e',f'display notification "{name}" with title "Front Door"'],stderr=subprocess.DEVNULL)
                    else:
                        self.tray.show()
                        self.tray.showMessage('Front Door',name)
                except OSError:
                    self.state.setText('Desktop notifications unavailable')
