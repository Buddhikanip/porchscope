import json
from events import Events
from ui import STYLE, label, card, icon, rotation_button
from PySide6.QtCore import QSettings
from pathlib import Path
import re
import subprocess
import sys
import time
import ipaddress
import threading
from urllib.parse import quote, urlsplit

import av
from playback import Recorder, destination, find_relay, local_camera, video_frames
from PySide6.QtWidgets import QCheckBox
from PySide6.QtGui import QShortcut, QKeySequence
from dahua import library
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap, QIcon
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QComboBox, QSizePolicy)

av.logging.set_level(av.logging.PANIC)


def address(host, user, password, stream):
    ip = ipaddress.ip_address(host.strip())
    if ip.version == 6:
        zone = ip.scope_id
        if ip.is_link_local:
            if not zone or not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}', zone):
                raise ValueError
        elif zone or ip not in ipaddress.ip_network('fc00::/7'):
            raise ValueError
        ip = f'[{ip}]'
    elif not any(ip in ipaddress.ip_network(net) for net in
               ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12')):
        raise ValueError
    return (f"rtsp://{quote(user.strip(), safe='')}:{quote(password, safe='')}@"
            f"{ip}:554/cam/realmonitor?channel=1&subtype={stream}")


def relay_port(value):
    value = value.strip()
    if not re.fullmatch(r'[0-9]{1,5}', value) or not 1024 <= int(value) <= 65535:
        raise ValueError
    return int(value)


def owns_relay(port):
    try:
        listeners = subprocess.check_output(
            ['/usr/sbin/lsof', '-nP', f'-iTCP:{port}', '-sTCP:LISTEN', '-Fp'],
            text=True, timeout=3, stderr=subprocess.DEVNULL)
        pids = set(re.findall(r'^p([0-9]+)$', listeners, re.M))
        if len(pids) != 1:
            return False
        executable = subprocess.check_output(
            ['/bin/ps', '-p', pids.pop(), '-o', 'comm='], text=True,
            timeout=3, stderr=subprocess.DEVNULL).strip()
        return executable == '/Applications/SmartPSSLite.app/Contents/MacOS/SmartPSSLite'
    except (OSError, subprocess.SubprocessError):
        return False


class Feed(threading.Thread):
    relay = False

    def __init__(self, url):
        super().__init__(daemon=True)
        self.listen = self.has_audio = self.audio_error = False
        self.route = ''
        self.url = url
        self.stop = threading.Event()
        self.latest = None
        self.status = 'Connecting…'

    def display(self, frame):
        rgb = frame.reformat(format='rgb24')
        plane = rgb.planes[0]
        self.latest = QImage(bytes(plane), rgb.width, rgb.height,
                             plane.line_size, QImage.Format_RGB888).copy()
        self.status = f'Live  •  {rgb.width} × {rgb.height}'

    def run(self):
        low_delay = True
        while not self.stop.is_set():
            received = False
            options = {'rtsp_transport':'tcp'}
            if low_delay:
                options.update(analyzeduration='100000', probesize='65536', flags='low_delay')
            try:
                with av.open(self.url, options=options, timeout=(6, 6)) as camera:
                    for frame in video_frames(camera, self):
                        received = True
                        if self.stop.is_set():
                            return
                        self.display(frame)
            except Exception as error:
                if '401' in str(error) or 'unauthorized' in str(error).lower():
                    self.status = 'Access denied. Check the camera login.'
                    self.latest = None
                    return
            self.latest = None
            if low_delay and not received and not self.stop.is_set():
                low_delay = False
                self.status = 'Retrying with standard buffering…'
                continue
            if self.relay:
                self.status = 'Relay stopped. Open the globe again and check the new rtspport number.'
                return
            self.status = 'No video. Check the IP and RTSP settings. Retrying in 5 seconds…'
            if self.stop.wait(5):
                return
            self.status = 'Reconnecting…'


class RelayFeed(Feed):
    relay = True

    def __init__(self, port, user, password, stream):
        self.port = port
        super().__init__(f"rtsp://{quote(user.strip(), safe='')}:{quote(password, safe='')}@"
                         f"127.0.0.1:{port}/cam/realmonitor?channel=1&subtype={stream}")

    def run(self):
        if not owns_relay(self.port):
            self.status = 'No verified SmartPSS relay. Click the globe and enter the number after rtspport=.'
            return
        super().run()


class AutoFeed(Feed):
    relay = True

    def __init__(self, user, password, stream, relay_only=False):
        super().__init__(None)
        self.login = user, password, stream
        self.relay_only = relay_only

    def run(self):
        while not self.stop.is_set():
            self.status = 'Looking for Front Door…'
            host = None if self.relay_only else local_camera()
            port = None if host else find_relay(owns_relay)
            if self.stop.is_set():
                break
            if host:
                self.route = 'Home Wi-Fi'
                self.url = address(host, *self.login)
            elif port and owns_relay(port):
                self.route = f'Relay {port}'
                self.url = RelayFeed(port, *self.login).url
            else:
                self.status = 'No unique relay. Click the SmartPSS globe or enter the port manually. Retrying…'
                if self.stop.wait(6):
                    break
                continue
            self.status = f'Connecting via {self.route}…'
            super().run()
            if self.status.startswith('Access denied'):
                return
            self.status = 'Connection interrupted. Checking the network again…'
            if self.stop.wait(3): break


class CloudFeed(Feed):
    def run(self):
        options = {'protocol_whitelist': 'https,tls,tcp,crypto,file',
                   'tls_verify': '1'}
        if Path('/etc/ssl/cert.pem').is_file():
            options['ca_file'] = '/etc/ssl/cert.pem'
        try:
            with av.open(self.url, format='hls', options=options, timeout=(15, 15)) as camera:
                start = first = None
                for frame in video_frames(camera, self):
                    if self.stop.is_set():
                        return
                    if frame.time is not None:
                        if first is None or abs(frame.time - first - (time.monotonic() - start)) > 4:
                            first, start = frame.time, time.monotonic()
                        if self.stop.wait(max(0, start + frame.time - first - time.monotonic())):
                            return
                    self.display(frame)
            self.status = 'Cloud stream ended. Connect again with a current link.'
        except Exception:
            self.status = 'Could not play Cloud Live. Check the HTTPS HLS link, expiry and device access.'
        finally:
            self.url = None
            self.latest = None


def cloud_link(value):
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or parts.fragment or any(ch.isspace() for ch in value)
            or not parts.path.lower().endswith('.m3u8')):
        raise ValueError
    return value


def login_failure(header):
    match = re.fullmatch(rb'FAIL (-?[0-9]{1,10}) ([0-9A-F]{8})\n', header)
    if not match:
        return None
    number, code = match.groups()
    if number == b'9' and code == b'8000006B':
        return 'P2P connection failed (login 9, SDK 0x8000006B). Check standalone SDK access.'
    return f'Dahua P2P login failed (login {int(number)}, SDK 0x{code.decode("ascii")}).'


class RemoteFeed(Feed):
    def run(self):
        self.status = 'Connecting through Dahua P2P…'
        try:
            process = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name('dahua.py'))],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            self.status = 'Could not start the Dahua helper.'
            return
        self.deadline = time.monotonic() + 45

        def monitor():
            while process.poll() is None:
                if self.stop.wait(0.25) or time.monotonic() >= self.deadline:
                    process.kill()
                    return

        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
        failure = None
        try:
            with process.stdin:
                process.stdin.write((json.dumps(self.url) + '\n').encode())
            self.url = None
            header = process.stdout.readline(64)
            if header != b'OK\n':
                failure = login_failure(header)
                if failure:
                    self.status = failure
                return
            self.status = 'P2P login succeeded. Waiting for video…'
            with av.open(process.stdout, format='dhav',
                         options={'analyzeduration': '1000000', 'probesize': '524288'}) as camera:
                for frame in video_frames(camera, self):
                    if self.stop.is_set():
                        break
                    self.deadline = time.monotonic() + 20
                    self.display(frame)
        except (OSError, ValueError, IndexError, av.error.FFmpegError):
            pass
        finally:
            self.latest = None
            try:
                process.wait(timeout=2 if failure else 0.4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()
            self.status = failure or {
                10: 'Dahua SDK unavailable. Check the standalone SDK installation.',
                11: 'Camera login rejected. Check the device credentials before retrying.',
                12: 'P2P login failed. Check the serial number, camera connectivity and SDK access.',
                13: 'P2P login succeeded but video could not start. Try the other stream.'
            }.get(process.returncode, 'P2P video stopped or timed out. Disconnect to try again.')


class Viewer(QWidget):
    def __init__(self):
        super().__init__()
        self.feed = None
        self.setWindowTitle('PorchScope  ·  Dahua H5B')
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "docs" / "icon.svg")))
        self.recorder = None
        self.saved = False
        self.resize(1180, 740)
        self.setObjectName('viewer')
        self.setStyleSheet(STYLE)
        self.settings = QSettings('Home Camera', 'Front Door')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,20,22,18)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(label('PorchScope','title'))
        header.addSpacing(8)
        header.addWidget(label('Front Door   /   Dahua H5B'))
        header.addStretch()
        self.badge = label('Offline','badge')
        self.quality = QComboBox()
        self.quality.addItems(['High · 5 MP','Low · 360p'])
        self.quality.hide()
        self.quality.activated.connect(self.change_quality)
        header.addWidget(self.quality)
        self.events_button = QPushButton('Events')
        self.events_button.setCheckable(True)
        self.events_button.setEnabled(False)
        header.addWidget(self.events_button)
        header.addWidget(self.badge)
        layout.addLayout(header)
        body = QHBoxLayout()
        body.setSpacing(16)
        layout.addLayout(body,1)
        self.setup,row = card()
        self.setup.setFixedWidth(310)
        body.addWidget(self.setup)
        row.addWidget(label('Connection','section'))
        self.mode = QComboBox()
        self.mode.addItems(['Home network · RTSP', 'Remote · Dahua P2P (experimental)', 'Remote · DoLynk Cloud Live (HLS)'])
        if sys.platform == 'darwin':
            self.mode.addItem('Temporary · SmartPSS relay')
            self.mode.addItem('Auto · Home or SmartPSS relay')
        row.addWidget(self.mode)
        self.mode.view().setRowHidden(1, not library().is_file())
        self.host = QLineEdit()
        self.host.setPlaceholderText('Camera IP · 192.168.1.20')
        self.user = QLineEdit('admin')
        self.user.setPlaceholderText('Username')
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText('Camera password')
        self.stream = QComboBox()
        self.stream.addItems(['Main · up to 5 MP', 'Sub · 640 × 360'])
        self.fields = [self.host, self.user, self.password, self.stream]
        self.labels = []
        for name,field in zip(['Camera IP','Username','Password','Video quality'],self.fields):
            caption = label(name)
            self.labels.append(caption)
            row.addWidget(caption)
            row.addWidget(field)
        self.fields.append(self.mode)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.button = QPushButton('Connect')
        self.button.setObjectName('primary')
        self.disconnect = QPushButton('Disconnect')
        self.disconnect.clicked.connect(self.toggle)
        self.disconnect.hide()
        header.addWidget(self.disconnect)
        self.button.clicked.connect(self.toggle)
        self.password.returnPressed.connect(self.toggle)
        self.remember = QCheckBox('Remember Front Door login in Keychain')
        self.forget = QPushButton('Forget login')
        self.forget.clicked.connect(self.forget_login)
        for widget in (self.remember, self.forget):
            widget.hide()
        self.forget.setObjectName('link')
        row.addWidget(self.remember)
        row.addWidget(self.button)
        row.addWidget(self.forget)
        row.addStretch()
        self.screen = QLabel('Enter your camera’s local IP and device login above.')
        self.screen.setAlignment(Qt.AlignCenter)
        self.screen.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.screen.setMinimumSize(400, 240)
        self.screen.setObjectName('video')
        self.screen.setWordWrap(True)
        body.addWidget(self.screen,1)
        self.events = Events(self)
        body.addWidget(self.events.frame)
        self.events_button.toggled.connect(self.events.frame.setVisible)
        self.events.list.itemClicked.connect(self.open_event)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.rotate = rotation_button()
        self.rotate.setChecked(self.settings.value('rotate180',False,type=bool))
        self.rotate.toggled.connect(self.rotate_view)
        self.source_image = None
        self.sound = QPushButton('Unmute')
        self.sound.setCheckable(True)
        self.sound.toggled.connect(self.audio)
        self.snapshot = QPushButton('Snapshot')
        self.snapshot.clicked.connect(self.capture)
        self.record = QPushButton('Record')
        self.record.clicked.connect(self.recording)
        self.full = QPushButton('Full screen')
        self.full.clicked.connect(self.fullscreen)
        self.camera_button = QPushButton('Controls')
        self.camera_button.clicked.connect(self.camera_panel)
        self.actions = [self.sound, self.snapshot, self.record, self.camera_button]
        self.playback_button = QPushButton('Playback')
        self.playback_button.clicked.connect(lambda: self.camera_panel(playback=True))
        self.actions.append(self.playback_button)
        self.record.setObjectName('record')
        for button,name in [(self.camera_button,'camera'),(self.sound,'sound'),
                            (self.snapshot,'photo'),(self.record,'record'),(self.full,'full')]:
            button.setIcon(icon(name))
        controls.addWidget(self.camera_button)
        controls.addWidget(self.playback_button)
        controls.addStretch()
        for button in (self.sound,self.snapshot,self.record,self.rotate,self.full):
            controls.addWidget(button)
        for b in self.actions:
            b.setEnabled(False)
        self.record.setCheckable(True)
        self.notice_timer = QTimer(self)
        self.notice_timer.setSingleShot(True)
        self.notice = QLabel(self)
        self.notice_timer.timeout.connect(self.notice.hide)
        self.notice.setStyleSheet('background:#183c39;color:#afffe9;padding:12px;border-radius:9px')
        self.notice.hide()

        self.status = label('Connect to start watching.')
        self.status.setWordWrap(True)
        self.notice.setWordWrap(True)
        self.screen.mouseDoubleClickEvent = lambda event: self.fullscreen()
        self.escape = QShortcut(QKeySequence('Esc'), self)
        self.escape.activated.connect(lambda: self.isFullScreen() and self.fullscreen())
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(40)
        self.last = None

    def rotate_view(self, enabled):
        self.settings.setValue('rotate180', enabled)
        self.source_image = None
        self.refresh()

    def oriented(self, image):
        return image.mirrored(True, True) if self.rotate.isChecked() else image

    def change_quality(self,index):
        if not self.feed or index == self.stream.currentIndex():
            return
        password = self.password.text()
        sound = self.sound.isChecked()
        self.switching_quality = True
        self.toggle()
        self.switching_quality = False
        self.stream.setCurrentIndex(index)
        self.password.setText(password)
        self.toggle()
        self.sound.setChecked(sound)

    def open_event(self,item):
        if self.feed and self.last is not None:
            self.camera_panel(event=item)

    def camera_panel(self,checked=False,event=None,playback=False):
        from camera_panel import CameraPanel
        panel = CameraPanel(self, Feed, owns_relay, playback=playback or event is not None)
        if event is not None:
            panel.review(event)
        self.preview_open = True
        panel.exec()
        self.preview_open = False
        self.source_image = None
        panel.deleteLater()

    def note(self, text):
        self.notice.setText(text)
        self.notice.adjustSize()
        self.notice.move(max(8,(self.width()-self.notice.width())//2),max(8,self.height()-self.notice.height()-115))
        self.notice.show()
        self.notice.raise_()
        self.notice_timer.start(3000)

    def fullscreen(self):
        full = not self.isFullScreen()
        self.showFullScreen() if full else self.showNormal()
        self.full.setText('Exit full screen' if full else 'Full screen')
        self.source_image = None

    def audio(self, enabled):
        if self.feed:
            self.feed.listen = enabled
        self.sound.setText('Mute' if enabled else 'Unmute')

    def capture(self):
        if self.last is None:
            return
        try:
            path = destination('.png')
            if self.last.save(str(path)):
                self.note(f'Snapshot saved · {path}')
                return
        except OSError:
            pass
        self.note('Unable to save snapshot. Check Movies folder permissions.')

    def recording(self):
        if self.recorder:
            self.finish_recording()
        elif self.last is not None:
            try:
                self.recorder = Recorder(destination('.mp4'))
                self.recorder.add(self.last)
                self.recorder.start()
                self.record.setText('Stop recording')
                self.note('●  Recording video only')
            except OSError:
                self.record.setChecked(False)
                self.note('Unable to create recording in Movies.')

    def finish_recording(self):
        if self.recorder:
            job, self.recorder = self.recorder, None
            job.done.set()
            job.join()
            self.record.setChecked(False)
            self.record.setText('Record')
            self.note('Recording failed. Check disk space.' if job.error else f'Video saved · {job.path}')

    def keychain(self):
        from keyring.backends.macOS import Keyring
        return Keyring()

    def forget_login(self):
        try:
            self.keychain().delete_password('Home Camera · Front Door', self.user.text().strip())
            self.password.clear()
            self.remember.setChecked(False)
            self.note('Login removed from Keychain.')
        except Exception:
            self.note('No login found or Keychain access denied.')

    def change_mode(self, remote):
        self.notice.hide()
        self.labels[0].setText(['Camera IP','Serial number','Cloud link','Relay port','Automatic'][remote])
        self.labels[0].setVisible(remote != 4)
        for caption in self.labels[1:]:
            caption.setVisible(remote != 2)
        self.host.setVisible(remote != 4)
        self.remember.setVisible(remote == 4)
        self.forget.setVisible(remote == 4)
        self.host.setEchoMode(QLineEdit.PasswordEchoOnEdit if remote else QLineEdit.Normal)
        self.host.clear()
        self.password.clear()
        for field in (self.user, self.password, self.stream):
            field.setVisible(remote != 2)
        if remote == 4:
            self.stream.setCurrentIndex(0)
            self.screen.setText('Front Door   ·   Home Wi-Fi first, then the verified SmartPSS relay')
            self.status.setText('Enter your login or leave the password blank to use Keychain.')
            return
        if remote == 3:
            self.host.setEchoMode(QLineEdit.Normal)
            self.host.setPlaceholderText('Port · auto if empty')
            self.stream.setCurrentIndex(1)
            self.screen.setText('Keep SmartPSS Lite open. Leave the port blank to detect it automatically.')
            self.status.setText('Temporary relay on this Mac · Use a trusted network.')
            return
        if remote == 2:
            self.host.setEchoMode(QLineEdit.Password)
            self.host.setPlaceholderText('Paste the HTTPS HLS link from Cloud Live')
            self.screen.setText('Use the private .m3u8 playback link from DoLynk Cloud Live.')
            self.status.setText('Links may expire. The viewer does not save them.')
            return
        self.stream.setCurrentIndex(remote)
        self.host.setPlaceholderText('Camera serial number' if remote else 'Camera IP · 192.168.1.20')
        self.screen.setText('Use the camera serial number and device password, not your DMSS account.'
                            if remote else 'Enter your camera’s local IP and device login above.')
        self.status.setText('Remote mode uses Dahua’s service via the installed SDK.'
                            if remote else 'Disconnected')

    def toggle(self):
        if self.feed:
            self.finish_recording()
            self.sound.setChecked(False)
            for b in self.actions:
                b.setEnabled(False)
            self.feed.stop.set()
            if isinstance(self.feed, CloudFeed):
                self.host.clear()
            self.feed = None
            self.password.clear()
            self.last = None
            self.screen.setText('Disconnected')
            self.status.setText('Disconnected')
        else:
            self.notice.hide()
            self.saved = False
            auto = self.mode.currentIndex() == 4
            if auto and not self.password.text() and self.user.text().strip():
                try:
                    secret = self.keychain().get_password('Home Camera · Front Door', self.user.text().strip())
                    if secret:
                        self.password.setText(secret)
                        self.saved = True
                except Exception:
                    self.note('Keychain unavailable. Enter the device password manually.')
            if self.mode.currentIndex() == 2:
                try:
                    self.feed = CloudFeed(cloud_link(self.host.text()))
                except ValueError:
                    self.status.setText('Enter an HTTPS .m3u8 playback link from DoLynk.')
                    return
            elif not self.user.text().strip() or not self.password.text():
                self.status.setText('Enter the camera username and password.')
                return
            elif auto or (self.mode.currentIndex() == 3 and not self.host.text().strip()):
                self.feed = AutoFeed(self.user.text(), self.password.text(),
                                     self.stream.currentIndex(), relay_only=not auto)
            elif self.mode.currentIndex() == 3:
                try:
                    self.feed = RelayFeed(relay_port(self.host.text()), self.user.text(),
                                          self.password.text(), self.stream.currentIndex())
                except ValueError:
                    self.status.setText('Enter only the port number after rtspport=.')
                    return
            elif self.mode.currentIndex() == 1:
                serial = self.host.text().strip()
                if not re.fullmatch('[a-zA-Z0-9]{8,32}', serial):
                    self.status.setText('Enter the camera serial number from its label or DMSS.')
                    return
                self.feed = RemoteFeed([serial, self.user.text().strip(),
                                        self.password.text(), self.stream.currentIndex()])
            else:
                try:
                    url = address(self.host.text(), self.user.text(),
                                  self.password.text(), self.stream.currentIndex())
                except ValueError:
                    self.status.setText('Use a private IP, or a link-local IPv6 address with its interface, such as fe80::1%en0.')
                    return
                self.feed = Feed(url)
            self.feed.start()
        for field in self.fields + [self.remember, self.forget]:
            field.setEnabled(self.feed is None)
        self.quality.setCurrentIndex(self.stream.currentIndex())
        self.quality.setVisible(self.feed is not None and self.mode.currentIndex() in (0,3,4))
        if self.feed is None and not getattr(self,'switching_quality',False):
            self.events.reset()
            self.events_button.setChecked(False)
        self.events_button.setEnabled(self.feed is not None)
        self.setup.setVisible(self.feed is None)
        self.disconnect.setVisible(self.feed is not None)
        self.badge.setText('Connecting…' if self.feed else 'Offline')
        self.source_image = None

    def refresh(self):
        if not self.feed:
            return
        if isinstance(self.feed, (RemoteFeed, CloudFeed, RelayFeed, AutoFeed)) and not self.feed.is_alive():
            message = self.feed.status
            self.toggle()
            self.status.setText(message)
            self.screen.setText('Remote session ended. Check the message below.')
            return
        suffix = '  ·  ' + self.feed.route if self.feed.route else ''
        if self.feed.listen:
            suffix += '  ·  Audio unavailable' if self.feed.audio_error else ('  ·  Audio on' if self.feed.has_audio else '  ·  Waiting for audio')
        self.status.setText(self.feed.status + suffix)
        image = self.feed.latest
        if image is None:
            self.finish_recording()
            self.last = self.source_image = None
            for b in self.actions:
                b.setEnabled(False)
            self.badge.setText('Waiting')
            self.screen.setText('Waiting for video…')
            return
        self.badge.setText(f'●  Live   {image.width()} × {image.height()}')
        self.quality.setEnabled(self.recorder is None)
        if self.mode.currentIndex() in (0,3,4):
            self.events.update(self.feed)
        if image is not self.source_image or self.last is None:
            self.source_image = image
            self.last = image = self.oriented(image)
            for b in self.actions:
                b.setEnabled(True)
            self.playback_button.setEnabled(self.mode.currentIndex() in (0,3,4))
            self.camera_button.setEnabled(self.mode.currentIndex() == 0 or self.feed.route == 'Home Wi-Fi')
            if self.mode.currentIndex() == 4 and self.remember.isChecked() and not self.saved:
                self.saved = True
                try:
                    self.keychain().set_password('Home Camera · Front Door', self.user.text().strip(), self.password.text())
                    self.note('Camera login saved in Keychain.')
                except Exception:
                    self.note('Keychain could not save this login.')
            if self.recorder:
                self.recorder.add(image)
                if self.recorder.done.is_set():
                    self.finish_recording()
        if getattr(self,'preview_open',False):
            return
        key = (self.last.cacheKey(),self.screen.size())
        if key != getattr(self,'preview_key',None):
            self.preview_key = key
            self.screen.setPixmap(QPixmap.fromImage(self.last).scaled(
                self.screen.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def closeEvent(self, event):
        self.events.stop.set()
        self.finish_recording()
        if self.feed:
            self.feed.stop.set()
            if isinstance(self.feed, RemoteFeed):
                self.feed.join(timeout=1)
        event.accept()


if __name__ == '__main__':
    app = QApplication([])
    window = Viewer()
    if sys.platform == 'darwin' and len(sys.argv) == 3 and sys.argv[1] == '--relay':
        window.mode.setCurrentIndex(3)
        window.host.setText(str(relay_port(sys.argv[2])))
        window.password.setFocus()
    elif sys.platform == 'darwin' and Path(__file__).with_name('frontdoor.local').is_file():
        window.mode.setCurrentIndex(4)
        window.password.setFocus()
    window.show()
    app.exec()
