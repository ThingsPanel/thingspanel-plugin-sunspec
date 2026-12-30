import pathlib,tempfile,unittest
from verify_runtime_licenses import tree,compare,source_expected,sha

class TestLicenseClosure(unittest.TestCase):
    def test_exact_source_mapping(self):
        root=pathlib.Path(__file__).resolve().parents[2]
        src=source_expected(root)
        self.assertEqual(len(src),53)
        self.assertIn('first-party/LICENSE_SCOPE.json',src)
        self.assertIn('third-party/licenses/github.com/thingspanel/device-connector-sdk-go@v1.1.0/LICENSE',src)
        self.assertIn('sunspec-models/model_802.json',src)
    def test_match_and_fail_closed(self):
        source={'first-party/LICENSE':'a'}
        tool={'go-toolchain/LICENSE':'b','go-toolchain/PATENTS':'c'}
        compare({**source,**tool},source,tool)
        for invalid in [source,{**source,**tool,'extra':'x'},{**source,**tool,'go-toolchain/PATENTS':'different'}]:
            with self.assertRaises(AssertionError):compare(invalid,source,tool)
    def test_modes_tree_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);a=root/'dir';a.mkdir(mode=0o755);a.chmod(0o755);f=a/'LICENSE';f.write_text('synthetic bytes');f.chmod(0o644)
            self.assertEqual(tree(root),{'dir/LICENSE':sha(f)})
            f.chmod(0o600)
            with self.assertRaises(AssertionError):tree(root)
            f.chmod(0o644);(root/'link').symlink_to(f)
            with self.assertRaises(AssertionError):tree(root)
if __name__=='__main__':unittest.main()
