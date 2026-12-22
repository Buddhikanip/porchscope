import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
import time
from viewer import *
app=QApplication([])
w=Viewer()
if sys.platform != 'darwin':
    w.mode.addItems(['Relay','Auto'])
w.mode.setCurrentIndex(4)
w.show()
app.processEvents()

w.keychain=Mock()
w.password.setText('sample')
w.remember.setChecked(True)
with patch.object(AutoFeed,'start'), patch.object(AutoFeed,'is_alive',return_value=True), TemporaryDirectory() as tmp, patch('viewer.destination',side_effect=lambda ext:Path(tmp)/('test'+ext)):
    w.toggle()
    assert not w.keychain.called
    for i in range(8):
        frame=av.VideoFrame(322,180,'rgb24')
        for plane in frame.planes: plane.update(bytes([i*20])*plane.buffer_size)
        w.feed.display(frame)
        w.refresh()
        if i==0:
            w.snapshot.click()
            w.record.click()
            w.sound.click()
            assert w.feed.listen
        time.sleep(.05)
    w.keychain.return_value.set_password.assert_called_once()
    w.toggle()
    assert QImage(tmp+'/test.png').width()==322
    with av.open(tmp+'/test.mp4') as f:
        frames=list(f.decode(video=0))
        assert len(frames)>=5 and frames[-1].width==322
    w.keychain.return_value.get_password.return_value='sample'
    w.toggle()
    assert w.feed.login[1]=='sample'
    w.toggle()
    w.full.click()
    assert w.isFullScreen()
    w.full.click()
    assert not w.isFullScreen()
with patch('viewer.local_camera',side_effect=[None,'192.168.1.50']), patch('viewer.find_relay',return_value=34950), patch('viewer.owns_relay',return_value=True), patch.object(Feed,'run') as play:
    feed=AutoFeed('admin','sample',1)
    feed.stop.wait=Mock(side_effect=[False,True])
    feed.run()
    assert play.call_count==2 and feed.route=='Home Wi-Fi'
audio=av.AudioFrame(format='s16',layout='mono',samples=960)
audio.sample_rate=48000
source=Mock()
source.decode.return_value=[audio,frame]
feed.listen=True
with patch('sounddevice.RawOutputStream') as speaker:
    assert list(video_frames(source,feed))==[frame]
    speaker.return_value.write.assert_called_once()
    speaker.return_value.close.assert_called_once()
print('Capture, MP4, Keychain mock, fullscreen, route switching and audio mock passed')
