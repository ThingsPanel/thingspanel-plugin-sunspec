"""Candidate-only stock owner API phases. Refuses workstation/unreviewed pins.
Use the pinned lab_api.py unchanged; all unredacted files stay in runner private.
"""
import hashlib,json,math,os,pathlib,re,subprocess,sys,time
from preflight import checked,runtime_guard
runtime_guard()
PR=pathlib.Path(os.environ['TP819_LAB_DIR']).parent/'private'
P=checked(json.loads((PR/'pins.json').read_text()))
assert (PR/'scope-preflight.ok').read_text().strip()==P['candidate_commit']
from lab_api import api,init,credentials,login,save_private,read_private,secrets
EXPECTED=json.loads((PR/'fixture-expected.json').read_text())
PROJECT=os.environ['TP819_PROJECT']; STATE='sunspec-private.json'
def gate(s):print('PASS GATE '+s,flush=True)
def run(*args):return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=30)
def counters():
 x=json.loads(run('docker','exec',PROJECT+'-simulator','/app','--counts'))
 assert set(x)=={'connections','reads','rejected','non_fc03'} and all(type(v) is int and v>=0 for v in x.values());return x
def wait(fn,seconds=180):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  try:
   v=fn()
   if v:return v
  except (RuntimeError,TimeoutError,subprocess.SubprocessError):pass
  time.sleep(3)
 raise RuntimeError('bounded stock gate timeout')
def quiet(before,secs=25):
 time.sleep(secs);assert counters()==before
def tenant_id(admin,email):
 rows=api('GET','/api/v1/user',admin,query={'email':email,'page':1,'page_size':10})['list']
 hits=[x for x in rows if x.get('email')==email];assert len(hits)==1 and hits[0]['authority']=='TENANT_ADMIN'
 v=hits[0]['tenant_id'];assert re.fullmatch(r'[0-9a-f]{8}',v);return v
def fields(d,owner):
 # No environment option names guessed: reviewed map with few exact placeholders.
 m={'{tenant_id}':owner,'{fixture_ip}':P['fixture_ip'],'{fixture_port}':str(P['fixture_port']),'{owner_ref}':d['ref']}
 return {k:m.get(v,v) for k,v in P['owner_config'].items()}
def voucher(which,owner):
 v=dict(P[which])
 return {k:( {'{tenant_id}':owner,'{fixture_ip}':P['fixture_ip'],'{fixture_port}':P['fixture_port'],'{owner_ref}':read_private(STATE)['ref'],'{wrong_ref}':read_private(STATE)['wrong_ref']}.get(x,x) if isinstance(x,str) else x) for k,x in v.items()}
def config(t,name):
 v=api('POST','/api/v1/device/template',t,{'name':name,'description':'isolated synthetic SunSpec monitoring'})
 if isinstance(v,dict) and v.get('id'):tid=v['id']
 else:
  hits=[x for x in api('GET','/api/v1/device/template',t,query={'name':name,'page':1,'page_size':10})['list'] if x.get('name')==name];assert len(hits)==1;tid=hits[0]['id']
 for k in EXPECTED:api('POST','/api/v1/device/model/telemetry',t,{'device_template_id':tid,'data_identifier':k,'data_name':k,'data_type':'Number','unit':'','read_write_flag':'R','description':''})
 v=api('POST','/api/v1/device_config',t,{'name':name+' config','device_type':'1','protocol_type':'MQTT','device_conn_type':'B','device_template_id':tid});assert v.get('id');return v['id']
def access(t,pid,name,v):
 enc=json.dumps(v,separators=(',',':'));r=api('POST','/api/v1/service/access',t,{'name':name,'service_plugin_id':pid,'voucher':enc});assert r.get('id')
 rows=api('GET','/api/v1/service/access/list',t,query={'service_plugin_id':pid,'page':1,'page_size':100})['list'];hits=[x for x in rows if x['id']==r['id']];assert len(hits)==1 and json.loads(hits[0]['voucher'])==v;return r['id'],enc
def discover(t,enc):
 try:return api('GET','/api/v1/service/access/device/list',t,query={'voucher':enc,'page':1,'page_size':10}).get('list',[])
 except RuntimeError:return []
def bind(t,aid,cfg,found):
 proto=json.loads(found['protocol_config']);assert proto.get('remote_id')=='unit-1'
 ext=found['device_number'];proto['device_number']=ext
 d=api('POST','/api/v1/device/service/access/batch',t,{'service_access_id':aid,'device_list':[{'device_name':'SunSpec synthetic','device_number':ext,'device_config_id':cfg,'protocol_config':json.dumps(proto)}]})
 assert isinstance(d,list) and len(d)==1 and d[0].get('id');return d[0]
def same(x,v):return type(x) in (int,float) and math.isclose(x,v,rel_tol=0,abs_tol=1e-7)
def current(t,d):
 out=api('GET','/api/v1/telemetry/datas/current/'+d,t);assert isinstance(out,list)
 data={r.get('key'):r.get('value') for r in out if r.get('device_id')==d and r.get('ts') is not None}
 return all(same(data.get(k),v) for k,v in EXPECTED.items())
def history(t,d):
 end=int(time.time())
 for k,v in EXPECTED.items():
  out=api('GET','/api/v1/telemetry/datas/history',t,query={'device_id':d,'key':k,'start_time':end-600,'end_time':end+2})
  if not any(r.get('device_id')==d and r.get('key')==k and same(r.get('value'),v) for r in out):return False
 return True
def no_foreign_data(t,d):
 try:out=api('GET','/api/v1/telemetry/datas/current/'+d,t)
 except RuntimeError:out=[]
 assert not any(r.get('value') is not None and r.get('ts') is not None for r in (out or []) if isinstance(r,dict))
 for key in EXPECTED:
  end=int(time.time())
  try:out=api('GET','/api/v1/telemetry/datas/history',t,query={'device_id':d,'key':key,'start_time':end-600,'end_time':end+2})
  except RuntimeError:out=[]
  assert not any(r.get('value') is not None for r in (out or []) if isinstance(r,dict))
def no_secret(obj,st):
 s=json.dumps(obj,ensure_ascii=False);assert st['ref'] not in s and json.dumps(P['owner_config']['SUNSPEC_OWNER_TARGET_JSON'])[1:-1] not in s
admin,tenant=init()
phase=sys.argv[1]
if phase=='install':
 owner=tenant_id(admin,credentials()['tenant']['email']);st={'ref':secrets.token_hex(32),'wrong_ref':secrets.token_hex(32),'owner':owner}
 save_private(STATE,st);before=wait(counters,30);assert all(v==0 for v in before.values())
 req=fields(st,owner)
 cat=[x for x in api('GET','/api/v1/plugin/catalog',admin) if x.get('id')=='sunspec'];assert len(cat)==1 and not cat[0].get('installation')
 assert set(req)==set(cat[0]['fields']) and cat[0].get('version')=='1.0.0-lab.7700123'
 assert cat[0]['fields']['SUNSPEC_OWNER_REFERENCE_SECRET']['secret']
 assert not cat[0]['fields']['SUNSPEC_OWNER_TENANT_ID']['secret']
 assert cat[0]['fields']['SUNSPEC_OWNER_TARGET_JSON']['secret']
 assert all(v.get('required') is True for v in cat[0]['fields'].values())
 partial=dict(req);partial.pop('SUNSPEC_OWNER_TARGET_JSON')
 row=api('POST','/api/v1/plugin/installs',admin,{'plugin_id':'sunspec','config':partial},headers={'Idempotency-Key':'tp819-sunspec-install'})
 iid=row['id'];no_secret(row,st);assert row['state']=='pending_config' and 'SUNSPEC_OWNER_TARGET_JSON' not in row['secrets_set'];quiet(before);gate('missing target pending configuration zero wire')
 row=api('PUT','/api/v1/plugin/installs/'+iid+'/config',admin,{'config':{'SUNSPEC_OWNER_TARGET_JSON':req['SUNSPEC_OWNER_TARGET_JSON']}});no_secret(row,st);assert row['id']==iid
 def enabled():
  r=api('GET','/api/v1/plugin/installs/'+iid,admin)
  no_secret(r,st)
  if r['state'] in ('failed','disabled','error'):raise AssertionError('installation failed')
  return r if r['state']=='enabled' and r.get('health')=='ok' else None
 row=wait(enabled,300);assert set(row['secrets_set'])=={'SUNSPEC_OWNER_REFERENCE_SECRET','SUNSPEC_OWNER_TARGET_JSON'} and row['config']=={'SUNSPEC_OWNER_TENANT_ID':owner}
 led=json.loads(run('docker','exec','tp-agent-'+PROJECT,'cat','/run/agent/state/state.json.activation'))
 cid=led['instances']['sunspec']['container_id'];assert re.fullmatch(r'[0-9a-f]{64}',cid)
 x=json.loads(run('docker','inspect',cid))[0];assert x['State']['Running'] and x['Config']['User'] not in ('','root','0','0:0')
 assert x['Image']==run('docker','image','inspect',PROJECT+'-sunspec:local','--format','{{.Id}}').strip()
 assert x['HostConfig']['ReadonlyRootfs'] and 'ALL' in x['HostConfig']['CapDrop'] and not x['Mounts']
 e=dict(v.split('=',1) for v in x['Config']['Env'] if '=' in v);assert all(e.get(k)==v for k,v in req.items())
 st.update({'iid':iid,'cid':cid});save_private(STATE,st);quiet(before);gate('exact enabled rootless image and zero preaccess wire')
elif phase=='bind':
 st=read_private(STATE);owner=st['owner'];other={'email':'tp819-sunspec-other@example.invalid','password':'Aa9!'+secrets.token_hex(12)}
 api('POST','/api/v1/user',admin,{**other,'name':'SunSpec foreign synthetic','phone_number':'2025550101','remark':'isolated fixture'})
 ot=login(other);assert tenant_id(admin,other['email'])!=owner
 pid=api('GET','/api/v1/service/plugin/info',tenant,query={'service_identifier':'sunspec'})['id']
 form=api('GET','/api/v1/service/access/voucher/form',tenant,query={'service_plugin_id':pid});text=json.dumps(form);assert 'owner_reference' in text and 'own_device_authorized' in text and '"host"' not in text and 'SUNSPEC_OWNER_TARGET_JSON' not in text;no_secret(form,st);gate('owner voucher form excludes target and secrets')
 before=counters();bad=access(ot,pid,'foreign',voucher('foreign_voucher',owner))
 wrong=access(tenant,pid,'owner wrong reference',voucher('foreign_voucher',owner));opt=access(tenant,pid,'owner opt out',{'owner_reference':st['ref'],'own_device_authorized':False})
 assert not discover(tenant,wrong[1]) and not discover(tenant,opt[1]);quiet(before);gate('owner wrong reference and opt out no wire')
 assert not discover(ot,bad[1]);quiet(before);gate('foreign wrong authorization has no wire')
 # Exact copied reference in foreign tenant alone cannot cause upstream wire.
 copied=access(ot,pid,'foreign copied reference',voucher('voucher',owner))
 assert not discover(ot,copied[1]);quiet(before)
 target=json.loads(P['owner_config']['SUNSPEC_OWNER_TARGET_JSON']);ext='tp-'+hashlib.sha256(json.dumps(['sunspec',target['source_id'],'unit-1'],separators=(',',':')).encode()).hexdigest()[:28]
 # Try normal platform binding of the known generic ID in the foreign tenant.
 # API may accept a metadata row; neither that nor a callback grants target access.
 foreign_device=None
 try:
  foreign_device=bind(ot,copied[0],config(ot,'SunSpec foreign synthetic'),{'device_number':ext,'protocol_config':json.dumps({'remote_id':'unit-1','device_number':ext})})
 except RuntimeError:pass
 if foreign_device:
  quiet(before);no_foreign_data(ot,foreign_device['id']);api('DELETE','/api/v1/device/'+foreign_device['id'],ot)
 quiet(before);gate('foreign copied reference and forged binding no wire or telemetry')
 good=access(tenant,pid,'owned',voucher('voucher',owner))
 found=wait(lambda:next((r for r in discover(tenant,good[1]) if json.loads(r.get('protocol_config','{}')).get('remote_id')=='unit-1'),None))
 assert not found.get('is_bind');assert counters()['non_fc03']==0
 assert found['device_number']==ext and json.loads(found['protocol_config'])=={'remote_id':'unit-1','device_number':ext}
 # Authorized owner background polling may occur concurrently, so only assert
 # copied callback exposes no extra data (not a global counter delta).
 leaked=discover(ot,copied[1]);assert len(leaked)<=1 and all(h.get('device_number')==ext and json.loads(h['protocol_config'])==json.loads(found['protocol_config']) for h in leaked)
 d=bind(tenant,good[0],config(tenant,'SunSpec synthetic'),found);actual='svc-'+hashlib.sha256((owner+':'+good[0]+':'+found['device_number']).encode()).hexdigest()[:32];assert d['device_number']==actual and d['tenant_id']==owner and d['service_access_id']==good[0] and d['is_enabled']=='enabled' and d['activate_flag']=='active'
 try:api('GET','/api/v1/device/detail/'+d['id'],ot)
 except RuntimeError:pass
 else:raise AssertionError('foreign owner detail accessible')
 st.update({'device':d['id'],'access':good[0],'foreign':bad[0],'copied':copied[0],'wrong':wrong[0],'opt':opt[0],'other':other});save_private(STATE,st);gate('ordinary owner discovery binding and foreign denial')
elif phase=='readback':
 st=read_private(STATE);d=st['device'];ot=login(st['other'])
 wait(lambda:current(tenant,d));gate('actual current')
 wait(lambda:history(tenant,d));gate('actual history')
 wait(lambda:(lambda x:x.get('is_online')==1 and x.get('device_status')==1)(api('GET','/api/v1/device/online/status/'+d,tenant)));gate('actual online')
 no_foreign_data(ot,d);gate('foreign owner no current or history')
 s=counters();assert s['reads']>0 and s['non_fc03']==0;gate('independent FC03 counts and no nonread requests')
 api('DELETE','/api/v1/device/'+d,tenant)
 wait(lambda:api('GET','/api/v1/device',tenant,query={'service_access_id':st['access'],'page':1,'page_size':100})['total']==0,90)
 api('DELETE','/api/v1/service/access/'+st['access'],tenant)
 api('DELETE','/api/v1/service/access/'+st['wrong'],tenant);api('DELETE','/api/v1/service/access/'+st['opt'],tenant)
 rows=api('GET','/api/v1/service/access/list',tenant,query={'service_plugin_id':api('GET','/api/v1/service/plugin/info',tenant,query={'service_identifier':'sunspec'})['id'],'page':1,'page_size':100})['list'];assert not any(x.get('id')==st['access'] for x in (rows or []))
 api('DELETE','/api/v1/service/access/'+st['foreign'],ot);api('DELETE','/api/v1/service/access/'+st['copied'],ot);time.sleep(35);quiet(counters(),25);gate('unbind and access revoke no subsequent reads')
 ep='/api/v1/plugin/installs/'+st['iid'];api('POST',ep+'/disable',admin,{})
 wait(lambda:(lambda r:r['desired']=='disabled' and r['state']=='installed')(api('GET',ep,admin)),90)
 assert not run('docker','ps','-q','--filter','id='+st['cid']).strip();gate('normal disable and no running candidate')
 for args in [['docker','compose','logs','--no-color','backend'],['docker','logs','tp-agent-'+PROJECT]]:
  no_secret(run(*args),st)
 gate('backend Agent logs do not contain fixture secrets')
else:raise ValueError('unknown phase')
