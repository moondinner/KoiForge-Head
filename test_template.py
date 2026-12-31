from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile
import json,os,unittest
import private_template as template


class TemplateTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("KOI_HEAD_TEMPLATE",None)
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        core=self.root/"runtime/custom_nodes/koiforge_kkm"
        self.engine=core/"engine"
        self.engine.mkdir(parents=True)
        self.items={f"cache/data-{i}.json":str(i).encode() for i in range(10)}
        (core/"origin.json").write_text(json.dumps({"workers":{
            k:template.digest(v) for k,v in self.items.items()}}),encoding="utf8")

    def load(self,items):
        source=self.root/"data.zip"
        with ZipFile(source,"w") as z:
            for k,b in items.items():z.writestr(k,b)
        return template.ensure(self.root,lambda:source)

    def test_cancel_and_import(self):
        self.assertFalse(template.ensure(self.root,lambda:""))
        self.assertTrue(self.load(self.items))
        self.assertTrue(template.ensure(self.root))
        target=self.engine/"cache/data-0.json"
        target.write_bytes(b"changed")
        with self.assertRaises(ValueError):self.load(self.items)
        self.assertEqual(target.read_bytes(),b"changed")

    def test_bad_hash(self):
        with self.assertRaises(ValueError):self.load({**self.items,"cache/data-9.json":b"wrong"})
        self.assertFalse(list(self.engine.rglob("*.json")))

    def test_extra_file(self):
        with self.assertRaises(ValueError):self.load({**self.items,"../outside.py":b"wrong"})
        self.assertFalse(list(self.engine.rglob("*.json")))

    def test_local_profile_cannot_override_code(self):
        marker=self.engine.parent/'generated-data.json'
        marker.write_text(json.dumps({'tools/fit.py':'0'*64}),encoding='utf8')
        with self.assertRaises(ValueError):template.needed(self.root)

    def test_local_profile_data_is_checked_on_restart(self):
        marker=self.engine.parent/'generated-data.json'
        data={**self.items,'cache/data-5.json':b'new profile'}
        marker.write_text(json.dumps({n:template.digest(v) for n,v in data.items()}),encoding='utf8')
        self.assertTrue(self.load(data))
        self.assertFalse(template.needed(self.root))
        (self.engine/'cache/data-5.json').write_bytes(b'changed')
        with self.assertRaises(ValueError):template.needed(self.root)

    def test_generation_missing_sources(self):
        import make_template
        with self.assertRaisesRegex(ValueError,'bo_head_00'):
            make_template.build(self.root,self.root,self.root,self.root/'stage',self.root/'import.zip')
        self.assertFalse((self.root/'import.zip').exists())
