#!/usr/bin/env python3
"""congest.py's bar and table, on made-up rows (no game, no relay)."""
import os, sys, tempfile, unittest
os.environ.setdefault('T2_TEST_DIR', '/nonexistent')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import congest


def row(link='off', frozen=10.0, lag=400.0, dropped=False, ctl='rate=4000', way='U'):
    return {'ctl': ctl, 'link': link, 'way': way, 'frozen': frozen, 'lag': lag, 'freeze': 0, 'jumps': 0, 'full': 1.0, 'kb': 2.0, 'copies': 3.0, 'dropped': dropped, 'error': None}


class Bar(unittest.TestCase):
    def test_edges(self):
        off = [row()]
        for on, want in (((12.0, 480.0), 'ok'), ((12.1, 480.0), 'MISSED: frozen'), ((12.0, 480.1), 'MISSED: lag'), ((13.0, 500.0), 'MISSED: frozen, lag'),
                         ((None, 400.0), 'MISSED: frozen'), ((1.0, None), 'MISSED: lag')):
            self.assertEqual(congest.verdict(off, [row('on', *on)]), want)
        self.assertEqual(congest.verdict([row(), row()], [row('on'), row('on', dropped=True)]), 'MISSED: dropped')

    def test_only_where_off_works(self):
        for off, want in ((row(frozen=50.0, lag=1500.0), 'MISSED: frozen, lag'), (row(frozen=50.1), 'off fails'), (row(lag=1500.1), 'off fails'),
                          (row(dropped=True), 'off fails'), (row(frozen=None), 'off fails'), (row(lag=None), 'off fails')):
            self.assertEqual(congest.verdict([off], [row('on', 99.0, 9000.0)]), want)
        self.assertEqual((congest.verdict([], [row('on')]), congest.verdict([row()], [])), ('no data', 'no data'))
        self.assertEqual(congest.verdict([row(), row()], [row('on')]), 'runs missing')

    def test_drops_count_against_the_side_that_has_more(self):
        self.assertEqual(congest.verdict([row(), row(), row(dropped=True)], [row('on', dropped=True)] * 3), 'MISSED: dropped')
        self.assertEqual(congest.verdict([row(), row(dropped=True)], [row('on'), row('on', dropped=True)]), 'ok')
        self.assertEqual(congest.verdict([row(dropped=True)] * 2, [row('on', 99.0)] * 2), 'off fails')

    def test_medians(self):
        self.assertEqual(congest.verdict([row(frozen=0.0), row(frozen=20.0)], [row('on', 11.0), row('on', 13.0)]), 'ok')
        self.assertEqual(congest.verdict([row(frozen=0.0), row(frozen=20.0)], [row('on', 12.0), row('on', 13.0)]), 'MISSED: frozen')

    def test_a_stuck_bot_is_no_result(self):
        a = {'frozen_moving_pct': 0.0, 'lag_ms_p95': 371.0, 'freeze_max_ms': 12, 'jumps_gt3': 0}
        self.assertEqual(congest.moving(a | {'warnings': []}), (a | {'warnings': []}, False))
        self.assertEqual(congest.moving({'error': 'x'}), ({'error': 'x'}, False))
        w = {'warnings': ['sender barely moved: this run proves nothing']}
        self.assertEqual(congest.moving(a | w), ({'jumps_gt3': 0} | w, True))
        stuck = row('on', None, None) | {'stuck': True}
        self.assertEqual(congest.verdict([row(), row()], [stuck, stuck]), 'no data')
        self.assertEqual(congest.verdict([row(), row()], [stuck, row('on')]), 'ok')
        self.assertEqual(congest.verdict([row(frozen=None, lag=None) | {'stuck': True}], [row('on')]), 'no data')
        self.assertEqual(congest.verdict([row(frozen=None, lag=None)], [row('on')]), 'off fails')

    def test_table(self):
        good, bad = [row(), row('on')], [row(way='D'), row('on', 30.0, way='D')]
        self.assertTrue(congest.table(good)[1])
        lines, met = congest.table(good + bad)
        self.assertFalse(met)
        self.assertEqual([l.split('|')[-2].strip() for l in lines[2:]], ['', 'ok', '', 'MISSED: frozen'])
        self.assertFalse(congest.table(good + [row(ctl='rate=1')])[1])                                  # a phase one side never reached
        self.assertFalse(congest.table([row(frozen=90.0), row('on')])[1])                               # nothing judged is no pass
        self.assertTrue(congest.table(good + [row(frozen=90.0, way='D'), row('on', way='D')])[1])

        self.assertFalse(congest.table(good + [row(way='D'), row(way='D'), row('on', way='D')])[1])     # one run on, two off

    def test_every_run_is_in_the_table(self):
        lines, met = congest.table([row(), row(frozen=11.0), row('on'), row('on', 30.0)])
        self.assertIn('| 10.0 / 11.0 |', lines[2])
        self.assertIn('| 2 | 3.0 / 3.0 |', lines[3])
        self.assertFalse(met)                                       # 20 on average against 10.5
        self.assertIn('| gone |', congest.table([row(), row('on', None, dropped=True)])[0][3])


class Runs(unittest.TestCase):
    def test_a_failed_run_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(congest.failed(d), ['no run.txt'])
            for text, want in (('x\nsession and quit normal: True\n', []), ('FAIL phase "a" never began\nsession and quit normal: True\n', ['FAIL phase "a" never began']),
                               ('session and quit normal: False\n', ['no normal quit'])):
                with open(f'{d}/run.txt', 'w') as f:
                    f.write(text)
                self.assertEqual(congest.failed(d), want)

    def test_last_row(self):
        with tempfile.TemporaryDirectory() as d:
            for text, want in (('L,5.5,1,2\nM,7.25,3,mark a,b\n', 7.25), ('', 0)):
                with open(f'{d}/tel.csv', 'w') as f:
                    f.write(text)
                self.assertEqual(congest.last_row(f'{d}/tel.csv'), want)

    def test_order(self):
        self.assertEqual(congest.order(3), [('on', 'off'), ('off', 'on'), ('on', 'off')])

    def test_the_log_says_which(self):
        with tempfile.TemporaryDirectory() as d:
            for active, want in (('send_fix recv_fix steer_fix link_fix damage_fix', 'on'), ('send_fix recv_fix steer_fix damage_fix', 'off')):
                with open(f'{d}/client1_T2MPFix.log', 'w') as f:
                    f.write(f'[1.0] link_fix: off in T2MPFix.ini\n[2.0] active: {active}\n')
                self.assertEqual(congest.link_of(d), want)

    def test_mean_copies(self):
        with tempfile.TemporaryDirectory() as d:
            for text, want in (('C,1.0,5,8fe,70,67,0,3\nR,1.0,1\nC,250.0,5,8fe,70,67,0,0\n', 1.5), ('R,1.0,1\n', None)):
                with open(f'{d}/tel.csv', 'w') as f:
                    f.write(text)
                self.assertEqual(congest.mean_copies(f'{d}/tel.csv'), want)

    def test_every_phase_of_a_plan_differs(self):       # relay.ps1 logs a phase only when its settings change
        for plan in congest.PLANS.values():
            self.assertEqual(len(set(plan)), len(plan))


if __name__ == '__main__':
    unittest.main()
