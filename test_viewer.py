import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from unittest.mock import patch
from viewer import QApplication, Viewer, Feed, address, av

assert '%40' in address('192.168.1.2','admin','a@b',0)
app = QApplication([])
window = Viewer()
window.show()
window.password.setText('test')
window.host.setText('8.8.8.8')
window.toggle()
assert window.feed is None
window.host.setText('192.168.1.2')
with patch.object(Feed, 'start'):
    window.toggle()
with patch('viewer.av.open') as source:
    def frames():
        yield av.VideoFrame(320, 180, 'yuv420p')
        window.refresh()
        assert window.screen.pixmap().width() > 0
        assert 'Live' in window.status.text()
        window.feed.stop.set()
    source.return_value.__enter__.return_value.decode.return_value = frames()
    window.feed.stop.wait = lambda seconds: True
    window.feed.run()
    assert window.feed.stop.is_set()
window.toggle()
assert not window.password.text() and window.feed is None
window.close()
print('Passed')

from unittest.mock import Mock
import ctypes
import dahua
from viewer import RemoteFeed

window.mode.setCurrentIndex(1)
assert window.stream.currentIndex() == 1
window.password.setText('sample')
window.host.setText('192.168.1.20')
window.toggle()
assert window.feed is None
window.host.setText('TEST12345678')
with patch.object(RemoteFeed, 'start'):
    window.toggle()
assert isinstance(window.feed, RemoteFeed)
request = window.feed.url
window.toggle()
assert not window.password.text()
sdk = Mock()
sdk.CLIENT_LoginEx2.return_value = 0
from io import BytesIO
from viewer import login_failure
sdk.CLIENT_GetLastError.return_value = 0x80000007
result = BytesIO()
assert dahua.stream(sdk, request, result) == 12
assert login_failure(result.getvalue()) == 'Dahua P2P login failed (login 0, SDK 0x80000007).'
assert login_failure(b'FAIL secret 00000000\n') is None
sdk.CLIENT_RealPlayEx.assert_not_called()
sdk.CLIENT_LoginEx2.return_value = 42
sdk.CLIENT_RealPlayEx.return_value = 21
def register(handle, callback, context, flags):
    data = ctypes.create_string_buffer(b'DHAV')
    callback(handle, 0, data, 4, 0, None)
    return True
sdk.CLIENT_SetRealDataCallBackEx.side_effect = register
out = Mock()
out.flush.side_effect = [None, BrokenPipeError()]
assert dahua.stream(sdk, request, out) == 0
out.write.assert_called_with(b'DHAV')
assert out.write.call_args_list[0].args == (b'OK\n',)
sdk.CLIENT_RealPlayEx.assert_called_once_with(42, 0, None, 4)
sdk.CLIENT_StopRealPlayEx.assert_called_once_with(21)
sdk.CLIENT_Logout.assert_called_once_with(42)
print('Remote controls and simulated SDK passed')
failure = login_failure(b'FAIL 9 8000006B\n')
assert 'connection failed' in failure
window.password.setText('sample')
with patch.object(RemoteFeed, 'start'):
    window.toggle()
window.feed.status = failure
window.refresh()
assert window.feed is None and window.button.text() == 'Connect'
assert window.status.text() == failure and not window.password.text()
assert 'Waiting' not in window.screen.text()
window.mode.setCurrentIndex(0)
assert window.mode.view().isRowHidden(1) == (not dahua.library().is_file())
assert dahua.library().parent.name == 'sdk'
for i in (0, 1):
    assert address('fe80::abcd%en0','admin','test',i).endswith(
        f'@[fe80::abcd%en0]:554/cam/realmonitor?channel=1&subtype={i}')
for invalid in ('fe80::1', 'fe80::1%en0@other', '2001:db8::1', '::1'):
    try:
        address(invalid,'admin','test',0)
    except ValueError:
        continue
    raise AssertionError(invalid)
print('Connection error recovery passed')
from viewer import CloudFeed
window.mode.setCurrentIndex(2)
assert window.password.isHidden()
window.host.setText('http://example.org/live.m3u8')
window.toggle()
assert not window.feed
window.host.setText('https://example.org/live.m3u8?token=test')
with patch.object(CloudFeed, 'start'):
    window.toggle()
assert isinstance(window.feed, CloudFeed)
with patch('viewer.av.open') as source:
    source.return_value.__enter__.return_value.decode.return_value = [av.VideoFrame(160,90,'yuv420p')]
    with patch.object(window.feed, 'display', wraps=window.feed.display) as display:
        window.feed.run()
        display.assert_called_once()
    assert source.call_args.kwargs['options']['tls_verify'] == '1'
window.refresh()
assert not window.host.text() and not window.feed
print('Cloud Live controls passed')

from viewer import RelayFeed, relay_port
for bad in ('0', '65536', '80', '1@host', '127.0.0.1:554'):
    try:
        relay_port(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
relay = RelayFeed(51667, 'admin', 'a@b', 1)
assert relay.url == 'rtsp://admin:a%40b@127.0.0.1:51667/cam/realmonitor?channel=1&subtype=1'
with patch('viewer.owns_relay', return_value=False), patch('viewer.av.open') as source:
    relay.run()
    source.assert_not_called()
with patch('viewer.owns_relay', return_value=True), patch('viewer.av.open', side_effect=OSError('401')) as source:
    relay.run()
    source.assert_called_once()
    assert 'Access denied' in relay.status
print('Relay checks passed')
