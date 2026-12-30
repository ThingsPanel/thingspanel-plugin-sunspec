"""Fail closed before Docker/API use; synthetic unit tests only until exact reviewed pins."""
import hashlib,ipaddress,json,math,os,pathlib,re,subprocess,sys

HEX40=re.compile(r'[0-9a-f]{40}\Z'); HEX64=re.compile(r'[0-9a-f]{64}\Z')
FIELDS={'state','candidate_commit','candidate_tree','contract_review_sha256','fixture_sha256','expected_sha256','catalog_sha256','owner_config','voucher','foreign_voucher','fixture_ip','fixture_port'}
def checked(p):
    if set(p)!=FIELDS or p['state']!='REVIEWED_STOCK_CANDIDATE':raise ValueError('HOLD: exact candidate runtime contract not approved')
    for k in ('candidate_commit','candidate_tree'):
        if not isinstance(p[k],str) or not HEX40.fullmatch(p[k]):raise ValueError(k)
    for k in ('contract_review_sha256','fixture_sha256','expected_sha256','catalog_sha256'):
        if not isinstance(p[k],str) or not HEX64.fullmatch(p[k]):raise ValueError(k)
    if p['fixture_ip']!='172.31.219.240' or p['fixture_port']!=15020:raise ValueError('fixture target')
    for k in ('owner_config','voucher','foreign_voucher'):
        if not isinstance(p[k],dict) or not p[k]:raise ValueError(k)
    required={'SUNSPEC_OWNER_TENANT_ID','SUNSPEC_OWNER_REFERENCE_SECRET','SUNSPEC_OWNER_TARGET_JSON'}
    if set(p['owner_config'])!=required or p['owner_config']['SUNSPEC_OWNER_TENANT_ID']!='{tenant_id}' or p['owner_config']['SUNSPEC_OWNER_REFERENCE_SECRET']!='{owner_ref}':raise ValueError('exact reviewed owner map')
    try: target=json.loads(p['owner_config']['SUNSPEC_OWNER_TARGET_JSON'])
    except (TypeError,ValueError):raise ValueError('target JSON')
    if not isinstance(target,dict) or set(target)!={'source_id','host','port','unit_id','base_address','timeout_ms','max_registers'}:raise ValueError('target fields')
    if target['host']!=p['fixture_ip'] or target['port']!=p['fixture_port'] or target['unit_id']!=1 or type(target['base_address']) is not int or not 0<=target['base_address']<=65532 or target['timeout_ms']!=1000 or target['max_registers']!=125 or not isinstance(target['source_id'],str) or not re.fullmatch('lab-sunspec(?:-802)?',target['source_id']):raise ValueError('target outside exact fixture')
    if p['voucher']!={'owner_reference':'{owner_ref}','own_device_authorized':True} or p['foreign_voucher']!={'owner_reference':'{wrong_ref}','own_device_authorized':True} or p['voucher'].get('own_device_authorized') is not True or p['foreign_voucher'].get('own_device_authorized') is not True:raise ValueError('voucher contract')
    return p
def digest(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def runtime_guard():
    e=os.environ
    if e.get('GITHUB_ACTIONS')!='true' or e.get('RUNNER_OS')!='Linux' or e.get('RUNNER_ARCH')!='X64' or os.geteuid()!=0:raise ValueError('not disposable official Linux runner')
    if e.get('RUNNER_ENVIRONMENT')!='github-hosted' or e.get('GITHUB_EVENT_NAME')!='pull_request' or e.get('GITHUB_REPOSITORY')!='ThingsPanel/thingspanel-plugin-sunspec' or e.get('GITHUB_HEAD_REF')!='sam/tp819-sunspec-battery802':raise ValueError('not approved draft PR runner')
    event=json.loads(pathlib.Path(e['GITHUB_EVENT_PATH']).read_text());pr=event['pull_request']
    if pr['number']!=2 or pr['base']['ref']!='main' or pr['head']['ref']!='sam/tp819-sunspec-battery802' or pr['head']['repo']['full_name']!=e['GITHUB_REPOSITORY'] or pr.get('draft') is not True:raise ValueError('not exact draft PR2')
    project=e.get('TP819_PROJECT','')
    if not re.fullmatch(r'tp819-ci-[0-9]+-[0-9]+',project):raise ValueError('invalid project')
    for k,suffix in (('TP819_LAB_DIR','stack'),('TP819_EVIDENCE','evidence')):
        if e.get(k)!=str(pathlib.Path(e['RUNNER_TEMP'])/project/suffix):raise ValueError('project path')
def local_files(p,source,fixture,expected,catalog,review):
    root=pathlib.Path(source)
    git=lambda *a:subprocess.check_output(['git','-C',str(root),*a],text=True).strip()
    if git('rev-parse','HEAD')!=p['candidate_commit'] or git('show','-s','--format=%T','HEAD')!=p['candidate_tree'] or git('status','--porcelain'):raise ValueError('source not exact clean approved tree')
    for k,path in [('fixture_sha256',fixture),('expected_sha256',expected),('catalog_sha256',catalog),('contract_review_sha256',review)]:
        if digest(path)!=p[k]:raise ValueError('mismatched '+k)
    c=json.loads(pathlib.Path(catalog).read_text())
    if c.get('id')!='sunspec' or c.get('version')!='2.0.0' or c.get('kind')!='service' or c.get('platform',{}).get('service_identifier')!='sunspec' or c.get('identity',{}).get('token_env')!='TP_PLUGIN_RUNTIME_TOKEN':raise ValueError('catalog scope')
    if c.get('platform',{}).get('service_plugin',{}).get('service_type')!=2:raise ValueError('service binding')
    if not isinstance(c.get('env_user'),dict) or set(c['env_user'])!=set(p['owner_config']):raise ValueError('catalog user field keys')
    for k,secret in {'SUNSPEC_OWNER_TENANT_ID':False,'SUNSPEC_OWNER_REFERENCE_SECRET':True,'SUNSPEC_OWNER_TARGET_JSON':True}.items():
        meta=c['env_user'][k]
        if meta.get('secret') is not secret or meta.get('required') is not True or 'default' in meta:raise ValueError('catalog metadata '+k)
    fixture=json.loads(pathlib.Path(fixture).read_text());target=json.loads(p['owner_config']['SUNSPEC_OWNER_TARGET_JSON'])
    if fixture.get('base_address')!=target['base_address'] or fixture.get('unit_id')!=target['unit_id'] or fixture.get('registers',[])[:2]!=[0x5375,0x6e53]:raise ValueError('fixture vs explicit target')
    expect=json.loads(pathlib.Path(expected).read_text())
    if not isinstance(expect,dict) or not expect or any(not isinstance(k,str) or type(v) not in (int,float) or not math.isfinite(v) for k,v in expect.items()):raise ValueError('expected fixture reading map')
def main():
    p=checked(json.loads(pathlib.Path(sys.argv[1]).read_text()))
    runtime_guard()
    local_files(p,*sys.argv[2:7])
    print('PASS exact reviewed candidate prerequisites; disposable Linux only')
if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,IndexError,OSError,subprocess.SubprocessError) as e:
        print('HOLD preflight:',str(e),file=sys.stderr);sys.exit(2)
