"""Offline tests of fm_table.py (no game): python3 -I tools/qa/test_fm_table.py"""
import contextlib, io, json, os, shutil, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fm_table   # noqa: E402

# every value distinct, so a column that shows another key's value is caught
WIN = {'seconds': 9.6, 'sender_travelled': 12.3, 'warning': None, 'path_dev_p95': 0.512, 'path_dev_max': 1.75,
       'frames_off_path_gt1': 4, 'jumps_gt3': 1, 'freeze_max_ms': 250, 'freezes_gt200': 2, 'lag_ms_p95': 140.0,
       'rest_frames': 30, 'rest_err_p95': 0.05, 'rest_err_max': 0.08, 'sends_per_s': 15.9, 'heartbeats_per_s': 14.7,
       'relobj_seconds': 7.3, 'sends_relobj_per_s': 0.3, 'fixed_frames': 800, 'rest_stop_err_max': 0.061,
       'fallback_frames': 3}


def target(zone, k, label, ok=True, mark=True):
    return {'zone': zone, 'label': label, 'ok': ok, 'mark': f'tm_{zone}_{k}' if mark else None}


class Table(unittest.TestCase):
    def test_rows(self):
        stock = ('stock', {'windows': {'tm_E_1': dict(WIN, warning='sender barely moved: this run proves nothing',
                                                       rest_frames=0)}},
                 [target('E', 1, 'ride E1'), target('PT', 0, 'ride the platform', ok=False)])
        fixed = ('fixed', {'windows': {'tm_E_1': WIN, 'tm_PT_0': {'error': 'no frames in this window'}}},
                 [target('E', 1, 'ride E1'), target('PT', 0, 'ride the platform')])
        t = fm_table.rows([stock, fixed])
        self.assertEqual([(r[0], r[2]) for r in t], [('E', 'fixed'), ('E', 'stock'), ('PT', 'fixed'), ('PT', 'stock')])
        e_fixed, e_stock, pt_fixed, pt_stock = t
        col = {c: i for i, c in enumerate(fm_table.COLS)}
        self.assertEqual(len(e_fixed), len(fm_table.COLS))
        want = {'local': 'PASS', 's': '9.6', 'moved': '12.3', 'path_dev p95/max': '0.51/1.75', '>1 off': '4',
                'jumps': '1', 'freeze max (≥200)': '250 (2)', 'lag_ms p95': '140', 'rest p95/max': '0.05/0.08',
                'S/s': '15.9', 'H/s': '14.7', 'relobj s': '7.3', 'S/s on relobj': '0.3', 'fixed': '800', 'note': '',
                'worst stop': '0.061', 'fallback': '3', 'run': ''}
        self.assertEqual({c: e_fixed[col[c]] for c in want}, want)
        # two runs of one mode: the run column tells them apart, rows ordered by it
        two = fm_table.rows([('fixed', {'windows': {'tm_E_1': WIN}}, [target('E', 1, 'r')], 'run_b'),
                             ('fixed', {'windows': {'tm_E_1': dict(WIN, rest_stop_err_max=None)}},
                              [target('E', 1, 'r')], 'run_a')])
        self.assertEqual([(r[col['run']], r[col['worst stop']]) for r in two], [('run_a', '–'), ('run_b', '0.061')])
        old = {k: v for k, v in WIN.items() if k not in ('rest_stop_err_max', 'fallback_frames')}   # an older summary
        self.assertEqual(fm_table.rows([('fixed', {'windows': {'tm_E_1': old}}, [target('E', 1, 'r')])])[0][col['fallback']], '–')
        self.assertEqual(fm_table.run_name('results/20261209_195313_fm_fixed/'), '20261209_195313_fm_fixed')
        self.assertEqual(fm_table.rows([('x', {'windows': {'tm_E_1': dict(WIN, sends_relobj_per_s=None)}},
                                         [target('E', 1, 'r')])])[0][col['S/s on relobj']], '–')
        self.assertEqual(e_stock[col['rest p95/max']], '–')                 # no rest frames
        self.assertIn('barely moved', e_stock[col['note']])
        self.assertEqual(pt_fixed[col['note']], 'no frames in this window')  # a reason, not an empty cell
        self.assertEqual(pt_stock[col['note']], 'no window for this mark in summary.json')
        self.assertEqual(pt_stock[col['local']], 'FAIL')
        self.assertEqual(len(pt_stock), len(fm_table.COLS))

    def test_lift_rows(self):
        lw = dict(WIN, lift_frames=1200, lift_objs=[77], lift_desync_p50=1.234, lift_desync_max=4.5, lift_shift_ms=-850,
                  lift_shift_err=0.07, path_dev_rel_p95=0.11, path_dev_rel_max=0.22, target_dev_rel_p95=0.33,
                  target_dev_rel_max=0.44, aim_err_rel_p95=0.55, aim_err_rel_max=0.66, hb_rel_vz_max=6.5,
                  lift_moving_s=12.34, sends_lift_moving_per_s=15.67)
        runs = [('stock', {'windows': {'tm_E_1': lw, 'tm_D_3': WIN, 'tm_D_4': dict(WIN, lift_frames=0, lift_objs=[])}},
                 [target('D', 3, 'door'), target('D', 4, 'door 2'), target('E', 1, 'ride E1')]),
                ('fixed', {'windows': {'tm_E_1': dict(lw, lift_shift_ms=None, lift_desync_p50=None)}},
                 [target('E', 1, 'ride E1')])]
        t = fm_table.lift_rows(runs)
        self.assertEqual([(r[0], r[2]) for r in t], [('E', 'fixed'), ('E', 'stock')])   # no row without lift frames
        col = {c: i for i, c in enumerate(fm_table.LIFT_COLS)}
        want = {'lift frames': '1200', 'lift': '77', 'desync p50/max': '1.23/4.50', 'shift ms (err)': '-850 (0.07)',
                'path_dev p95/max': '0.51/1.75', 'path_dev_rel p95/max': '0.11/0.22',
                'target_dev_rel p95/max': '0.33/0.44',
                'aim_err_rel p95/max': '0.55/0.66', 'hb |vz| max': '6.50',
                'S/s while the lift moves (s)': '15.7 (12.3)'}
        self.assertEqual({c: t[1][col[c]] for c in want}, want)
        self.assertEqual((t[0][col['shift ms (err)']], t[0][col['desync p50/max']]), ('–', '–/4.50'))
        new_keys = ('lift_moving_s', 'sends_lift_moving_per_s')
        short = lw | {'lift_moving_s': 0.2, 'sends_lift_moving_per_s': None}
        older = {k: v for k, v in lw.items() if k not in new_keys}
        old = fm_table.lift_rows([('stock', {'windows': {'tm_E_1': w}}, [target('E', 1, 'ride E1')])
                                  for w in (short, older)])
        # too short a motion for a rate; a JSON from before item 4
        self.assertEqual([r[col['S/s while the lift moves (s)']] for r in old], ['– (0.2)', '– (–)'])
        self.assertEqual(len(t[0]), len(fm_table.LIFT_COLS))

    def test_facing_rows(self):
        fw = dict(WIN, facing_err_p95=1.25, facing_err_max=12.0, facing_rest_err_p95=None, facing_rest_err_max=None,
                  facing_aim_err_p95=0.0, facing_aim_err_max=3.5, mode_frames=300, mode_mismatch_frames=12,
                  mode_mismatch_max_ms=180, mode_mismatch_pairs={'1->0': 12, '6->0': 2},
                  mode_true_s={'0': 3.0, '1': 1.25}, mode_shown_s={'0': 5.0}, mode_changes=4, mode_missed=2,
                  mode_missed_by={'1': 1, '6': 1}, mode_lag_ms_p50=16.0, mode_lag_ms_max=48.0)
        runs = [('stock', {'facing_lag_ms': 25, 'windows': {'tm_C_3': fw, 'tm_D_3': WIN}},
                 [target('D', 3, 'walk'), target('C', 3, 'crouch walk')]),
                ('fixed', {'facing_lag_ms': 125, 'windows': {'tm_C_3': dict(fw, mode_mismatch_pairs={},
                                                                             mode_shown_s={}, mode_missed=0,
                                                                             mode_missed_by={}, mode_lag_ms_p50=None,
                                                                             mode_lag_ms_max=None)}},
                 [target('C', 3, 'crouch walk')])]
        t = fm_table.facing_rows(runs)
        self.assertEqual([(r[0], r[2]) for r in t], [('C', 'fixed'), ('C', 'stock')])   # no row without the values
        col = {c: i for i, c in enumerate(fm_table.FACING_COLS)}
        self.assertEqual(t[1][col['run']], '')
        self.assertEqual({c: t[1][col[c]] for c in fm_table.FACING_COLS[4:]},
                         {'facing lag ms': '25', 'facing p95/max°': '1.2/12.0', 'at rest p95/max°': '–/–',
                          'aim p95/max°': '0.0/3.5', 'mode frames': '300', 'mismatch (max ms)': '12 (180)',
                          'true->shown frames': '1->0:12 6->0:2', 'changes': '4', 'missed (by mode)': '2 (1:1 6:1)',
                          'mode lag ms p50/max': '16/48', 'sender s per mode': '0:3.0 1:1.2',
                          'avatar s per mode': '0:5.0'})
        self.assertEqual((t[0][col['facing lag ms']], t[0][col['true->shown frames']], t[0][col['avatar s per mode']],
                          t[0][col['missed (by mode)']], t[0][col['mode lag ms p50/max']]), ('125', '–', '–', '0 (–)', '–/–'))

    def test_unmarked_run_and_markdown(self):
        t = fm_table.rows([('stock', {'windows': {}}, [target('D', 0, 'a|b', mark=False)])])
        self.assertIn('without --marks', t[0][-1])
        md = fm_table.markdown(t).splitlines()
        self.assertEqual(len(md), 3)
        self.assertEqual(md[0].count('|'), len(fm_table.COLS) + 1)
        self.assertEqual(md[2].count('|'), len(fm_table.COLS) + 1)      # a '|' in a label can't add a column

    def run_dir(self, summary=None, skip=()):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        summ = summary or {'windows': {'tm_W_2': WIN}, 'ghost_obj': 51, 'ghost_by': 'heartbeat seq',
                           'offset': [0.0, 0.0, 1.41], 'warnings': []}
        for name, obj in (('meta.json', {'host': {'mode': 'fixed'}, 'client1': {'mode': 'stock'}}),
                          ('testmap.json', {'meta': {}, 'targets': [target('W', 2, 'run off')]}),
                          ('summary.json', summ)):
            if name not in skip:
                with open(os.path.join(d, name), 'w') as f:
                    json.dump(obj, f)
        return d

    def test_load_run(self):
        mode, summ, targets = fm_table.load_run(self.run_dir())
        self.assertEqual((mode, targets[0]['mark']), ('fixed', 'tm_W_2'))     # the host lane's mode
        self.assertEqual(fm_table.rows([(mode, summ, targets)])[0][fm_table.COLS.index('S/s')], '15.9')

    def test_main(self):
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        md = os.path.join(self.run_dir(), 'table.md')
        d = self.run_dir()
        self.assertEqual(fm_table.main([d, '--md', md]), 0)
        text = open(md).read()
        self.assertIn('ghost 51 by heartbeat seq', text)
        self.assertIn('run path_dev max –, fallback frames –', text)
        self.assertEqual(text.count('| W | run off | fixed |'), 1)               # --md's file is not a run folder
        self.assertIn(f'| W | run off | fixed | {os.path.basename(d)} | PASS |', text)
        whole = self.run_dir({'windows': {'tm_W_2': WIN}, 'warnings': [], 'path_dev_max': 2.5, 'fallback_frames': 4})
        self.assertEqual(fm_table.main([whole, '--md', md]), 0)
        self.assertIn('run path_dev max 2.50, fallback frames 4', open(md).read())   # the whole run's, not a window's
        self.assertNotIn('Lifts', text)                                           # no lift frames, no lift table
        lift = self.run_dir({'windows': {'tm_W_2': dict(WIN, lift_frames=5, lift_objs=[9])}, 'warnings': []})
        self.assertEqual(fm_table.main([lift, '--md', md]), 0)
        self.assertIn(f'| W | run off | fixed | {os.path.basename(lift)} | 5 | 9 |', open(md).read())
        self.assertNotIn('Heading and mode', open(md).read())                    # no item-6 values, no heading table
        fac = self.run_dir({'facing_lag_ms': 50, 'warnings': [], 'windows': {'tm_W_2': dict(
            WIN, mode_frames=7, mode_mismatch_frames=0, mode_mismatch_max_ms=0, mode_mismatch_pairs={},
            mode_true_s={'2': 1.0}, mode_shown_s={'2': 1.0}, mode_changes=1, mode_missed=0, mode_missed_by={},
            mode_lag_ms_p50=20.0, mode_lag_ms_max=20.0)}})
        self.assertEqual(fm_table.main([fac, '--md', md]), 0)
        self.assertIn('Heading and mode', open(md).read())
        self.assertIn(f'| W | run off | fixed | {os.path.basename(fac)} | 50 | –/– | –/– | –/– | 7 | 0 (0) | – | 1 | 0 (–) | 20/20 | 2:1.0 | 2:1.0 |', open(md).read())
        sink = self.run_dir({'windows': {'tm_W_2': WIN}, 'warnings': ['offset [0, 0, 4.2] is not ...']})
        self.assertEqual(fm_table.main([sink, '--md', md]), 0)
        self.assertIn('offset [0, 0, 4.2]', open(md).read())                    # run-level warnings are shown
        self.assertEqual(fm_table.main([self.run_dir(skip=('summary.json',))]), 1)
        self.assertEqual(fm_table.main([self.run_dir({'error': 'no data: 0 L lines, 5 R lines'})]), 1)
        self.assertEqual(fm_table.main([]), 1)


if __name__ == '__main__':
    unittest.main()
