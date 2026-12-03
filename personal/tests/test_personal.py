"""Exercise enrollment and native-client HTTP flows on a real loopback TLS connection."""
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote, urlsplit

if os.name == 'posix':
    from personal import files
    from personal.server import PersonalServer
    from personal.state import Store


@unittest.skipUnless(os.name == 'posix' and shutil.which('openssl'), 'POSIX service and openssl required')
class PersonalFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.path = Path(cls.temp.name).resolve()
        cls.store = Store(cls.path/'state')
        cls.store.initialize('My Studio')
        cls.root = cls.path/'library'
        cls.root.mkdir()
        cls.folder = cls.store.folder('Library', cls.root)
        cls.serv = PersonalServer('127.0.0.1', 0, cls.store)
        cls.port = cls.serv.server_port
        cls.thread = threading.Thread(target=cls.serv.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.serv.server_close)
        cls.addClassCleanup(cls.serv.shutdown)

    def enroll(self, grants, selected=None):
        uri = urlsplit(self.store.pair('My device', '127.0.0.1', self.port, grants, selected))
        pin, token = uri.fragment.split(':')
        return uri.path[1:], pin, token

    def request(self, peer, method, target, obj=None, extra=None):
        _, pin, token = peer
        ctx = ssl.create_default_context(cafile=str(self.store.cert))
        ctx.check_hostname = False
        with contextlib.closing(http.client.HTTPSConnection('127.0.0.1', self.port, context=ctx, timeout=4)) as conn:
            conn.connect()
            self.assertEqual(hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest(), pin)
            headers = {'Authorization':'Bearer '+token, **(extra or {})}
            raw = None if obj is None else json.dumps(obj).encode()
            if raw is not None:
                headers['Content-Type'] = 'application/json'
            conn.request(method, target, body=raw, headers=headers)
            response = conn.getresponse()
            body = response.read()
            if body and response.getheader('Content-Type','').startswith('application/json'):
                body = json.loads(body)
            return response.status, dict(response.getheaders()), body

    def test_two_devices_send_and_copy_plain_text_in_both_directions(self):
        first, second = self.enroll(['clipboard']), self.enroll(['clipboard'])
        for sender, receiver, text in ((first, second, 'Copy me 🎮'), (second, first, 'Two\nlines\r\n'), (first, second, '')):
            code, _, result = self.request(sender, 'PUT','/v1/clipboard',{'text':text})
            self.assertEqual((code,result), (200,{'ok':True}))
            self.assertEqual(self.request(receiver, 'GET','/v1/clipboard')[2], {'text':text})
        self.assertEqual(self.request(first,'PUT','/v1/clipboard',{'text':'é'*32769})[0],413)
        self.assertEqual(self.request(first,'GET',f'/v1/files?root={self.folder}')[0],403)
        self.assertEqual(self.request(first,'GET','/v1/info')[2]['roots'],[])
        self.store.remove('devices', first[0])
        self.assertEqual(self.request(first,'GET','/v1/clipboard')[0],401)
        self.assertEqual(self.request(second,'GET','/v1/info')[0],200)
        disk = self.store.config.read_bytes()
        self.assertNotIn(first[2].encode(), disk)
        self.assertNotIn(second[2].encode(), disk)
        self.assertNotIn(b'Copy me', disk)

    def test_directory_metadata_only_and_escaped_names(self):
        peer = self.enroll(['files'],[self.folder])
        name = '20 GB + démo.mp4'
        with (self.root/name).open('wb') as f:
            f.truncate(20 * 1024 ** 3)
        self.addCleanup((self.root/name).unlink)
        with mock.patch('os.pread', side_effect=AssertionError('Listing read a payload')):
            code, _, listing = self.request(peer, 'GET', f'/v1/files?root={self.folder}&path=')
        self.assertEqual(code,200)
        self.assertIn({'name':name,'size':20*1024**3,'type':'file'},listing['entries'])
        info = self.request(peer,'GET','/v1/info')[2]
        self.assertEqual((info['name'],info['deviceId'],info['roots']),('My Studio',peer[0],[{'id':self.folder,'name':'Library'}]))

    def test_stream_verify_resume_and_reject_stale_version(self):
        peer = self.enroll(['files'],[self.folder])
        name = 'clip + 1&2.mp4'; content=b'first ten frames and remaining frames'
        path = self.root/name; path.write_bytes(content)
        url = f'/v1/content?root={self.folder}&path='+quote(name,safe='')
        code, h, full=self.request(peer,'GET',url)
        digest=hashlib.sha256(content).hexdigest()
        self.assertEqual((code,h['X-Orbit-SHA256'],h['ETag'],full),(200,digest,'"'+digest+'"',content))
        code, headers, rest=self.request(peer,'GET',url,extra={'Range':'bytes=10-','If-Match':h['ETag']})
        self.assertEqual((code,headers['Content-Range'],full[:10]+rest),(206,f'bytes 10-{len(content)-1}/{len(content)}',content))
        self.assertEqual(self.request(peer,'GET',url,extra={'Range':'bytes=10-'})[0],428)
        self.assertEqual(self.request(peer,'GET',url,extra={'Range':'bytes=999-','If-Match':h['ETag']})[0],416)
        path.write_bytes(b'updated'); self.assertEqual(self.request(peer,'GET',url,extra={'Range':'bytes=1-','If-Match':h['ETag']})[0],412)
        self.assertEqual(self.request(peer,'PUT','/v1/clipboard',{'text':'not permitted'})[0],403)

    def test_preparation_never_repeats_for_an_unchanged_file(self):
        peer = self.enroll(['files'],[self.folder]); (self.root/'async.bin').write_bytes(b'x'*32768)
        url=f'/v1/content?root={self.folder}&path=async.bin'
        with mock.patch.object(self.serv.digest,'threshold',1):
            code, h, msg = self.request(peer,'GET',url)
            self.assertEqual((code,h.get('Retry-After'),msg['size']),(202,'1',32768))
            for _ in range(30):
                code, headers, blob = self.request(peer,'GET',url)
                if code == 200: break
                time.sleep(.05)
            self.assertEqual(code,200); self.assertEqual(hashlib.sha256(blob).hexdigest(),headers['X-Orbit-SHA256'])
            self.assertEqual(self.request(peer,'HEAD',url)[0],200)

    def test_outside_root_hidden_and_nonregular_names_cannot_be_downloaded(self):
        peer=self.enroll(['files'],[self.folder]); (self.root/'.hidden').write_text('test')
        outside=self.path/'outside.txt'; outside.write_text('outside')
        os.symlink(outside,self.root/'other-link'); os.link(outside,self.root/'other-hardlink')
        for name in ('.hidden','other-link','other-hardlink','../outside.txt'):
            code=self.request(peer,'GET',f'/v1/content?root={self.folder}&path='+quote(name))[0]
            self.assertIn(code,(400,403))
        names=[e['name'] for e in self.request(peer,'GET',f'/v1/files?root={self.folder}')[2]['entries']]
        self.assertFalse(set(names)&{'.hidden','other-link','other-hardlink'})
        self.assertEqual(self.request(peer,'GET',f'/v1/content?root={self.folder}&path=other',extra={'Origin':'https://example.org'})[0],400)

    def test_revocation_interrupts_in_flight_transfer(self):
        peer = self.enroll(['files'], [self.folder])
        large = self.root / 'in-flight.bin'
        with large.open('wb') as f:
            f.truncate(8 * files.CHUNK)
        url = f'/v1/content?root={self.folder}&path=in-flight.bin'
        self.assertEqual(self.request(peer, 'HEAD', url)[0], 200)
        reading = threading.Event()
        proceed = threading.Event()
        original_read = os.pread
        def delayed_read(fd, length, offset):
            if offset == files.CHUNK:
                reading.set()
                if not proceed.wait(4):
                    raise TimeoutError('Test stalled')
            return original_read(fd, length, offset)
        result = []
        def download():
            try:
                result.append(self.request(peer, 'GET', url))
            except (http.client.IncompleteRead, ConnectionError) as error:
                result.append(error)
        with mock.patch('os.pread', side_effect=delayed_read):
            worker = threading.Thread(target=download, daemon=True)
            worker.start()
            try:
                self.assertTrue(reading.wait(4))
                self.store.remove('devices', peer[0])
                time.sleep(.3)  # The stream rechecks permissions every 250 milliseconds.
            finally:
                proceed.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertIsInstance(result[0], (http.client.IncompleteRead, ConnectionError))
        self.assertEqual(self.request(peer,'GET',url)[0], 401)

    def test_folder_removal_and_snapshot_of_grants(self):
        peer=self.enroll(['files']); extra=self.path/'more'; extra.mkdir()
        added=self.store.folder('Second',extra); url=f'/v1/files?root={added}'
        self.assertEqual(self.request(peer,'GET',url)[0],403)
        granted=self.enroll(['files'],[added]); self.assertEqual(self.request(granted,'GET',url)[0],200)
        self.assertEqual(self.request(granted,'GET',f'/v1/files?root={self.folder}')[0],403)
        self.assertEqual(self.request(granted,'GET','/v1/info')[2]['roots'],[{'id':added,'name':'Second'}])
        with self.assertRaises(ValueError):
            self.enroll(['files'],[])
        extra.rename(self.path/'moved'); extra.mkdir()
        self.assertEqual(self.request(granted,'GET',url)[0],409)
        self.store.remove('roots',added); self.assertEqual(self.request(granted,'GET',url)[0],403)
        self.assertEqual(self.store.load()['devices'][granted[0]]['roots'],[])


if __name__ == '__main__':
    unittest.main()
