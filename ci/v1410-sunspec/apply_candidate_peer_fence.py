"""Exact candidate-only intra-project forward egress allowlist, no production use."""
import json,os,pathlib,subprocess,sys,ipaddress
from preflight import runtime_guard,checked
runtime_guard()
root=pathlib.Path(os.environ['TP819_LAB_DIR']);p=checked(json.loads((root.parent/'private/pins.json').read_text()))
st=json.loads((root/'sunspec-private.json').read_text());proj=os.environ['TP819_PROJECT'];net=proj+'_thingspanel_network'
def run(*a):return subprocess.check_output(a,text=True,stderr=subprocess.DEVNULL,timeout=30).strip()
def call(*a):subprocess.run(a,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
n=json.loads(run('docker','network','inspect',net))[0]
assert n['Name']==net and n['IPAM']['Config'][0]['Subnet']=='172.31.219.0/24' and not n.get('EnableIPv6')
assert run('sysctl','-n','net.bridge.bridge-nf-call-iptables')=='1'
def inspect(cid):
 x=json.loads(run('docker','inspect',cid))[0]
 ip=x['NetworkSettings']['Networks'][net]['IPAddress'];assert ipaddress.ip_address(ip) in ipaddress.ip_network('172.31.219.0/24')
 return x,ip
x,src=inspect(st['cid']);assert x['State']['Running'] and x['Image']==run('docker','image','inspect',proj+'-sunspec:local','--format','{{.Id}}')
peers=[]
for service,port in [('backend',9999),('mosquitto',1883)]:
 cid=run('docker','compose','ps','-q',service);assert cid
 if service=='mosquitto':cid=run('docker','compose','ps','-q','broker-owner')
 y,ip=inspect(cid);assert y['State']['Running'];peers.append((ip,port))
y,ip=inspect(proj+'-simulator');assert ip==p['fixture_ip'];peers.append((ip,p['fixture_port']))
assert len({ip for ip,_ in peers})==3 and src not in {ip for ip,_ in peers}
tag=proj+'-sun-peer'; chain='SUN'+str(os.getpid())
assert len(chain)<28
call('iptables','-N',chain)
for ip,port in peers:call('iptables','-A',chain,'-d',ip,'-p','tcp','--dport',str(port),'-j','ACCEPT')
call('iptables','-A',chain,'-d','172.31.219.0/24','-m','conntrack','--ctstate','ESTABLISHED,RELATED','-j','ACCEPT')
call('iptables','-A',chain,'-j','REJECT')
call('iptables','-I','DOCKER-USER','-s',src,'-m','comment','--comment',tag,'-j',chain)
call('iptables','-C','DOCKER-USER','-s',src,'-m','comment','--comment',tag,'-j',chain)
for ip,port in peers:call('iptables','-C',chain,'-d',ip,'-p','tcp','--dport',str(port),'-j','ACCEPT')
call('iptables','-C',chain,'-j','REJECT')
(root.parent/'private/peer-fence.json').write_text(json.dumps({'source':src,'tag':tag,'chain':chain}))
print('PASS exact candidate peer fence installed before owner access; rules present, actual wire evidence required')
