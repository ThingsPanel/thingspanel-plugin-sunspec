"""Pinned native package only; offline verification before load, no candidate rebuild."""
import hashlib,json,os,pathlib,re,sys,tempfile,zipfile
from preflight import runtime_guard
from verify_runtime_licenses import source_expected,tree,compare,cmd,cp,sha
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/'sunspec-package'))
from verify import archive_meta,parse
P=pathlib.Path
ARCHIVE='sunspec-image-linux-amd64.tar'
EVIDENCE='package-evidence.json'
ZIP='fccd5b23ef25cefb93a70cf62ba37061d120cfac40cfe5bfe541ff8110358574'
EVI='2011ef684faefb06589c58dd1e6b81cd35fba5dcb453c926fc305031ab0a2569'
TAR='85af2340a768ce0139c1f34a40cfc920070eda6bd34fa7d9e6884bfe01cd845e'
IMAGE='sha256:01d8ea4610b1e2e7a7ce2ff6c1a1af09055dc43c50608eebec09222da4b370fa'
MANIFEST='sha256:1c2c4f1ad6c2fcddaddbd2bcaf3de1e0057a0b113eed724062012a32dd9b1d93'
APP='sha256:f2f719e9cd0f31570204c54c416c5b9e86276d65bb662330651d9179eff73c6b'
TAG='sunspec:review-amd64-52675506726-1'
SOURCE='a83ebf174b585e13286b8b406effcd0e74cd046c'
TREE='892cdb7c903ff9bf6fe93499ea6488be12c9d4d5'
def evidence(path,source):
    assert path.is_file() and not path.is_symlink() and sha(path)==EVI
    e=parse(path.read_bytes())
    assert (e['source'],e['source_tree'],e['workflow_revision'],e['run_id'],e['attempt'],e['architecture'],e['tag'])==(SOURCE,TREE,'d01b8b1eedb0e76b1820bc0f7ee1d1e61fc8df60','52675506726','1','amd64',TAG)
    assert (e['image_id'],e['manifest_id'],e['app_sha256'],e['image_archive_sha256'],e['image_archive_size'])==(IMAGE,MANIFEST,APP,'sha256:'+TAR,11571200)
    wanted={k:v.removeprefix('sha256:') for k,v in e['license_file_sha256'].items()}
    assert len(wanted)==64 and all(re.fullmatch('[0-9a-f]{64}',x) for x in wanted.values())
    expected=source_expected(source)
    tool={k:v for k,v in wanted.items() if k.startswith('go-toolchain/')}
    assert len(tool)==11
    compare(wanted,expected,tool)
    assert e['base']['build']['go_version']=='1.26.12'
    return e
def validate(zip_path,source,out):
    assert zip_path.is_file() and not zip_path.is_symlink() and zip_path.stat().st_size==4041179 and sha(zip_path)==ZIP
    out.mkdir(mode=0o700)
    with zipfile.ZipFile(zip_path,'r') as z:
        assert sorted(z.namelist())==sorted([ARCHIVE,EVIDENCE])
        for name,maxsize in ((ARCHIVE,11571200),(EVIDENCE,32000)):
            item=z.getinfo(name)
            assert not item.is_dir() and 0<item.file_size<=maxsize
            (out/name).write_bytes(z.read(item))
    e=evidence(out/EVIDENCE,source)
    t=out/ARCHIVE
    assert t.stat().st_size==11571200 and sha(t)==TAR
    got=archive_meta(t,'amd64',TAG,e['app_sha256'],e['license_file_sha256'],e['base']['runtime']['diff_ids'])
    assert all(e[k]==v for k,v in got.items())
    return e
def load():
    runtime_guard()
    base=P(os.environ['TP819_LAB_DIR']).parent
    z=P(os.environ['RUNNER_TEMP'])/(os.environ['TP819_PROJECT']+'-native.zip')
    source=P(os.environ['TP819_SOURCE'])
    e=validate(z,source,base/'private/native')
    assert cmd('docker','image','ls','-q',TAG)==''
    cmd('docker','load','-i',str(base/'private/native'/ARCHIVE))
    x,=json.loads(cmd('docker','image','inspect',TAG))
    assert x['Id']==IMAGE and x['RootFS']['Layers']==e['rootfs_diff_ids']
    assert x['Os']=='linux' and x['Architecture']=='amd64' and x['Config']['User']=='65534:65534' and x['Config']['Entrypoint']==['/app']
    dest=os.environ['TP819_PROJECT']+'-sunspec:local'
    assert cmd('docker','image','ls','-q',dest)==''
    cmd('docker','tag',TAG,dest)
    assert cmd('docker','image','inspect',dest,'--format','{{.Id}}')==IMAGE
    print('PASS native artifact 18208864944 exact AMD64 OCI/config/archive/tag; no candidate rebuild')
def installed():
    runtime_guard()
    root=P(os.environ['TP819_LAB_DIR']);source=P(os.environ['TP819_SOURCE']);proj=os.environ['TP819_PROJECT']
    e=evidence(root.parent/'private/native'/EVIDENCE,source)
    cid=json.loads((root/'sunspec-private.json').read_text())['cid'];assert re.fullmatch('[0-9a-f]{64}',cid)
    x,=json.loads(cmd('docker','inspect',cid))
    assert x['State']['Running'] and x['Config']['User']=='65534:65534' and x['Image']==IMAGE
    assert x['HostConfig']['ReadonlyRootfs'] and 'ALL' in x['HostConfig']['CapDrop'] and not x['Mounts']
    assert cmd('docker','image','inspect',proj+'-sunspec:local','--format','{{.Id}}')==IMAGE
    with tempfile.TemporaryDirectory(dir=root.parent/'private') as tmp:
        t=P(tmp);final=t/'final';final.mkdir(mode=0o755);cp(cid,'/licenses/.',final);cp(cid,'/app',t/'app')
        actual={k:'sha256:'+v for k,v in tree(final).items()}
        assert actual==e['license_file_sha256'] and 'sha256:'+sha(t/'app')==APP
    print('PASS GATE native installed rootless package source=53 toolchain=11 total=64 app_sha256='+APP[7:]+' config='+IMAGE)
if __name__=='__main__':
    try:
        assert len(sys.argv)==2 and sys.argv[1] in ('load','installed')
        globals()[sys.argv[1]]()
    except Exception:
        print('FAIL NATIVE PACKAGE '+(sys.argv[1] if len(sys.argv)==2 and sys.argv[1] in ('load','installed') else 'preflight'))
        raise SystemExit(1) from None
