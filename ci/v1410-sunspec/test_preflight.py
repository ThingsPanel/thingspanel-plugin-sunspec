import copy,json,os,pathlib,unittest
from unittest.mock import patch
from preflight import checked,runtime_guard
class TestPreflight(unittest.TestCase):
    def hold(self):return json.loads((pathlib.Path(__file__).parent/'pins.HOLD.json').read_text())
    def approved_fixture_for_validator_only(self):
        p=self.hold()
        p.update({'state':'REVIEWED_STOCK_CANDIDATE','candidate_commit':'a'*40,'candidate_tree':'b'*40,
          **{k:'c'*64 for k in ['contract_review_sha256','fixture_sha256','expected_sha256','catalog_sha256']},
          'owner_config':{'SUNSPEC_OWNER_TENANT_ID':'{tenant_id}','SUNSPEC_OWNER_REFERENCE_SECRET':'{owner_ref}',
              'SUNSPEC_OWNER_TARGET_JSON':json.dumps({'source_id':'lab-sunspec-802','host':'172.31.219.240','port':15020,'unit_id':1,'base_address':40000,'timeout_ms':1000,'max_registers':125})},
          'voucher':{'owner_reference':'{owner_ref}','own_device_authorized':True},
          'foreign_voucher':{'owner_reference':'{wrong_ref}','own_device_authorized':True}})
        return p
    def test_current_hold(self):
        with self.assertRaisesRegex(ValueError,'HOLD'):checked(self.hold())
    def test_workstation_refused(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaisesRegex(ValueError,'not disposable'):runtime_guard()
    def test_missing_contract(self):
        p=self.hold();p['state']='REVIEWED_STOCK_CANDIDATE'
        with self.assertRaises(ValueError):checked(p)
    def test_exact_explicit_shapes(self):
        p=self.approved_fixture_for_validator_only()
        self.assertEqual(checked(p),p)
        for wrong in ('example.com','127.0.0.1','172.31.219.241'):
            q=copy.deepcopy(p);t=json.loads(q['owner_config']['SUNSPEC_OWNER_TARGET_JSON']);t['host']=wrong;q['owner_config']['SUNSPEC_OWNER_TARGET_JSON']=json.dumps(t)
            with self.assertRaises(ValueError):checked(q)
        q=copy.deepcopy(p);q['voucher']['host']='172.31.219.240'
        with self.assertRaises(ValueError):checked(q)
        q=copy.deepcopy(p);q['voucher']['own_device_authorized']=1
        with self.assertRaises(ValueError):checked(q)
        q=copy.deepcopy(p);q['candidate_commit']='bad'
        with self.assertRaises(ValueError):checked(q)
if __name__=='__main__':unittest.main()
