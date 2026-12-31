"""Offline negative tests. No network or installed third-party libraries needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib
import io
import json
import subprocess
import tarfile
import unittest
import zipfile

import bootstrap as build

class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        cache=patch.object(build,'CACHE',self.root)
        cache.start()
        self.addCleanup(cache.stop)
        self.content=b'valid'
        self.entry=dict(name='demo',layer='python',version='1',url='https://files.pythonhosted.org/demo',
                        sha256=hashlib.sha256(self.content).hexdigest())

    def test_lock_and_entrypoint(self):
        self.assertEqual(len(build.LOCK),61)
        boot=next(e for e in build.LOCK if e['layer']=='runtime' and e['name']=='python')
        launcher=(build.ROOT/'Build.cmd').read_text('ascii')
        self.assertIn(boot['sha256'],launcher)
        self.assertIn(boot['url'],launcher)
        self.assertEqual(len({(e['layer'],e['name']) for e in build.LOCK}),61)
        for e in build.LOCK:
            url=build.urlsplit(e['url'])
            self.assertEqual(url.scheme,'https')
            self.assertIn(url.netloc,build.HOSTS)
            key='sha512' if e['layer']=='ui' else 'sha256'
            self.assertEqual(len(bytes.fromhex(e[key])),hashlib.new(key).digest_size)

    def test_cache_without_network(self):
        path=self.root/self.entry['sha256']
        path.write_bytes(self.content)
        with patch.object(subprocess,'run',side_effect=AssertionError):
            self.assertEqual(build.fetch(self.entry),path)

    def test_corrupt_cache_refetched(self):
        path=self.root/self.entry['sha256']
        path.write_bytes(b'bad')
        def restore(args,check):
            Path(args[-2]).write_bytes(self.content)
        with patch.object(subprocess,'run',restore):
            self.assertEqual(build.fetch(self.entry).read_bytes(),self.content)

    def test_bad_download_never_committed(self):
        def corrupt(args,check):
            Path(args[-2]).write_bytes(b'bad')
        with patch.object(subprocess,'run',corrupt),self.assertRaises(ValueError):
            build.fetch(self.entry)
        self.assertFalse(list(self.root.iterdir()))

    def test_untrusted_host_is_rejected(self):
        for url in ['http://www.python.org/a','https://nodejs.org.example.com/a']:
            with self.assertRaises(ValueError):build.fetch(dict(self.entry,url=url))

    def test_paths(self):
        for n in ['../a','a//b','C:/bin','a/./b','x:stream','/bad','a\\b']:
            with self.assertRaises(ValueError):build.file_path(self.root,n)

    def test_version_mismatch(self):
        archive=self.root/'test.whl'
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('demo.dist-info/METADATA',b'Name: demo\nVersion: 2\n')
        with self.assertRaises(ValueError):build.install_archive(self.entry,archive,self.root)

    def test_links_in_npm_rejected(self):
        archive=self.root/'test.tgz'
        with tarfile.open(archive,'w:gz') as z:
            link=tarfile.TarInfo('package/readme')
            link.type=tarfile.SYMTYPE
            link.linkname='../../elsewhere'
            z.addfile(link)
        with self.assertRaises(ValueError):
            build.install_archive(dict(self.entry,layer='ui'),archive,self.root)

if __name__=='__main__':
    unittest.main()
