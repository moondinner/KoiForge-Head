from pathlib import Path
import hashlib,json,sys,zipfile
d=Path(sys.argv[1])
jobs=json.loads((d/'jobs.json').read_bytes())
with zipfile.ZipFile(d/'K05-Palette.zip','x',compression=zipfile.ZIP_DEFLATED) as z:
    for name in jobs:
        rep=json.loads((d/('report_'+name+'.json')).read_bytes())
        mod=d/'delivery'/rep['zipmod']
        card=d/'delivery/UserData/chara/female'/('K05_'+name+'.png')
        assert hashlib.sha256(mod.read_bytes()).hexdigest()==rep['sha256']
        assert ('koiforge.k05.palette.'+name).encode() in card.read_bytes()
        z.write(mod,'mods/'+mod.name)
        z.write(card,card.relative_to(d/'delivery').as_posix())
        z.write(d/(name+'.json'),'measurements/'+name+'.json')
with zipfile.ZipFile(d/'K05-Palette.zip') as z:
    assert z.testzip() is None
