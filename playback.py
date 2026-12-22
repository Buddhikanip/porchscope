import ipaddress
import sys
import queue
import re
import socket
import subprocess
import threading
import time
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import av


def rtsp_ready(host, port):
    try:
        with socket.create_connection((host, port), 1.5) as sock:
            sock.settimeout(6 if host == '127.0.0.1' else 3)
            sock.sendall((f'OPTIONS rtsp://{host}:{port}/cam/realmonitor?channel=1&subtype=1 '
                          'RTSP/1.0\r\nCSeq: 1\r\n\r\n').encode())
            return sock.recv(128).startswith((b'RTSP/1.0 401', b'RTSP/1.0 200'))
    except OSError:
        return False


def local_camera():
    try:
        host, expected = Path(__file__).with_name('frontdoor.local').read_text().split()
        ip = ipaddress.IPv4Address(host)
        if not any(ip in ipaddress.ip_network(net) for net in
                   ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
            return None
        if not rtsp_ready(host,554):
            return None
        command = ['arp.exe','-a',host] if sys.platform=='win32' else ['/usr/sbin/arp','-n',host]
        rows = subprocess.check_output(command,text=True,timeout=2)
        def normalize(mac):
            if not re.fullmatch(r'(?:[0-9a-fA-F]{1,2}[:-]){5}[0-9a-fA-F]{1,2}',mac):
                raise ValueError
            return bytes(int(part,16) for part in re.split('[:-]',mac))
        for line in rows.splitlines():
            fields = line.replace('(',' ').replace(')',' ').split()
            if host in fields:
                index = fields.index(host)+1
                if fields[index:index+1]==['at']:
                    index += 1
                if index<len(fields) and normalize(fields[index])==normalize(expected):
                    return host
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def find_relay(owns):
    try:
        rows = subprocess.check_output(
            ['/usr/sbin/lsof', '-nP', '-c', 'SmartPSSLite', '-a', '-iTCP',
             '-sTCP:LISTEN', '-Fn'], text=True, timeout=3, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    ports = set(map(int, re.findall(r'^n(?:\*|127\.0\.0\.1):(\d+)$', rows, re.M)))
    if len(ports) > 5:
        return None
    valid = [p for p in ports if p >= 1024 and owns(p) and rtsp_ready('127.0.0.1', p)]
    return valid[0] if len(valid) == 1 else None


def destination(suffix):
    directory = Path.home() / 'Movies' / 'Home Camera'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory / (datetime.now().strftime('Front Door %Y-%m-%d %H-%M-%S-%f') + suffix)


class Recorder(threading.Thread):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.frames = queue.Queue(4)
        self.done = threading.Event()
        self.error = False

    def add(self, image):
        if self.done.is_set():
            return
        try:
            self.frames.put_nowait((time.monotonic(), image))
        except queue.Full:
            pass

    def run(self):
        try:
            with av.open(str(self.path), 'w') as output:
                stream = None
                last = -1
                while not self.done.is_set() or not self.frames.empty():
                    try:
                        stamp, image = self.frames.get(timeout=.1)
                    except queue.Empty:
                        continue
                    if stream is None:
                        start = stamp
                        stream = output.add_stream('libx264', rate=25)
                        stream.width, stream.height = image.width() & ~1, image.height() & ~1
                        stream.pix_fmt = 'yuv420p'
                        stream.options = {'preset': 'ultrafast', 'crf': '21'}
                    pts = round((stamp - start) * 25)
                    if pts <= last:
                        continue
                    last = pts
                    frame = av.VideoFrame(image.width(), image.height(), 'rgb24')
                    plane = frame.planes[0]
                    src, dst = image.constBits(), memoryview(plane)
                    for y in range(image.height()):
                        a, b = y * image.bytesPerLine(), y * plane.line_size
                        dst[b:b+image.width()*3] = src[a:a+image.width()*3]
                    frame = frame.reformat(stream.width, stream.height, 'yuv420p')
                    frame.pts, frame.time_base = pts, Fraction(1, 25)
                    output.mux(stream.encode(frame))
                if stream is not None:
                    output.mux(stream.encode())
        except Exception:
            self.error = True
        finally:
            self.done.set()


def video_frames(camera, feed):
    speaker = None
    resampler = av.AudioResampler(format='s16', layout='mono', rate=48000)
    try:
        for frame in camera.decode():
            if feed.stop.is_set():
                break
            if isinstance(frame, av.VideoFrame):
                yield frame
            elif isinstance(frame, av.AudioFrame):
                feed.has_audio = True
                if feed.listen and not feed.audio_error:
                    try:
                        if speaker is None:
                            import sounddevice
                            speaker = sounddevice.RawOutputStream(samplerate=48000, channels=1,
                                                                  dtype='int16', latency='low')
                            speaker.start()
                        for pcm in resampler.resample(frame):
                            speaker.write(bytes(pcm.planes[0])[:pcm.samples*2])
                    except Exception:
                        feed.audio_error = True
    finally:
        if speaker is not None:
            speaker.abort()
            speaker.close()
