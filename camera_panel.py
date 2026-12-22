from ui import card, label, icon, rotation_button
from PySide6.QtWidgets import QGridLayout
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import queue
import threading
import time

import av
from PySide6.QtCore import Qt, QTimer, QDateTime
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QDateTimeEdit, QListWidget, QListWidgetItem, QSizePolicy)
from playback import local_camera, video_frames, Recorder, destination
from events import add_event
from PySide6.QtWidgets import QSlider,QCheckBox,QComboBox,QWidget
from PySide6.QtCore import QSize
from camera_api import Camera

ZONE = ZoneInfo('Asia/Colombo')


def clip_url(url, start, end):
    return (url.split('/cam/')[0] + '/cam/playback?channel=1&starttime=' +
            start.strftime('%Y_%m_%d_%H_%M_%S') + '&endtime=' + end.strftime('%Y_%m_%d_%H_%M_%S'))


def alerts(batch):
    for item in batch.findall('.//{*}NotificationMessage'):
        msg = item.find('./{*}Message/{*}Message')
        if msg is None or msg.get('PropertyOperation') in ('Initialized', 'Deleted'):
            continue
        data = msg.findall('./{*}Data/{*}SimpleItem')
        topic = item.findtext('{*}Topic','Event').split(':')[-1]
        classes = {i.get('Value','').lower() for i in data
                   if i.get('Name','').lower() in ('objecttype','class','objectclass','type')}
        if classes & {'human','person'}:
            topic = 'Human'
        elif classes & {'pet','cat','dog'}:
            topic = 'Pet'
        if not any(i.get('Value','').lower() in ('true','1','active','start') for i in data):
            continue
        try:
            stamp = datetime.fromisoformat(msg.attrib['UtcTime'].replace('Z','+00:00'))
        except (ValueError, KeyError):
            continue
        yield stamp.astimezone(ZONE), topic


class CameraPanel(QDialog):
    def __init__(self, parent, feed_type, owns_relay, playback=False):
        super().__init__(parent)
        section = 'SD playback' if playback else 'Camera controls'
        self.setWindowTitle('Front Door · '+section)
        self.recorder = None
        self.current_frame = None
        self.commands = queue.Queue()
        self.resize(1140, 730)
        self.url = parent.feed.url
        self.host = urlsplit(self.url).hostname
        self.login = (parent.user.text().strip(), parent.password.text())
        self.feed_type, self.owns = feed_type, owns_relay
        self.stop = threading.Event()
        self.messages = queue.Queue()
        self.clip = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        layout.addLayout(header)
        header.addWidget(label('Front Door','title'))
        header.addWidget(label('   '+section))
        header.addStretch()
        self.snapshot = QPushButton(icon('photo'),'Snapshot')
        self.record = QPushButton(icon('record'),'Record clip')
        self.record.setCheckable(True)
        self.record.setObjectName('record')
        self.snapshot.clicked.connect(self.capture)
        self.record.clicked.connect(self.toggle_record)
        for button in (self.snapshot,self.record):
            button.setVisible(playback)
            button.setEnabled(False)
            header.addWidget(button)
        self.rotate = rotation_button()
        self.rotate.setChecked(parent.rotate.isChecked())
        self.rotate.toggled.connect(parent.rotate.setChecked)
        header.addWidget(self.rotate)
        close = QPushButton('Done')
        close.clicked.connect(self.accept)
        header.addWidget(close)
        body = QHBoxLayout()
        body.setSpacing(16)
        layout.addLayout(body,1)
        main = QVBoxLayout()
        body.addLayout(main,1)
        self.video = label('Live preview','video')
        self.video.setAlignment(Qt.AlignCenter)
        self.video.setMinimumSize(340,220)
        self.video.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        main.addWidget(self.video, 1)
        self.info = label('Live preview')
        self.info.setWordWrap(True)
        main.addWidget(self.info)
        self.toast = label('','badge')
        self.toast.hide()
        main.addWidget(self.toast)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.toast.hide)
        self.player = QWidget()
        player = QVBoxLayout(self.player)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setAccessibleName('Recording position')
        self.seek.sliderReleased.connect(lambda: self.jump(self.seek.value()))
        self.seek.sliderMoved.connect(self.show_time)
        player.addWidget(self.seek)
        tools = QHBoxLayout()
        player.addLayout(tools)
        self.pause = QPushButton('Pause')
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self.pause_clip)
        tools.addWidget(self.pause)
        for delta in (-10,10,30):
            skip = QPushButton(f'{delta:+} s')
            skip.clicked.connect(lambda checked=False,d=delta: self.jump(self.seek.value()+d))
            tools.addWidget(skip)
        self.elapsed = label('')
        tools.addWidget(self.elapsed)
        self.speed = QComboBox()
        self.speed.addItems(['1×','2×','4×'])
        self.speed.currentIndexChanged.connect(self.rate_changed)
        tools.addWidget(self.speed)
        self.audio = QPushButton('Unmute')
        self.audio.setCheckable(True)
        self.audio.toggled.connect(self.audio_changed)
        tools.addWidget(self.audio)
        main.addWidget(self.player)
        self.player.hide()
        self.restore_sound = False
        sidebar,side = card()
        sidebar.setFixedWidth(324)
        body.addWidget(sidebar)
        outer = side
        control_box = QWidget()
        outer.addWidget(control_box)
        control_box.setVisible(not playback)
        side = QVBoxLayout(control_box)
        side.addWidget(label('Pan & tilt','section'))
        pad = QGridLayout()
        pad.setSpacing(4)
        side.addLayout(pad)
        pad.setAlignment(Qt.AlignCenter)
        center = label('●','hint')
        center.setAlignment(Qt.AlignCenter)
        pad.addWidget(center,1,1)
        self.moves = []
        for direction,x,y in [('Left',-1,0),('Up',0,1),('Down',0,-1),('Right',1,0)]:
            button = QPushButton(icon(direction.lower()),'')
            button.setObjectName('arrow')
            button.setFixedSize(44,44)
            button.setAccessibleName(direction)
            button.setToolTip('Move '+direction.lower())
            button.pressed.connect(lambda x=x,y=y: self.move(x,y))
            self.moves.append(button)
            pad.addWidget(button,1-y,1+x)
        self.ready = self.busy = False
        self.move_hint = label('')
        self.move_hint.setAlignment(Qt.AlignCenter)
        side.addWidget(self.move_hint)
        self.flip = QCheckBox('Camera flipped in DMSS')
        self.flip.setChecked(parent.settings.value('dmssFlip',True,type=bool))
        self.flip.toggled.connect(lambda on: parent.settings.setValue('dmssFlip',on))
        side.addWidget(self.flip)
        side.addStretch()
        self.enable_moves()
        side.addSpacing(6)
        playback_box = QWidget()
        outer.addWidget(playback_box,1)
        playback_box.setVisible(playback)
        side = QVBoxLayout(playback_box)
        side.addWidget(label('SD playback','section'))
        side.addWidget(label('Start time  ·  Sri Lanka'))
        self.date = QDateTimeEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat('dd MMM yyyy    HH:mm:ss')
        self.select(datetime.now(ZONE)-timedelta(minutes=5))
        side.addWidget(self.date)
        row = QHBoxLayout()
        side.addLayout(row)
        play = QPushButton('Play 5 min')
        play.setObjectName('primary')
        play.clicked.connect(self.play)
        row.addWidget(play)
        self.back = QPushButton('Go live')
        self.back.clicked.connect(self.live)
        self.back.setEnabled(False)
        row.addWidget(self.back)
        side.addSpacing(6)
        side.addWidget(label('Recent events','section'))
        self.state = label('Checking local controls…')
        self.state.setWordWrap(True)
        side.addWidget(self.state)
        self.list = QListWidget()
        self.list.setMinimumHeight(70)
        self.list.setIconSize(QSize(75,42))
        self.list.itemClicked.connect(self.review)
        self.shared = parent.events
        for i in range(self.shared.list.count()):
            self.list.addItem(self.shared.list.item(i).clone())
        self.shared.list.model().rowsInserted.connect(self.copy_event)
        side.addWidget(self.list,1)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.rendered = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(40 if playback else 20)
        self.finished.connect(self.shutdown)
        if self.host == '127.0.0.1':
            self.state.setText('Relay · SD playback experimental. Controls and alerts require home Wi-Fi.')
        elif not playback:
            self.move_hint.setText('Connecting to camera…')
            threading.Thread(target=self.monitor, daemon=True).start()

    def select(self, stamp):
        fmt = 'yyyy-MM-dd HH:mm:ss'
        self.date.setDateTime(QDateTime.fromString(stamp.strftime('%Y-%m-%d %H:%M:%S'),fmt))

    def enable_moves(self):
        self.move_hint.setText('Return to live to move' if self.clip else
                               'Moving…' if self.busy else 'Click an arrow to move' if self.ready
                               else 'Requires home Wi-Fi')
        for b in self.moves:
            b.setEnabled(self.ready and not self.busy and self.clip is None)

    def camera(self):
        if self.host != local_camera():
            raise ValueError
        c = Camera(self.host,*self.login)
        c.discover()
        return c

    def copy_event(self,parent,first,last):
        self.list.insertItem(0,self.shared.list.item(first).clone())
        if self.list.count()>100:
            self.list.takeItem(100)

    def monitor(self):
        try:
            c = self.camera()
            c.prepare_ptz()
            self.messages.put(('ready',True))
            while not self.stop.is_set():
                command = self.commands.get()
                if command is None or self.stop.is_set():
                    return
                try:
                    c.nudge(*command)
                    self.messages.put(('move','Live preview'))
                except Exception:
                    self.messages.put(('move','Camera movement failed. Reopen Controls to reconnect.'))
        except Exception:
            self.messages.put(('ready',False))

    def move(self,x,y):
        if not self.ready or self.clip or self.busy:
            return
        if self.rotate.isChecked() != self.flip.isChecked():
            x,y = -x,-y
        self.busy = True
        self.enable_moves()
        self.commands.put((x,y))

    def note(self,text):
        self.toast.setText(text)
        self.toast.show()
        self.toast_timer.start(3000)

    def capture(self):
        if self.current_frame is None:
            return
        try:
            path = destination('.png')
            if self.current_frame.save(str(path)):
                self.note('Snapshot saved in Movies / Home Camera')
                return
        except OSError:
            pass
        self.note('Snapshot could not be saved.')

    def toggle_record(self):
        if self.recorder:
            self.finish_recording()
        elif self.current_frame is not None:
            try:
                self.recorder = Recorder(destination('.mp4'))
                self.recorder.add(self.current_frame)
                self.recorder.start()
                self.record.setText('Stop recording')
                self.note('Recording playback · Video only')
            except OSError:
                self.record.setChecked(False)
                self.note('Unable to save recording.')

    def finish_recording(self):
        if self.recorder:
            job,self.recorder = self.recorder,None
            job.done.set()
            job.join()
            self.record.setChecked(False)
            self.record.setText('Record clip')
            self.note('Recording failed' if job.error else 'Clip saved in Movies / Home Camera')

    def clear_capture(self):
        self.finish_recording()
        self.current_frame = None
        self.snapshot.setEnabled(False)
        self.record.setEnabled(False)

    def review(self,item):
        self.select(datetime.fromtimestamp(item.data(Qt.UserRole),ZONE)-timedelta(seconds=5))
        self.play()

    def live(self):
        self.clear_capture()
        if self.clip:
            self.clip.stop.set()
        self.clip = None
        self.player.hide()
        if self.restore_sound and self.parent().feed:
            self.parent().sound.setChecked(True)
        self.restore_sound = False
        self.back.setEnabled(False)
        self.enable_moves()
        self.info.setText('Live preview')

    def play(self):
        start = self.date.dateTime().toPython().replace(tzinfo=ZONE)
        end = min(start+timedelta(minutes=5),datetime.now(ZONE))
        if start >= end:
            self.info.setText('Choose a time in the past.')
            return
        self.live()
        self.restore_sound = self.parent().sound.isChecked()
        self.parent().sound.setChecked(False)
        self.back.setEnabled(True)
        self.player.show()
        self.origin,self.end = start,end
        self.seek.setRange(0,max(1,int((end-start).total_seconds())))
        self.pause.setChecked(False)
        self.jump(0)

    def show_time(self,pos):
        def fmt(n):
            return f'{n//60:02}:{n%60:02}'
        self.elapsed.setText(fmt(pos)+' / '+fmt(self.seek.maximum()))

    def audio_changed(self,on):
        self.audio.setText('Mute' if on else 'Unmute')
        if self.clip:
            self.clip.listen = on and self.speed.currentIndex()==0 and not self.pause.isChecked()

    def rate_changed(self,index):
        self.audio.setEnabled(index==0)
        if self.clip:
            self.jump(self.seek.value())

    def pause_clip(self,paused):
        self.finish_recording()
        self.pause.setText('Resume' if paused else 'Pause')
        if self.clip:
            if paused:
                self.clip.stop.set()
            else:
                self.jump(self.seek.value())

    def jump(self,pos,catch_up=False):
        self.clear_capture()
        if self.clip:
            self.clip.stop.set()
        pos = max(0,min(pos,self.seek.maximum()-1))
        self.seek.setValue(pos)
        self.show_time(pos)
        start,end = self.origin+timedelta(seconds=pos),self.end
        speed = 2**self.speed.currentIndex()
        paused = self.pause.isChecked()
        if not catch_up:
            self.scan_start = time.monotonic()
            self.scan_origin = pos
        self.next_check = time.monotonic()+3
        clip = self.clip = self.feed_type(clip_url(self.url,start,end))
        clip.position = pos
        self.audio_changed(self.audio.isChecked())
        self.enable_moves()
        if not catch_up:
            self.video.setText('Opening SD recording…')
        else:
            clip.latest = self.scan_frame
            clip.status = 'Fast forward…'
        def worker():
            try:
                if self.host == '127.0.0.1':
                    if not self.owns(urlsplit(self.url).port):
                        raise ValueError
                elif local_camera() != self.host:
                    raise ValueError
                with av.open(clip.url,options={'rtsp_transport':'tcp'},timeout=(6,8)) as source:
                    first = None
                    for frame in video_frames(source,clip):
                        if first is None:
                            first,clock = frame.time or 0,time.monotonic()
                        elapsed = (frame.time or first)-first
                        if elapsed >= (end-start).total_seconds() or clip.stop.wait(max(0,clock+elapsed/speed-time.monotonic())):
                            break
                        clip.position = pos+int(elapsed)
                        clip.decoded = True
                        clip.display(frame)
                        if paused:
                            return
                        clip.status = 'SD playback · ' + (start+timedelta(seconds=elapsed)).strftime('%Y-%m-%d %H:%M:%S')
                clip.status = 'Playback ended' if clip.latest else 'No recording returned for this time.'
            except Exception:
                clip.status = 'SD playback unavailable. Check the time, connection and recording schedule.'
        threading.Thread(target=worker,daemon=True).start()

    def refresh(self):
        while not self.messages.empty():
            kind,value = self.messages.get_nowait()
            if kind == 'event':
                stamp,topic = value
                add_event(self.list,stamp,topic,self.parent().last)
            elif kind == 'ready':
                self.ready = value
            elif kind == 'move':
                self.busy = False
                self.info.setText(value)
            else:
                self.state.setText(value)
            self.enable_moves()
        if self.host!='127.0.0.1':
            self.state.setText(self.shared.state.text())
        feed = self.clip or self.parent().feed
        if self.clip:
            ended = feed.status.startswith(('Playback ended','SD playback unavailable','No recording'))
            can_record = not ended and not self.pause.isChecked() and self.speed.currentIndex()==0
            self.record.setEnabled(can_record and self.current_frame is not None)
            if ended or (self.recorder and self.recorder.done.is_set()):
                self.finish_recording()
            if getattr(feed,'finished_scan',False):
                self.info.setText('Playback ended')
                return
            # Some cameras pace archived RTSP at 1x. Resync to the desired
            # timestamp only if decoding has fallen behind the fast-forward clock.
            if (self.speed.currentIndex() and not self.pause.isChecked()
                    and not self.seek.isSliderDown() and getattr(feed,'decoded',False)
                    and time.monotonic() >= self.next_check and feed.status.startswith('SD playback')):
                target = self.scan_origin + int((time.monotonic()-self.scan_start)*(2**self.speed.currentIndex()))
                self.next_check = time.monotonic()+3
                if target >= self.seek.maximum():
                    feed.stop.set()
                    feed.position = self.seek.maximum()
                    feed.finished_scan = True
                    self.seek.setValue(self.seek.maximum())
                    self.show_time(self.seek.maximum())
                    self.info.setText('Playback ended')
                    return
                if target > feed.position+2:
                    self.scan_frame = feed.latest
                    self.jump(target,True)
                    return
            if not self.seek.isSliderDown():
                self.seek.setValue(feed.position)
                self.show_time(feed.position)
            detail = ' · Paused' if self.pause.isChecked() else ''
            if self.speed.currentIndex():
                detail += ' · Fast scan · Muted'
            elif feed.listen:
                detail += ' · Audio unavailable' if feed.audio_error or not feed.has_audio else ' · Audio on'
            self.info.setText(feed.status+detail)
        image = feed.latest if feed else None
        if image is not None:
            key = (image.cacheKey(), self.rotate.isChecked(), self.video.size())
            if self.rendered == key:
                return
            self.rendered = key
            oriented = self.parent().oriented(image)
            if self.clip and getattr(feed,'decoded',False):
                self.current_frame = oriented
                self.snapshot.setEnabled(True)
                if self.recorder:
                    self.recorder.add(oriented)
            transform = Qt.SmoothTransformation if self.clip else Qt.FastTransformation
            self.video.setPixmap(QPixmap.fromImage(oriented.scaled(self.video.size(),Qt.KeepAspectRatio,transform)))
        else:
            self.rendered = None
            self.video.setText('Waiting for video…' if feed and (not self.clip or feed.status.startswith('Connecting')) else 'No video')

    def shutdown(self,*args):
        self.stop.set()
        self.commands.put(None)
        self.timer.stop()
        self.live()
        self.login = self.url = None
