from unittest.mock import patch
from playback import local_camera
from viewer import Feed

with patch('playback.Path.read_text',return_value='10.1.0.10 02:00:00:00:00:01'), patch('playback.rtsp_ready',return_value=True), patch('playback.subprocess.check_output') as arp:
    for row in ['? (10.1.0.10) at 2:0:0:0:0:1 on en0', '10.1.0.10 02-00-00-00-00-01 dynamic']:
        arp.return_value=row
        assert local_camera()=='10.1.0.10'
    arp.return_value='10.1.0.10 02-00-00-00-00-02 dynamic'
    assert local_camera() is None

feed=Feed('rtsp://localhost/test')
feed.relay=True
with patch('viewer.av.open',side_effect=OSError('No video')) as op:
    feed.run()
    assert op.call_count==2
    assert op.call_args_list[0].kwargs['options']['flags']=='low_delay'
    assert op.call_args_list[1].kwargs['options']=={'rtsp_transport':'tcp'}
print('Network configuration and buffering fallback passed')
