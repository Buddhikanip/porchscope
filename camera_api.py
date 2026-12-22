import requests
from requests.auth import HTTPDigestAuth
from xml.etree import ElementTree as ET
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

class Camera:
    def __init__(self, host, username, password):
        self.host = host
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.auth = HTTPDigestAuth(username, password)
        self.services = {'Device': f'http://{host}/onvif/device_service'}

    def call(self, service, body, headers=''):
        url = self.services[service]
        if urlsplit(url).netloc not in (self.host, self.host + ':80') or not url.startswith('http://'):
            raise ValueError('Unexpected endpoint')
        xml = f'''<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
 xmlns:tt="http://www.onvif.org/ver10/schema" xmlns:a="http://www.w3.org/2005/08/addressing"
 xmlns:w="http://docs.oasis-open.org/wsn/b-2">
 <s:Header>{headers}</s:Header><s:Body>{body}</s:Body></s:Envelope>'''
        r=self.session.post(url,data=xml.encode(),headers={'Content-Type':'application/soap+xml; charset=utf-8'},timeout=(3,8),allow_redirects=False)
        r.raise_for_status()
        result=ET.fromstring(r.content)
        if result.find('.//{*}Fault') is not None:
            raise ValueError('Camera rejected operation')
        return result

    def discover(self):
        root=self.call('Device','<GetCapabilities xmlns="http://www.onvif.org/ver10/device/wsdl"><Category>All</Category></GetCapabilities>')
        for name in ('Media','PTZ','Events'):
            url=root.findtext('.//{*}'+name+'/{*}XAddr')
            if url:self.services[name]=url
        return root

    def prepare_ptz(self):
        profiles = self.call('Media','<GetProfiles xmlns="http://www.onvif.org/ver10/media/wsdl"/>')
        token = next(p.attrib['token'] for p in profiles.findall('.//{*}Profiles')
                     if p.find('{*}PTZConfiguration') is not None)
        self.ptz_token = token

    def nudge(self, x, y):
        if not hasattr(self,'ptz_token'):
            self.prepare_ptz()
        token = self.ptz_token
        self.call('PTZ', f'''<RelativeMove xmlns="http://www.onvif.org/ver20/ptz/wsdl">
          <ProfileToken>{escape(token)}</ProfileToken>
          <Translation><tt:PanTilt x="{x * .04}" y="{y * .04}"/></Translation>
          </RelativeMove>''')

    def event_call(self, service, action, body):
        from uuid import uuid4
        return self.call(service, body, f'<a:Action>{action}</a:Action>'
                         f'<a:MessageID>urn:uuid:{uuid4()}</a:MessageID>'
                         f'<a:To>{escape(self.services[service])}</a:To>')

    def events(self, stop):
        ns = 'http://www.onvif.org/ver10/events/wsdl'
        while not stop.is_set():
            result = self.event_call('Events', ns+'/EventPortType/CreatePullPointSubscriptionRequest',
                f'<CreatePullPointSubscription xmlns="{ns}"><InitialTerminationTime>PT60S</InitialTerminationTime></CreatePullPointSubscription>')
            self.services['Pull'] = result.findtext('.//{*}SubscriptionReference/{*}Address')
            import time
            until = time.monotonic()+45
            try:
                while not stop.is_set() and time.monotonic()<until:
                    batch = self.event_call('Pull', ns+'/PullPointSubscription/PullMessagesRequest',
                        f'<PullMessages xmlns="{ns}"><Timeout>PT3S</Timeout><MessageLimit>32</MessageLimit></PullMessages>')
                    yield batch
                    stop.wait(.3)
            finally:
                try:
                    self.event_call('Pull','http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/UnsubscribeRequest','<w:Unsubscribe/>')
                except Exception:
                    pass
