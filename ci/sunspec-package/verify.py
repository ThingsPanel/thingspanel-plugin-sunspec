"""Exact SunSpec package checks; no registry writes, no credentials or device calls."""
import gzip, hashlib, io, json, os, pathlib, re, stat, struct, sys, tarfile, urllib.request, urllib.error, urllib.parse
P=pathlib.Path
BUILD_INDEX='sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe'
RUNTIME_INDEX='sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab'
CHILDREN={
 'build':{'amd64':'sha256:22fd5e8c283a9b316d354936249e36b061c10f6861331230732988d7c39ad3af','arm64':'sha256:8c0efc95db37abb6926bc0470d8889050d3a4d77bf6fe4caa8574ec9ae495df8'},
 'runtime':{'amd64':'sha256:52dcfbabb7457ea47c82f6e13af8c8a4a1d9f7b0145142b3ecab20f2b888411d','arm64':'sha256:06c3c14b7fa252d9f4285242d2d665ce3b51f74b02d3c529464f220f2912aecb'}}
DOCKERFILE=f"""FROM golang:1.26-alpine@{BUILD_INDEX} AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /app .
RUN sh /src/packaging/stage-licenses.sh /src "$(go env GOROOT)" /runtime-licenses
FROM gcr.io/distroless/static-debian12:nonroot@{RUNTIME_INDEX}
COPY --from=build /app /app
COPY --from=build /runtime-licenses /licenses
USER 65534:65534
EXPOSE 9001
ENTRYPOINT ["/app"]
"""
DIGEST=re.compile(r'sha256:[0-9a-f]{64}\Z')
def require(ok,msg):
    if not ok: raise ValueError(msg)
def sha(data): return 'sha256:'+hashlib.sha256(data).hexdigest()
def digest(path):
    with open(path,'rb') as f: return 'sha256:'+hashlib.file_digest(f,'sha256').hexdigest()
def parse(raw):
    def unique(pairs):
        d={}
        for k,v in pairs:
            require(k not in d,'duplicate JSON key'); d[k]=v
        return d
    return json.loads(raw,object_pairs_hook=unique)
def source(path,arch):
    require((path/'Dockerfile').read_text()==DOCKERFILE,'Dockerfile differs from exact authorized pin/UID shape')
    d=parse((path/'plugin-catalog-entry.example.json').read_bytes())
    require((d['id'],d['version'])==('sunspec','2.0.0'),'unexpected candidate version')
    require(set(d['env_user'])=={'SUNSPEC_OWNER_TENANT_ID','SUNSPEC_OWNER_REFERENCE_SECRET','SUNSPEC_OWNER_TARGET_JSON'},'unexpected owner fields')
    require(all(v.get('required') and 'default' not in v for v in d['env_user'].values()),'owner defaults not allowed')
    require({k for k,v in d['env_user'].items() if v.get('secret')}=={'SUNSPEC_OWNER_REFERENCE_SECRET','SUNSPEC_OWNER_TARGET_JSON'},'unexpected secret fields')
def http_json(url,auth=None,expected=None,size=None):
    headers={'Accept':'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'}
    if auth:headers['Authorization']='Bearer '+auth
    # Standard official registries. Do not print token or response on failure.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    req=urllib.request.Request(url,headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=35) as r:
            b=r.read((4<<20)+1)
    except urllib.error.HTTPError as e:
        if e.code not in (301,302,303,307,308) or '/blobs/' not in url or expected is None:raise
        location=e.headers['Location']; parsed=urllib.parse.urlsplit(location)
        require(parsed.scheme=='https' and parsed.hostname and not parsed.username and not parsed.password,'invalid blob redirect')
        # Blob redirect is signed by the registry; do not forward its token.
        with urllib.request.urlopen(urllib.request.Request(location),timeout=35) as r:
            b=r.read((4<<20)+1)
    require(len(b)<=4<<20 and (size is None or len(b)==size),'unexpected official descriptor size')
    require(expected is None or sha(b)==expected,'official descriptor digest mismatch')
    return parse(b)
def bases(tmp,arch):
    token=http_json('https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/golang:pull')['token']
    specs=[('build','https://registry-1.docker.io/v2/library/golang',BUILD_INDEX,token),('runtime','https://gcr.io/v2/distroless/static-debian12',RUNTIME_INDEX,None)]
    evidence={}
    for name,url,index,auth in specs:
        idx=http_json(url+'/manifests/'+index,auth,index)
        child,=[x for x in idx['manifests'] if x.get('platform',{}).get('os')=='linux' and x.get('platform',{}).get('architecture')==arch]
        require(child['digest']==CHILDREN[name][arch],'base native manifest mismatch')
        mf=http_json(url+'/manifests/'+child['digest'],auth,child['digest'],child['size'])
        cfg=mf['config']; require(DIGEST.fullmatch(cfg['digest']),'bad base config')
        config=http_json(url+'/blobs/'+cfg['digest'],auth,cfg['digest'],cfg['size'])
        require((config['os'],config['architecture'])==('linux',arch),'base platform mismatch')
        inspect,=parse((tmp/(name+'-base.json')).read_bytes())
        require(inspect['Id'] in (cfg['digest'],child['digest'],index),'unexpected pulled base identity')
        require((inspect['Os'],inspect['Architecture'])==('linux',arch) and inspect['RootFS']['Layers']==config['rootfs']['diff_ids'],'pulled base rootfs/platform differs')
        require(any(x.endswith('@'+index) or x.endswith('@'+child['digest']) for x in inspect.get('RepoDigests',[])),'pulled base RepoDigest not exact')
        evidence[name]={'index':index,'child':child['digest'],'config':cfg['digest'],'layers':mf['layers'],'diff_ids':config['rootfs']['diff_ids'],'go_version':next((v.split('=',1)[1] for v in config['config'].get('Env',[]) if v.startswith('GOLANG_VERSION=')),None)}
    (tmp/'base-evidence.json').write_text(json.dumps(evidence,indent=2,sort_keys=True)+'\n')
def file_tree(path):
    result={}
    require(path.is_dir() and not path.is_symlink(),'missing license tree')
    for p in sorted(path.rglob('*')):
        require(not p.is_symlink(),'license symlink')
        if p.is_dir():
            require(stat.S_IMODE(p.stat().st_mode)&0o005==0o005,'license path not traversable/readable')
        else:
            require(p.is_file() and stat.S_IMODE(p.stat().st_mode)&0o004,'license unreadable')
            result[str(p.relative_to(path))]=digest(p)
    return result
def source_licenses(src,wanted):
    for orig,dest in [('licenses',''),('third_party','third-party')]:
        for p in (src/orig).rglob('*'):
            if p.is_file():
                expected=(P(dest)/p.relative_to(src/orig)).as_posix()
                require(wanted.get(expected)==digest(p),'checked-in license mismatch')
    for n in ('LICENSE','LICENSE_SCOPE.md','LICENSE_SCOPE.json','PROVENANCE.md'):
        require(wanted.get('first-party/'+n)==digest(src/n),'first-party license mismatch')
    require(wanted.get('first-party/license-source.sha256')==digest(src/'packaging/license-source.sha256'),'license checksum list mismatch')
    for p in [src/'models'/n for n in ('LICENSE','UPSTREAM.txt','SHA256SUMS')]+sorted((src/'models').glob('model_*.json')):
        require(wanted.get('sunspec-models/'+p.name)==digest(p),'model license or original model mismatch')
    require(all(DIGEST.fullmatch(wanted.get('go-toolchain/'+n,'')) for n in ('LICENSE','PATENTS')),'actual Go toolchain notices absent')
def archive_meta(path,arch,tag,expected_app=None,expected_licenses=None,base_diffs=None,allow_repositories=False):
    require(0<path.stat().st_size<=512<<20,'archive size')
    with tarfile.open(path,'r:') as t:
        members={}
        for m in t:
            n=m.name
            if m.isdir():
                require(n in ('blobs','blobs/sha256'),'unexpected archive directory')
                continue
            require(m.isfile() and n not in members and (re.fullmatch(r'(oci-layout|index.json|manifest.json|blobs/sha256/[0-9a-f]{64})',n) or (allow_repositories and n=='repositories')),'unexpected archive path/type')
            members[n]=m
        def read(n):
            require(n in members,'missing archive member')
            with t.extractfile(members[n]) as f:return f.read()
        def blob(d):
            require(DIGEST.fullmatch(d['digest']),'bad blob identity')
            k='blobs/sha256/'+d['digest'][7:]
            raw=read(k); require(len(raw)==d['size'] and sha(raw)==d['digest'],'blob bytes mismatch')
            return k,raw
        require(parse(read('oci-layout'))=={'imageLayoutVersion':'1.0.0'},'bad OCI layout')
        descriptor,=parse(read('index.json'))['manifests']
        require(descriptor['mediaType'] in ('application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'),'not one native OCI image manifest')
        manifest_key,raw=blob(descriptor); mf=parse(raw)
        config_key,raw=blob(mf['config']); cfg=parse(raw)
        require((cfg['os'],cfg['architecture'])==('linux',arch),'candidate platform mismatch')
        r=cfg['config']; require(r['User']=='65534:65534' and r['Entrypoint']==['/app'] and not any(r.get(k) for k in ('Labels','Volumes','OnBuild','Cmd')),'unsafe runtime metadata')
        require(not any('fleetlab' in x.lower() or 'sim-' in x.lower() for x in r.get('Env',[])),'candidate contains lab config')
        docker,=parse(read('manifest.json'))
        require(docker['Config']==config_key and docker['RepoTags']==[tag],'Docker/OCI config or exact tag mismatch')
        actual={}; layer_keys=[]; diffs=cfg['rootfs']['diff_ids']
        require(len(diffs)==len(mf['layers']) and len(diffs)>0,'layer count')
        if base_diffs is not None: require(diffs[:len(base_diffs)]==base_diffs and len(diffs)>len(base_diffs),'runtime base ancestry mismatch')
        for layer,diff in zip(mf['layers'],diffs):
            key,data=blob(layer); layer_keys.append(key)
            raw=gzip.decompress(data) if layer['mediaType'].endswith(('gzip','+gzip')) else data
            require(sha(raw)==diff,'uncompressed layer diffID mismatch')
            with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as fs:
                for m in fs:
                    n=m.name.removeprefix('./').lstrip('/')
                    if n=='app' or n=='licenses' or n.startswith('licenses/') or n in ('.wh.app','.wh.licenses'):
                        require('.wh.' not in n and (m.isdir() or m.isfile()),'unsafe package path/layer')
                        if m.isfile():
                            require(n not in actual,'duplicated package file')
                            data=fs.extractfile(m).read(); actual[n]=sha(data)
                            if n=='app':
                                require(m.mode&1 and data[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',data,18)[0]=={'amd64':62,'arm64':183}[arch],'wrong/invalid executable ELF')
                            else: require(m.mode&4,'license not readable')
        require(docker['Layers']==layer_keys,'Docker/OCI layers disagree')
        if 'repositories' in members:
            repo,localtag=tag.rsplit(':',1)
            require(parse(read('repositories'))=={repo:{localtag:layer_keys[-1].rsplit('/',1)[1]}},'legacy repository metadata differs exact layer identity')
        # docker save may include unreferenced content-addressed blobs. Validate each, never rewrite archive.
        for k,m in members.items():
            if k.startswith('blobs/sha256/'):
                with t.extractfile(m) as f:require(hashlib.file_digest(f,'sha256').hexdigest()==k.rsplit('/',1)[1],'unreferenced blob digest failed')
        require('app' in actual,'missing app')
        if expected_app is not None: require(actual['app']==expected_app,'app archive/copied bytes mismatch')
        if expected_licenses is not None:
            require({k.removeprefix('licenses/'):v for k,v in actual.items() if k.startswith('licenses/')}==expected_licenses,'archive/copied licenses mismatch')
        return {'manifest_id':descriptor['digest'],'image_id':mf['config']['digest'],'image_archive_sha256':digest(path),'image_archive_size':path.stat().st_size,'app_sha256':actual['app'],'license_file_sha256':{k.removeprefix('licenses/'):v for k,v in actual.items() if k.startswith('licenses/')},'rootfs_diff_ids':diffs}
def archive(src,tmp,out,arch,tag):
    base=parse((tmp/'base-evidence.json').read_bytes()); bp=tmp/'builder-copy'; rp=tmp/'runtime-copy'
    app=digest(rp/'app'); require(app==digest(bp/'app'),'runtime binary differs builder binary')
    files=file_tree(rp/'licenses');require(files==file_tree(bp/'licenses'),'runtime license tree differs builder bytes')
    source_licenses(src,files)
    for n in ('LICENSE','PATENTS'):require(files['go-toolchain/'+n]==digest(bp/('toolchain-'+n)),'actual Go toolchain notice differs copied GOROOT')
    raw=tmp/f'sunspec-image-linux-{arch}.raw.tar'
    result=archive_meta(raw,arch,tag,app,files,base['runtime']['diff_ids'],True)
    path=out/f'sunspec-image-linux-{arch}.tar'
    # The official generic signer excludes legacy repositories metadata. Only remove
    # metadata already proven redundant and exact. Never alter OCI index/manifest/config/layer bytes.
    with tarfile.open(raw,'r:') as t, tarfile.open(path,'w',format=tarfile.USTAR_FORMAT) as final:
        for m in t:
            if m.isdir() or m.name=='repositories':continue
            n=tarfile.TarInfo(m.name); n.size=m.size; n.mode=0o644; n.uid=n.gid=n.mtime=0
            final.addfile(n,t.extractfile(m))
    info=archive_meta(path,arch,tag,app,files,base['runtime']['diff_ids'])
    require(all(result[k]==info[k] for k in ('manifest_id','image_id','app_sha256','license_file_sha256','rootfs_diff_ids')),'archive wrapping changed package content')
    info['docker_save_raw_sha256']=result['image_archive_sha256']
    inspect,=parse((tmp/'runtime-inspect.json').read_bytes())
    require(inspect['Id'] in (info['image_id'],info['manifest_id']) and inspect['RootFS']['Layers']==info['rootfs_diff_ids'],'saved image differs actual runtime image')
    info.update(source=os.environ['APPROVED_SOURCE'],source_tree=os.environ['APPROVED_TREE'],workflow_revision=os.environ['APPROVED_WORKFLOW_HEAD'],run_id=os.environ['GITHUB_RUN_ID'],attempt=os.environ['GITHUB_RUN_ATTEMPT'],architecture=arch,tag=tag,base=base,status='candidate artifact only; no registry push, signature, platform acceptance, default activation or market publication')
    (out/'package-evidence.json').write_text(json.dumps(info,indent=2,sort_keys=True)+'\n')
if __name__=='__main__':
    cmd,*args=sys.argv[1:]
    if cmd=='source':source(P(args[0]),args[1])
    elif cmd=='bases':bases(P(args[0]),args[1])
    elif cmd=='archive':archive(P(args[0]),P(args[1]),P(args[2]),args[3],args[4])
    else:raise SystemExit('unrecognized mode')
