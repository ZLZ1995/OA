import gzip
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from oss_history_reuse import recipe_for_tar,reconstruct


class HistoricalArchiveTests(unittest.TestCase):
    def test_tar_rebuild_preserves_every_byte_including_metadata_and_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);original=root/'original.tar'
            payload=b'known payload'*100000
            with tarfile.open(original,'w',format=tarfile.PAX_FORMAT) as archive:
                for name,content in [('nested/'+'x'*180,payload),('small.txt',b'historical only')]:
                    info=tarfile.TarInfo(name);info.size=len(content);info.mtime=1.25
                    archive.addfile(info,io.BytesIO(content))
                link=tarfile.TarInfo('link');link.type=tarfile.SYMTYPE;link.linkname='small.txt';archive.addfile(link)
            sha=hashlib.sha256(payload).hexdigest();stored={}
            def store(key,data):stored[key]=data;return key
            recipe=recipe_for_tar(original,{(len(payload),sha):'known'},store)
            self.assertEqual(recipe['reused_bytes'],len(payload))
            def read(segment):yield payload if segment['kind']=='business' else gzip.decompress(stored[segment['key']])
            reconstruct(recipe,root/'restored.tar',read)
            self.assertEqual(original.read_bytes(),(root/'restored.tar').read_bytes())
            self.assertLess(sum(map(len,stored.values())),len(payload)//10)

    def test_same_size_different_content_is_not_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);original=root/'original.tar';content=b'x'*(1024*1024)
            with tarfile.open(original,'w') as archive:
                info=tarfile.TarInfo('file');info.size=len(content);archive.addfile(info,io.BytesIO(content))
            chunks={}
            def store(key,data):chunks[key]=data;return key
            recipe=recipe_for_tar(original,{(len(content),hashlib.sha256(b'y'*len(content)).hexdigest()):'wrong'},store)
            self.assertEqual(recipe['reused_bytes'],0)
            reconstruct(recipe,root/'restored.tar',lambda s:[gzip.decompress(chunks[s['key']])])
            self.assertEqual(original.read_bytes(),(root/'restored.tar').read_bytes())

    def test_corrupt_reused_payload_never_becomes_verified_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'final.tar';sha=hashlib.sha256(b'abc').hexdigest()
            recipe={'bytes':3,'sha256':sha,'segments':[{'bytes':3,'sha256':sha}]}
            with self.assertRaises(ValueError):reconstruct(recipe,target,lambda s:[b'abd'])
            self.assertFalse(target.exists())


if __name__=='__main__':unittest.main()
