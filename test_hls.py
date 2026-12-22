import tempfile, ssl, threading, subprocess, functools
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from unittest.mock import patch
from viewer import av, CloudFeed

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    cert, key = str(root/'test.pem'), str(root/'key.pem')
    config=root/'tls.cnf'
    config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\n[dn]\n[ext]\nsubjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:TRUE\n')
    subprocess.run(['openssl','req','-config',str(config),'-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-keyout',key,'-out',cert],check=True,stderr=subprocess.DEVNULL)
    with av.open(str(root/'live.m3u8'),'w',format='hls') as file:
        stream = file.add_stream('libx264',rate=10)
        stream.width,stream.height = 160,96
        for i in range(10):
            frame=av.VideoFrame(160,96,'yuv420p')
            for plane in frame.planes:
                plane.update(bytes(plane.buffer_size))
            file.mux(stream.encode(frame))
        file.mux(stream.encode())
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(SimpleHTTPRequestHandler,directory=tmp))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert,key)
    server.socket=ctx.wrap_socket(server.socket,server_side=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    feed=CloudFeed(f'https://localhost:{server.server_port}/live.m3u8')
    real=av.open
    av.logging.set_level(av.logging.DEBUG)
    def fixture(*args, **kwargs):
        kwargs['options']['ca_file']=cert
        try: return real(*args,**kwargs)
        except Exception as e: print(e); raise
    with patch('viewer.av.open',fixture), patch.object(feed,'display',wraps=feed.display) as display:
        feed.run()
        print(feed.status,display.call_count)
        assert display.call_count == 10
    server.shutdown()
    server.server_close()
