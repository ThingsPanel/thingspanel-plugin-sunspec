"""Verify actual installed distroless candidate /licenses via docker cp only.
Builder is separate local test image; no external source fetch, no final exec.
"""
import hashlib,json,os,pathlib,re,stat,subprocess,sys,tempfile
from preflight import runtime_guard,checked

def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def tree(root):
    root=pathlib.Path(root);result={}
    assert root.is_dir() and not root.is_symlink()
    for path in root.rglob('*'):
        st=path.lstat()
        assert not path.is_symlink(), 'symlink'
        if stat.S_ISDIR(st.st_mode):
            assert stat.S_IMODE(st.st_mode)==0o755,'license directory permissions'
        else:
            assert stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode)==0o644,'license file permissions/type'
            result[path.relative_to(root).as_posix()]=sha(path)
    return result

def source_expected(root):
    root=pathlib.Path(root);m={}
    def add(dst,src):
        assert src.is_file() and not src.is_symlink()
        assert dst not in m
        m[dst]=sha(src)
    def files(directory,prefix):
        for f in directory.rglob('*'):
            assert not f.is_symlink()
            if f.is_file():add(prefix+f.relative_to(directory).as_posix(),f)
    files(root/'licenses','')
    for s in ('LICENSE','LICENSE_SCOPE.md','LICENSE_SCOPE.json','PROVENANCE.md','packaging/license-source.sha256'):
        add('first-party/'+pathlib.Path(s).name,root/s)
    for n in ('NOTICE','NOTICE.md','NOTICE.txt'):
        if (root/n).is_file():add('first-party/'+n,root/n)
    files(root/'third_party','third-party/')
    for n in ('LICENSE','UPSTREAM.txt','SHA256SUMS'):
        add('sunspec-models/'+n,root/'models'/n)
    for f in (root/'models').glob('model_*.json'):add('sunspec-models/'+f.name,f)
    for n in ('NOTICE','NOTICE.md','NOTICE.txt'):
        if (root/'models'/n).is_file():add('sunspec-models/'+n,root/'models'/n)
    # Verify all pinned checked-in source notices, not merely filenames.
    manifest=root/'packaging/license-source.sha256';assert len(manifest.read_text().splitlines())==51
    for line in manifest.read_text().splitlines():
        h,name=line.split('  ',1);rel=pathlib.PurePosixPath(name);assert not rel.is_absolute() and '..' not in rel.parts and re.fullmatch('[0-9a-f]{64}',h);f=root/name;assert f.is_file() and sha(f)==h
    assert len(m)==53,'unexpected checked-in package license count'
    return m

def compare(actual,expected,tool):
    assert 'go-toolchain/LICENSE' in tool and 'go-toolchain/PATENTS' in tool and not (set(expected)&set(tool))
    assert actual=={**expected,**tool},'runtime license closure mismatch'

def cmd(*a):return subprocess.check_output(a,text=True,stderr=subprocess.DEVNULL,timeout=60).strip()
def cp(cid,src,dst):
    dst=pathlib.Path(dst);dst.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run(['docker','cp',cid+':'+src,str(dst)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60)
stage='runtime-guard'
def main():
    global stage
    runtime_guard()
    stage='source-map'
    root=pathlib.Path(os.environ['TP819_LAB_DIR']);proj=os.environ['TP819_PROJECT']
    p=checked(json.loads((root.parent/'private/pins.json').read_text()))
    source=pathlib.Path(os.environ['TP819_SOURCE']);assert cmd('git','-C',str(source),'rev-parse','HEAD')==p['candidate_commit']
    expected=source_expected(source)
    stage='installed-container'
    st=json.loads((root/'sunspec-private.json').read_text());cid=st['cid'];assert re.fullmatch('[0-9a-f]{64}',cid)
    installed=json.loads(cmd('docker','inspect',cid))[0]
    assert installed['State']['Running'] and installed['Config']['User']=='65534:65534' and installed['Image']==cmd('docker','image','inspect',proj+'-sunspec:local','--format','{{.Id}}')
    assert installed['HostConfig']['ReadonlyRootfs'] and 'ALL' in installed['HostConfig']['CapDrop'] and not installed['Mounts']
    # The Go toolchain is taken from actual builder stage image (no network).
    assert cmd('docker','image','inspect',proj+'-sunspec:local','--format','{{.Config.User}}')=='65534:65534'
    stage='builder-toolchain'
    builder=proj+'-sunspec:builder'
    info=cmd('docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','-e','HOME=/tmp','-e','GOTELEMETRY=off','--entrypoint','/bin/sh',builder,'-c',
            'set -eu; g=$(go env GOROOT); printf "%s\n" "$g"; go version; cd "$g"; printf "%s\n" LICENSE PATENTS; cd src; if [ -d vendor ]; then find vendor -type f \\( -name LICENSE -o -name LICENSE.txt -o -name NOTICE -o -name NOTICE.md -o -name NOTICE.txt -o -name PATENTS -o -name COPYING \\) | LC_ALL=C sort; fi; if [ -f crypto/internal/boring/LICENSE ]; then printf "%s\n" crypto/internal/boring/LICENSE; fi')
    lines=info.splitlines();goroot,goversion=lines[:2];names=lines[2:]
    assert re.fullmatch(r'/[A-Za-z0-9_./-]+',goroot) and '..' not in pathlib.PurePosixPath(goroot).parts
    assert re.fullmatch(r'go version go1\.26(?:\.\d+)? linux/amd64',goversion)
    assert names[:2]==['LICENSE','PATENTS'] and len(names)==len(set(names))
    allowed={'LICENSE','LICENSE.txt','NOTICE','NOTICE.md','NOTICE.txt','PATENTS','COPYING'}
    assert all((n.startswith('vendor/') and pathlib.PurePosixPath(n).name in allowed or n=='crypto/internal/boring/LICENSE') and '..' not in pathlib.PurePosixPath(n).parts for n in names[2:])
    # Stopped builder container only; never exec installed distroless.
    stage='builder-container'
    bid=cmd('docker','create','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',builder)
    assert re.fullmatch('[0-9a-f]{64}',bid)
    try:
        with tempfile.TemporaryDirectory(dir=root.parent/'private') as tmp:
            stage='runtime-license-copy'
            t=pathlib.Path(tmp);final=t/'final';final.mkdir(mode=0o755);cp(cid,'/licenses/.',final)
            actual=tree(final);tool={}
            stage='builder-original-copy'
            for name in names:
                orig=goroot+'/'+('' if name in ('LICENSE','PATENTS') else 'src/')+name
                dst=t/'toolchain'/name;cp(bid,orig,dst);assert dst.is_file() and not dst.is_symlink();tool['go-toolchain/'+name]=sha(dst)
            stage='closure-compare'
            compare(actual,expected,tool)
            # Exact builder /app and installed /app prove the compared toolchain
            # stage compiled the same bytes. Also compare installed license
            # closure to the builder's actual staged /runtime-licenses.
            stage='binary-check'
            cp(bid,'/app',t/'builder-app');cp(cid,'/app',t/'runtime-app');assert sha(t/'builder-app')==sha(t/'runtime-app')
            stage='builder-staged-check'
            staged=t/'staged';staged.mkdir(mode=0o755);cp(bid,'/runtime-licenses/.',staged);assert tree(staged)==actual
            print('PASS GATE actual installed rootless license closure source=%d toolchain=%d total=%d %s binary_sha256=%s'%(len(expected),len(tool),len(actual),goversion,sha(t/'runtime-app')),flush=True)
    finally:
        subprocess.run(['docker','rm',bid],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
if __name__=='__main__':
    try:main()
    except Exception:
        print('FAIL LICENSE GATE '+stage,flush=True);raise SystemExit(1) from None
