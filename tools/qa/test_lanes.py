"""Offline tests of lanes.py's file helpers (no game, no Windows): python3 -I tools/qa/test_lanes.py

T2_TEST_DIR points at a temporary folder that plays the lanes; nothing outside it is touched except
results/lanes/, which keep_evidence writes to (the test redirects RESULTS too)."""
import json, os, shutil, sys, tempfile, unittest

TMP = tempfile.mkdtemp()
os.environ['T2_TEST_DIR'] = TMP
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes   # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='') as f:
        f.write(text)


class Lanes(unittest.TestCase):
    def setUp(self):
        self.lane = os.path.join(TMP, 'host')
        shutil.rmtree(self.lane, ignore_errors=True)
        self.results = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.results, True)
        self.old_results, lanes.RESULTS = lanes.RESULTS, self.results
        self.addCleanup(setattr, lanes, 'RESULTS', self.old_results)
        write(f'{self.lane}/T2MPFix.ini', '[T2MPFix]\nsend_fix=1\nrecv_fix=1\nsteer_fix=1\ntelemetry=1\n'
                                         'damage_fix=0\n[qa]\nenable=1\n')
        write(f'{self.lane}/dinput.dll', 'dll bytes')
        write(f'{self.lane}/cam_mod.ini', ';comment\r\nfm_path .\\FMs\r\nfm t2mpfix_test\r\n')
        write(f'{self.lane}/FMs/t2mpfix_test/miss1.mis', 'm1')
        write(f'{self.lane}/FMs/t2mpfix_test/strings/missflag.str', 'flags')

    def test_mode_of(self):
        self.assertEqual(lanes.mode_of({'send_fix': '1', 'recv_fix': '1', 'steer_fix': '1'}), 'fixed')
        self.assertEqual(lanes.mode_of({'send_fix': '0', 'recv_fix': '0', 'steer_fix': '0'}), 'stock')
        self.assertEqual(lanes.mode_of({'send_fix': '0', 'recv_fix': '1', 'steer_fix': '0'}), 'recv_only')
        self.assertEqual(lanes.mode_of({'send_fix': '1', 'recv_fix': '1', 'steer_fix': '0'}), 'custom')   # STEER=0
        self.assertEqual(lanes.mode_of({'send_fix': '1', 'recv_fix': '0', 'steer_fix': '0'}), 'send_only')
        self.assertEqual(lanes.mode_of({'send_fix': '0', 'recv_fix': '0', 'steer_fix': '1'}), 'steer_only')
        self.assertEqual(lanes.mode_of({'recv_fix': '1'}), 'recv_only')       # a missing key reads as 0

    def test_lane_info(self):
        info = lanes.lane_info('host')
        self.assertEqual(info['mode'], 'fixed')
        self.assertEqual(info['ini']['damage_fix'], '0')
        self.assertEqual(info['fm'], 't2mpfix_test')
        self.assertEqual(info['dll_sha256'], lanes.sha256(f'{self.lane}/dinput.dll'))
        self.assertEqual(len(info['fm_sha256']), 64)
        h = info['fm_sha256']
        write(f'{self.lane}/FMs/t2mpfix_test/miss1.mis', 'm1 changed')
        self.assertNotEqual(lanes.lane_info('host')['fm_sha256'], h)         # content counts
        write(f'{self.lane}/cam_mod.ini', ';fm_path .\\FMs\n;fm TheDarkMansion\n')
        info = lanes.lane_info('host')
        self.assertIsNone(info['fm'])
        self.assertIsNone(info['fm_sha256'])

    def test_fm_sha256_ignores_what_the_game_writes(self):
        fm = f'{self.lane}/FMs/t2mpfix_test'
        write(f'{fm}/SHA256SUMS', f'{lanes.sha256(fm + "/miss1.mis")}  ./miss1.mis\n'
                                  f'{lanes.sha256(fm + "/strings/missflag.str")}  ./strings/missflag.str\n')
        h, extra = lanes.fm_sha256(fm)
        self.assertEqual(extra, [])
        write(f'{fm}/saves/current.sav', 'the game wrote this')        # not part of the build
        self.assertEqual(lanes.fm_sha256(fm), (h, ['saves/current.sav']))
        self.assertEqual(lanes.lane_info('host')['fm_sha256'], h)
        self.assertEqual(lanes.lane_info('host')['fm_extra_files'], ['saves/current.sav'])
        write(f'{fm}/miss1.mis', 'another build')                       # a listed file changed: another hash
        self.assertNotEqual(lanes.fm_sha256(fm)[0], h)
        write(f'{fm}/miss1.mis', 'm1')
        os.remove(f'{fm}/strings/missflag.str')                          # a listed file missing: another hash
        self.assertNotEqual(lanes.fm_sha256(fm)[0], h)

    def test_tree_sha256_names_count(self):
        a, b = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, a)
        self.addCleanup(shutil.rmtree, b)
        write(f'{a}/x/one', 'same')
        write(f'{b}/y/one', 'same')
        self.assertNotEqual(lanes.tree_sha256(a), lanes.tree_sha256(b))
        write(f'{b}/x/one', 'same')
        os.remove(f'{b}/y/one')
        self.assertEqual(lanes.tree_sha256(a), lanes.tree_sha256(b))

    def test_keep_evidence(self):
        self.assertIsNone(lanes.keep_evidence('host'))                        # nothing to keep
        write(f'{self.lane}/qa_status.txt', 'status')
        self.assertIsNone(lanes.keep_evidence('host'))                        # a status file alone isn't a run
        write(f'{self.lane}/T2MPFix.log', 'T2MPFix 0.3\n')
        write(f'{self.lane}/T2MPFix_tel.csv', 'L,1,2,3,4,5,6\n')
        write(f'{self.lane}/crash.dmp', 'dump')
        kept = lanes.keep_evidence('host')
        self.assertTrue(kept.startswith(os.path.join(self.results, 'lanes')))
        self.assertTrue(os.path.basename(kept).endswith('_host'))
        self.assertEqual(sorted(os.listdir(kept)), ['T2MPFix.log', 'T2MPFix_tel.csv', 'crash.dmp', 'meta.json',
                                                    'qa_status.txt'])
        for fn in lanes.EVIDENCE:
            self.assertFalse(os.path.exists(f'{self.lane}/{fn}'), fn)           # moved, so setup has nothing to delete
        meta = json.load(open(os.path.join(kept, 'meta.json')))
        self.assertEqual(meta['host']['mode'], 'fixed')
        self.assertEqual(meta['host']['fm'], 't2mpfix_test')
        # a second run with the same file time gets its own folder
        write(f'{self.lane}/T2MPFix.log', 'again\n')
        os.utime(f'{self.lane}/T2MPFix.log', (os.path.getmtime(os.path.join(kept, 'T2MPFix.log')),) * 2)
        kept2 = lanes.keep_evidence('host')
        self.assertNotEqual(kept, kept2)
        self.assertEqual(open(os.path.join(kept, 'T2MPFix.log')).read(), 'T2MPFix 0.3\n')


if __name__ == '__main__':
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
