"""Offline command fixtures only; never touch Docker, sysctl, iptables."""
import copy,json,unittest
from apply_candidate_peer_fence import FenceFailure,ensure_bridge_filter,resolve_peers

project='tp819-ci-123-1';net=project+'_thingspanel_network';nid='a'*64
ids={'candidate':'b'*64,'backend':'c'*64,'broker-owner':'d'*64,'mosquitto':'e'*64,'simulator':'f'*64}
image='sha256:'+'1'*64
def fixture_data():
    def container(role,ip,aliases=()):
        return {'Id':ids[role],'Name':'/'+(project+'-simulator' if role=='simulator' else project+'-'+role+'-1'),
        'State':{'Running':True},'Image':image,'Config':{'User':'10001:10001','Labels':{'com.docker.compose.project':project,'com.docker.compose.service':role}},
        'HostConfig':{'ReadonlyRootfs':True,'CapDrop':['ALL'],'PortBindings':{}},
        'NetworkSettings':{'Networks':{net:{'IPAddress':ip,'Aliases':list(aliases),'NetworkID':nid}}}}
    data={k:container(k,ip,aliases) for k,ip,aliases in [('candidate','172.31.219.10',[]),('backend','172.31.219.11',['backend']),('broker-owner','172.31.219.12',['mosquitto']),('simulator','172.31.219.240',[])]}
    data['mosquitto']=container('mosquitto','',[])
    data['mosquitto']['NetworkSettings']['Networks']={}
    data['mosquitto']['HostConfig']['NetworkMode']='container:'+ids['broker-owner']
    return data
def fake_run(data):
    def run(label,*args):
        if args[:3]==('docker','network','inspect'):
            return json.dumps([{'Name':net,'Driver':'bridge','Id':nid,'EnableIPv6':False,'IPAM':{'Config':[{'Subnet':'172.31.219.0/24','Gateway':'172.31.219.1'}]}}])
        if args[:4]==('docker','compose','ps','-q'):
            return ids[args[-1]]
        if args[:3]==('docker','image','inspect'):return image
        if args[:2]==('docker','inspect'):
            role=next((k for k,v in ids.items() if v==args[-1]),'simulator')
            return json.dumps([data[role]])
        raise AssertionError('unexpected command')
    return run
class TestPeerFence(unittest.TestCase):
    def test_owner_shared_namespace_not_mosquitto_ip(self):
        src,peers=resolve_peers(fake_run(fixture_data()),project,{'cid':ids['candidate']},{'fixture_ip':'172.31.219.240','fixture_port':15020})
        self.assertEqual(src,'172.31.219.10');self.assertEqual(peers,[('172.31.219.11',9999),('172.31.219.12',1883),('172.31.219.240',15020)])
    def test_fences_reject_namespace_alias_target_and_rootless(self):
        for label,mut in [
            ('mosquitto-namespace',lambda d:d['mosquitto']['HostConfig'].update(NetworkMode='bridge')),
            ('broker-owner-alias',lambda d:d['broker-owner']['NetworkSettings']['Networks'][net].update(Aliases=['other'])),
            ('fixture-ip',lambda d:d['simulator']['HostConfig'].update(PortBindings={'15020/tcp':[{}]})),
            ('candidate-rootless',lambda d:d['candidate']['Config'].update(User='root')),
            ('candidate-network',lambda d:d['candidate']['NetworkSettings']['Networks'][net].update(IPAddress='8.8.8.8')),
        ]:
            data=fixture_data();mut(data)
            with self.subTest(label=label),self.assertRaisesRegex(FenceFailure,label):
                resolve_peers(fake_run(data),project,{'cid':ids['candidate']},{'fixture_ip':'172.31.219.240','fixture_port':15020})
    def test_bridge_already_one_no_mutation(self):
        calls=[];ensure_bridge_filter(lambda *a:'1',lambda *a:calls.append(a));self.assertEqual(calls,[])
    def test_bridge_zero_enable_and_readback(self):
        calls=[];values=iter(['0','1']);ensure_bridge_filter(lambda *a:next(values),lambda *a:calls.append(a))
        self.assertEqual(calls,[('bridge-filter-enable','sysctl','-w','net.bridge.bridge-nf-call-iptables=1')])
    def test_bridge_missing_load_and_readback(self):
        calls=[];values=iter([FenceFailure('bridge-filter-read'),'0','1'])
        def read(*a):
            v=next(values)
            if isinstance(v,Exception):raise v
            return v
        ensure_bridge_filter(read,lambda *a:calls.append(a))
        self.assertEqual([x[0] for x in calls],['bridge-filter-modprobe','bridge-filter-enable'])
    def test_bridge_unavailable_or_unchanged_fail_closed(self):
        with self.assertRaisesRegex(FenceFailure,'bridge-filter-modprobe'):
            ensure_bridge_filter(lambda *a:(_ for _ in ()).throw(FenceFailure('bridge-filter-read')),lambda *a:(_ for _ in ()).throw(FenceFailure(a[0])))
        values=iter(['0','0'])
        with self.assertRaisesRegex(FenceFailure,'bridge-filter-readback'):
            ensure_bridge_filter(lambda *a:next(values),lambda *a:None)
if __name__=='__main__':unittest.main()
