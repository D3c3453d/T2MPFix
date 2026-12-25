"""Offline checks of the test-FM spec and generator: python3 -I tools/testmap/test_testmap.py

The geometry model is the generator's own: brushes are applied in order and the last brush that contains a point
decides its medium (Dark CSG order); outside every brush is solid. These checks catch layout mistakes before a
DromEd build; they don't replace the in-game checks of tools/qa/testmap.sh.
"""
import os, shutil, struct, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen   # noqa: E402
import mis   # noqa: E402
import spec  # noqa: E402

P = spec.PLAYER
EPS = 0.05


def medium(brushes, p):
    for b in reversed(brushes):
        if b.kind != 'flow' and b.contains(p, eps=0):
            return b.kind
    return 'solid'


def clear(brushes, p, top):
    """True if the player's column (radius r, from the foot point to `top` above the centre) is free of solid."""
    x, y, z = p
    r = P['radius'] - 0.01
    for dz in [k * 0.25 for k in range(int((top + P['stand_z']) / 0.25) + 1)]:
        zz = min(z - P['stand_z'] + 0.01 + dz, z + top)
        for dx, dy in ((0, 0), (r, 0), (-r, 0), (0, r), (0, -r), (.7 * r, .7 * r), (-.7 * r, .7 * r),
                       (.7 * r, -.7 * r), (-.7 * r, -.7 * r)):
            if medium(brushes, (x + dx, y + dy, zz)) == 'solid':
                return False
    return True


def floor_below(brushes, p):
    """z of the first solid surface straight below p (to 0.01)."""
    x, y, z = p
    while z > -200:
        if medium(brushes, (x, y, z - 0.01)) == 'solid':
            return round(z, 2)
        z -= 0.01 if medium(brushes, (x, y, z - 0.5)) == 'solid' else 0.5
    raise AssertionError(f'no floor below {p}')


class Layout(unittest.TestCase):
    def setUp(self):
        self.sel = gen.select(None)

    def missions(self):
        for n, zones in self.sel.items():
            rooms, brushes, objects, links, post = gen.layout(zones)
            yield n, zones, rooms, brushes, objects, links

    def test_places_have_room(self):
        stand_top = P['height'] - P['stand_z']
        crouch_top = P['crouch_height'] - P['stand_z']
        for n, zones, rooms, brushes, objects, links in self.missions():
            for z in zones:
                for pl in z.places:
                    with self.subTest(mission=n, zone=z.key, place=pl.label):
                        top = crouch_top if pl.crouch else stand_top
                        self.assertTrue(clear(brushes, pl.pos, top), f'{pl.pos} is not clear up to +{top}')
                        if medium(brushes, pl.pos) == 'water' and pl.pos[2] - floor_below(brushes, pl.pos) > 3.5:
                            continue                       # placed swimming
                        if pl.expect == 'swim' and not pl.steps:
                            self.fail('a swim target without steps must be in deep water')
                        if 'on' in pl.args:            # stands on a moving object
                            self.assertIn(pl.args['on'], [o.name for o in objects])
                            continue
                        landing = floor_below(brushes, pl.pos) + P['stand_z']
                        if pl.expect == 'fall':
                            self.assertAlmostEqual(landing, pl.args['land_z'], delta=EPS)
                            self.assertGreater(pl.pos[2] - landing, 2.0, 'a fall target must be above its landing')
                        elif medium(brushes, pl.pos) == 'air':
                            self.assertAlmostEqual(pl.pos[2], landing, delta=EPS, msg='not standing on a floor')

    def test_rooms_disjoint(self):
        for n, zones, rooms, brushes, objects, links in self.missions():
            boxes = [(r, spec.ROOMS[r].box) for r in rooms]
            for i, (a, ba) in enumerate(boxes):
                for b, bb in boxes[i + 1:]:
                    overlap = all(ba[2 * k] < bb[2 * k + 1] and bb[2 * k] < ba[2 * k + 1] for k in range(3))
                    self.assertFalse(overlap, f'mission {n}: rooms {a} and {b} overlap')

    def test_room_brushes_dont_overlap(self):
        """Room brushes (made with brush_to_room) must not overlap each other."""
        for n, zones, rooms, brushes, objects, links in self.missions():
            rb = [b for b in brushes if b.room]
            for i, a in enumerate(rb):
                for b in rb[i + 1:]:
                    overlap = all(a.box[2 * k] < b.box[2 * k + 1] and b.box[2 * k] < a.box[2 * k + 1] for k in range(3))
                    self.assertFalse(overlap, f'mission {n}: room brushes {a.note or a.box} and {b.note or b.box}')

    def test_crawlspace_is_crouch_only(self):
        tunnel = next(b for z in self.sel[1] if z.key == 'C' for b in z.brushes if 'crawlspace' in b.note)
        h = tunnel.box[5] - tunnel.box[4]
        self.assertGreater(h, P['crouch_height'] + 0.3)
        self.assertLess(h, P['height'] - 0.3)
        self.assertGreater(tunnel.box[3] - tunnel.box[2], 2 * P['radius'] + 0.5)

    def test_flow_groups(self):
        for n, zones, rooms, brushes, objects, links in self.missions():
            groups = {b.group for b in brushes if b.kind == 'flow'}
            self.assertLessEqual(groups, set(spec.FLOWS))
            for b in brushes:
                if b.kind == 'flow':      # a flow brush must cover water
                    c = tuple((b.box[2 * k] + b.box[2 * k + 1]) / 2 for k in range(3))
                    self.assertEqual(medium(brushes, c), 'water', b.note)

    def test_doorways(self):
        zone = next(z for z in self.sel[1] if z.key == 'D')
        widths = {b.note.split()[-1]: min(b.box[1] - b.box[0], b.box[3] - b.box[2]) for b in zone.brushes}
        self.assertGreater(widths['tight'], 2 * P['radius'])
        self.assertLessEqual(widths['tight'], 2 * P['radius'] + 0.6)
        self.assertLess(widths['loose'], 4 * P['radius'], 'still one player wide')
        for b in zone.brushes:
            self.assertGreaterEqual(b.box[5] - b.box[4], P['height'] + 1)

    def test_doorways_cross_a_wall(self):
        """Every connection is air through solid wall only: its ends touch two rooms."""
        for a, b in spec.CONNECTIONS:
            d = spec.doorway(a, b)
            x0, x1, y0, y1, z0, z1 = d.box
            mid = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
            ends = [spec.ROOMS[r] for r in (a, b)]
            pairs = [[(mid[0], y0 - 0.5, mid[2]), (mid[0], y1 + 0.5, mid[2])],
                     [(x0 - 0.5, mid[1], mid[2]), (x1 + 0.5, mid[1], mid[2])]]
            ok = [all(any(r.contains(pr) for r in ends) for pr in pair) for pair in pairs]
            self.assertTrue(any(ok), f'doorway {a}-{b}: neither pair of ends lies in {a} and {b}')

    def test_zone_details_inside_their_rooms(self):
        for z in self.sel[1]:
            for b in z.brushes:
                with self.subTest(zone=z.key, brush=b.note):
                    x0, x1, y0, y1, z0, z1 = b.box
                    pts = [(x, y, zz) for x in (x0, x1) for y in (y0, y1) for zz in (z0, z1)]
                    vols = [spec.ROOMS[r] for r in z.rooms] + [v for v in z.brushes if v.room]   # + its own water
                    inside = [any(v.contains(p) for v in vols) for p in pts]
                    if b.room:   # air carved through walls (doorways, tunnels): ends in rooms, no part needed inside
                        continue
                    self.assertTrue(all(inside), f'{b.note} sticks out of rooms {z.rooms}')

    def test_exits_walkable(self):
        # the goal says "walk into the exit room": a standing player fits all the way along `walk` (floor z 0)
        walks = 0
        for n, zones, rooms, brushes, objects, links in self.missions():
            for z in zones:
                for pl in z.places:
                    if 'walk' not in pl.args:
                        continue
                    walks += 1
                    (x0, y0), (x1, y1) = pl.args['walk']
                    z1 = pl.pos[2]
                    steps = int(max(abs(x1 - x0), abs(y1 - y0)) / 0.5)
                    for k in range(steps + 1):
                        p = (x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps, z1)
                        with self.subTest(mission=n, place=pl.label, at=p):
                            self.assertTrue(clear(brushes, p, P['height'] - P['stand_z']), f'{p} is blocked')
                            self.assertAlmostEqual(floor_below(brushes, p) + P['stand_z'], z1, delta=EPS)
        self.assertEqual(walks, 2, 'both exits (mission 1 and 2) have a walk')

    def test_names_and_links(self):
        for n, zones, rooms, brushes, objects, links in self.missions():
            names = [o.name for o in objects]
            self.assertEqual(len(names), len(set(names)), f'mission {n}: duplicate object names')
            self.assertEqual(names.count('StartingPoint'), 1)
            for l in links:
                self.assertIn(l.src, names, f'mission {n}: link source {l.src}')
                if isinstance(l.dst, str) and l.dst not in spec.ARCHETYPE_TARGETS:
                    self.assertIn(l.dst, names, f'mission {n}: link target {l.dst}')

    def test_objects_in_air(self):
        for n, zones, rooms, brushes, objects, links in self.missions():
            for o in objects:
                if o.pos is not None:
                    self.assertNotEqual(medium(brushes, o.pos), 'solid', f'mission {n}: {o.name} at {o.pos} is in solid')


class Output(unittest.TestCase):
    def test_testmap_md_in_sync(self):
        path = os.path.join(HERE, '..', '..', 'docs', 'TESTMAP.md')
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), gen.testmap_md(gen.select(None)), 'docs/TESTMAP.md is stale: run gen.py --doc')

    def test_expect_kinds_say_what_the_judge_checks(self):
        # item 2c: TESTMAP.md's texts were looser than testmap.py's rules
        sys.path.insert(0, os.path.join(HERE, '..', 'qa'))
        import testmap as tm
        K = spec.EXPECT_KINDS
        for kind, words in (('stand', ('0.5 of the start z', '0.5 sideways')), ('swim', (f'mode {tm.SWIM_MODE}',)),
                            ('ride', (f'{tm.RIDE_LAND_MS / 1000:g} s', 'args.retry_min_z')), ('climb', (f'at least {tm.PUSH_PEAK:g}', '0.5')),
                            ('gate', (f'within {tm.NEAR:g}',)), ('lava', ('dies', 'alive')), ('look', ('stand',)), ('exit', ('within 1 ',))):
            for w in words:
                self.assertIn(w, K[kind], kind)

    def test_dml(self):
        o = spec.Obj('a', '"Marker"', (1, 2.5, 3), heading=90, props=[('Scripts', {'Script 0': '"VictoryCheck"'}),
                                                                       ('AI_Patrol', True)])
        text = gen.dml_objects([o])
        self.assertTrue(text.startswith('DML1\n//@pre\n'))
        self.assertIn('"Location" 1.0, 2.5, 3.0', text)
        self.assertIn('"Heading" 4000', text)
        self.assertIn('+ObjProp "AI_Patrol" = true', text)
        links = gen.dml_links([spec.Link('a', 'b', 'TPath', {'Speed': 6.0})], ['+QuestVar "x" = 1'])
        self.assertIn('+Link "a" "b" "TPath"\n{\n\t"Speed" 6.0\n}', links)
        self.assertTrue(links.rstrip().endswith('+QuestVar "x" = 1'))

    def test_dml_link_without_data_has_a_block(self):
        # DromEd 1.29 swallows the statement after a bare `+Link a b R` line (Observed 2026-12-09: the next link was
        # lost, and a following data block derailed every later link), so every link gets a block, empty if need be.
        links = gen.dml_links([spec.Link('a', 'b', 'TPathInit'), spec.Link('c', 'd', 'ControlDevice')], [])
        self.assertIn('+Link "a" "b" "TPathInit"\n{\n}\n+Link "c" "d" "ControlDevice"\n{\n}', links)

    def test_build_cmd_order(self):
        rooms, brushes, *_ = gen.layout(gen.select(['H'])[1])
        cmd = gen.build_cmd(1, brushes).split('\n')
        order = ['load_file tm1_br.mis', 'script_load convict', 'script_load gen', 'dbmod_load tm1_obj.dml', 'dbmod_load tm1_link.dml', 'portalize',
                 'relight_level 0', 'save_mission tm1.mis', 'quit_game']
        self.assertEqual([c for c in cmd if c in order], order)
        self.assertNotIn('wr_export_obj', '\n'.join(cmd))

    def test_brush_records(self):
        r = mis.tbrush(3, 1, (1.0, 2.0, 3.0), (4.0, 5.0, 6.0), 7)
        self.assertEqual(len(r), 76 + 6 * 10)
        self.assertEqual(struct.unpack_from('<hhihbb', r), (3, 0, 1, 0, 1, 0))
        self.assertEqual(struct.unpack_from('<3f3f', r, 12), (1.0, 2.0, 3.0, 4.0, 5.0, 6.0))
        self.assertEqual({struct.unpack_from('<h', r, 76 + 10 * f)[0] for f in range(6)}, {7})

    def test_generate_with_template(self):
        tmpl = os.environ.get('TESTMAP_TEMPLATE')
        if not tmpl:
            self.skipTest('set TESTMAP_TEMPLATE to a DromEd-made texture template (build.sh makes one)')
        with tempfile.TemporaryDirectory() as d:
            gen.generate(tmpl, d)
            m = mis.read(os.path.join(d, 'tm1_br.mis'))
            data = m['data'][mis.key(m, 'BRLIST')][1]
            rooms, brushes, *_ = gen.layout(gen.select(None)[1])
            self.assertEqual(len(data), sum(76 + (0 if b.kind == 'flow' else 60) for b in brushes))



class Check(unittest.TestCase):
    """gen.py --check on a mission made here: brushes, positions, headings and properties against the spec."""
    def mission(self, brushes, objects=(), props=None):
        tx = {t: 1 for t in spec.TEX.values()}
        bl = b''.join(gen.brush_records(brushes, tx))
        pos = b''.join(struct.pack('<iI', oid, 22) + struct.pack('<3fhh3H', *o.pos, -1, -1, 0, 0,
                                                                   int(gen.heading_hex(o.heading or 0), 16))
                       for oid, o in objects)
        data = {b'BRLIST\0\0\0\0\0\0': (b'', bl), b'P$Position\0\0': (b'', pos)}
        for name, recs in (props or {}).items():
            data[f'P${name}'.encode().ljust(12, b'\0')[:12]] = (b'', b''.join(struct.pack('<iI', oid, len(d)) + d
                                                                            for oid, d in recs))
        return {'data': data}

    def test_brushes(self):
        _, brushes, _, _, _ = gen.layout(gen.select(['C'])[1])
        m = self.mission(brushes)
        self.assertEqual(gen.check_brushes(m, brushes), [])
        # review T5: a spec change to the crawlspace height checked clean against the old FM
        crawl = next(b for b in brushes if 'crawlspace' in b.note)
        old = crawl.box
        crawl.box = old[:5] + (5.5,)
        try:
            bad = gen.check_brushes(m, brushes)
        finally:
            crawl.box = old
        self.assertEqual(len(bad), 1)
        self.assertIn('crawlspace', bad[0])
        self.assertIn('is missing', gen.check_brushes(self.mission(brushes[:-1]), brushes)[0])
        water = [spec.Brush('water', (0, 8, 0, 8, -4, 0), spec.TEX['water'])]
        self.assertIn('medium', gen.check_brushes(self.mission(water), [spec.Brush('air', (0, 8, 0, 8, -4, 0),
                                                                                    spec.TEX['water'])])[0])
        flow = [spec.Brush('flow', (0, 8, 0, 8, -4, 0), group=1)]
        self.assertEqual(gen.check_brushes(self.mission(flow), flow), [])
        self.assertIn('group', gen.check_brushes(self.mission(flow), [spec.Brush('flow', (0, 8, 0, 8, -4, 0),
                                                                                   group=2)])[0])

    def test_objects(self):
        door = spec.Obj('tm_door', '"Wood4x8"', (14, 34, 4), heading=180)
        flow = spec.Obj('flow_pool', '"Water Blue Flow Group"', props=[('FlowGroup', 1)])
        pad = spec.Obj('tele_pad', '"BoundsTrigger"', (-88, -52, 2),
                       props=[('PhysDims', {'Size': (4.0, 4.0, 4.0)}),
                              ('Scripts', {'Script 0': '"TrigOBBPlayer"', "Don't Inherit": True})])
        q = spec.Obj('exit_goal', '"QuestVarTrap"', (0, 112, 1), props=[('TrapQVar', '"=1:goal_state_0"')])
        ids = {'tm_door': 20, 'flow_pool': 23, 'tele_pad': 36, 'exit_goal': 49}
        objs = [door, flow, pad, q]
        props = {'FlowGroup': [(23, struct.pack('<i', 1))],
                 'PhysDims': [(36, struct.pack('<13f', *[0.0] * 8, 4.0, 4.0, 4.0, 0.0, 0.0))],
                 'Scripts': [(36, b'TrigOBBPlayer'.ljust(128, b'\0') + struct.pack('<I', 1))],
                 'TrapQVar': [(49, struct.pack('<I', 16) + b'=1:goal_state_0\0')]}
        m = self.mission([], [(ids[o.name], o) for o in objs if o.pos], props)
        self.assertEqual(gen.check_objects(m, objs, ids), [])
        moved = spec.Obj('tm_door', '"Wood4x8"', (14, 34.5, 4), heading=90)
        bad = gen.check_objects(m, [moved], ids)
        self.assertEqual(len(bad), 2)
        self.assertIn('at (14.0, 34.0, 4.0)', bad[0])
        self.assertIn('heading', bad[1])
        for o in (spec.Obj('flow_pool', 'x', props=[('FlowGroup', 2)]),
                  spec.Obj('tele_pad', 'x', (-88, -52, 2), props=[('PhysDims', {'Size': (4.0, 4.0, 5.0)})]),
                  spec.Obj('tele_pad', 'x', (-88, -52, 2), props=[('Scripts', {'Script 0': '"TrigOBBOther"'})]),
                  spec.Obj('tele_pad', 'x', (-88, -52, 2), props=[('Scripts', {"Don't Inherit": False})]),
                  spec.Obj('exit_goal', 'x', (0, 112, 1), props=[('TrapQVar', '"=1:goal_state_1"')]),
                  spec.Obj('exit_goal', 'x', (0, 112, 1), props=[('FlowGroup', 1)])):     # not set at all
            self.assertEqual(len(gen.check_objects(m, [o], ids)), 1, o.props)
        # headings compare on the circle: 0xffff is 1 from 0
        north = spec.Obj('tm_door', 'x', (14, 34, 4), heading=0)
        m0 = self.mission([], [(20, spec.Obj('tm_door', 'x', (14, 34, 4), heading=359.995))])
        self.assertEqual(gen.check_objects(m0, [north], ids), [])
        self.assertEqual(len(gen.check_objects(m0, [spec.Obj('tm_door', 'x', (14, 34, 4), heading=1)], ids)), 1)
        # a property this check doesn't know is not compared
        self.assertEqual(gen.check_objects(m, [spec.Obj('flow_pool', 'x', props=[('Unknown', 3)])], ids), [])

    def test_check_uses_every_comparison(self):
        # gen.check() on a whole (made-up) mission: brushes, positions and properties, not only names and links
        _, brushes, objects, _, _ = gen.layout(gen.select(['W'])[1])
        named = objects
        ids = {o.name: 100 + k for k, o in enumerate(named)}
        sym = b''.join(struct.pack('<iII', ids[o.name], len(o.name) + 5, len(o.name) + 1) + o.name.encode() + b'\0'
                       for o in named)
        props = {'FlowGroup': [(ids['flow_pool'], struct.pack('<i', 1))],
                 'Light': [(ids[o.name], struct.pack('<f', dict(o.props)['Light']['brightness']) + bytes(24))
                           for o in named if 'Light' in dict(o.props)],
                 'Scripts': [(ids[o.name], dict(o.props)['Scripts']['Script 0'].strip('"').encode().ljust(128, b'\0')
                              + struct.pack('<I', bool(dict(o.props)['Scripts'].get("Don't Inherit"))))
                             for o in named if 'Scripts' in dict(o.props)]}
        m = self.mission(brushes, [(ids[o.name], o) for o in named if o.pos], props)
        m['data'][b'P$SymName\0\0\0'] = (b'', sym)
        m['data'][b'ScrModules\0\0'] = (b'', b''.join(n.encode().ljust(128, b'\0') for n in spec.SCRIPT_MODULES))
        _, _, _, links, _ = gen.layout(gen.select(['W'])[1])
        rels = sorted({l.rel for l in links})
        m['data'][b'Relations\0\0\0'] = (b'', b''.join(r.encode().ljust(32, b'\0') for r in rels))
        m['data'][b'L$links\0\0\0\0\0'] = (b'', b''.join(
            struct.pack('<iiih', k, ids[l.src], -1 if l.dst in spec.ARCHETYPE_TARGETS else ids[l.dst],
                        rels.index(l.rel) + 1) for k, l in enumerate(links)))
        orig = gen.mis.read
        try:
            gen.mis.read = lambda path: m
            self.assertEqual(gen.check('x', 1, ['W']), [])
            flow = next(o for o in named if o.name == 'flow_pool')
            old = flow.props
            flow.props = [('FlowGroup', 2)]
            try:
                self.assertEqual(len(gen.check('x', 1, ['W'])), 1)
            finally:
                flow.props = old
            light = next(o for o in named if o.pos and not o.name.startswith('light_'))   # lights are made anew
            oldpos = light.pos
            light.pos = (oldpos[0] + 1, oldpos[1], oldpos[2])
            try:
                self.assertEqual(len(gen.check('x', 1, ['W'])), 1)
            finally:
                light.pos = oldpos
            pool = next(b for b in brushes if b.kind == 'water')
            m['data'][b'BRLIST\0\0\0\0\0\0'] = (b'', b''.join(gen.brush_records(
                [b for b in brushes if b is not pool] + [pool], {t: 1 for t in spec.TEX.values()})))
            self.assertGreater(len(gen.check('x', 1, ['W'])), 1)          # brushes out of order
        finally:
            gen.mis.read = orig

    def test_extra_and_padding_brushes(self):
        _, brushes, _, _, _ = gen.layout(gen.select(['C'])[1])
        tx = {t: 1 for t in spec.TEX.values()}
        room = bytearray(mis.brush(len(brushes) + 1, -5, (0, 0, 0), (1, 1, 1)))
        pad = bytes(76 * 3)
        m = {'data': {b'BRLIST\0\0\0\0\0\0': (b'', b''.join(gen.brush_records(brushes, tx)) + bytes(room) + pad)}}
        self.assertEqual(gen.check_brushes(m, brushes), [])            # a room brush and zero padding are fine
        self.assertEqual(len(mis.brush_list(m)), len(brushes) + 1)
        # the spec lost its last brush, the old FM still has it: flagged
        self.assertEqual(len(gen.check_brushes(m, brushes[:-1])), 1)


class Judge(unittest.TestCase):
    """tools/qa/testmap.py's verdicts on made-up telemetry rows (t ms, x, y, z)."""
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(HERE, '..', 'qa'))
        import testmap
        cls.tm = testmap

    def ride(self, zs):
        p = {'pos': (-14, -65.5, 11.97), 'expect': 'ride', 'min_move': 6.0, 'retry_min_z': 3.5}
        return self.tm.judge(p, [(100 * k, -14, -65.5, z) for k, z in enumerate(zs)], '', '')[0]

    def test_ride_needs_motion_after_landing(self):
        # placed 8 above a lift that never moves: the fall alone used to pass (review 2026-12-09)
        self.assertFalse(self.ride([11.97 - 0.5 * k for k in range(17)] + [3.97] * 130))
        self.assertTrue(self.ride([11.97 - 0.5 * k for k in range(17)] + [3.97 + 0.08 * k for k in range(130)]))

    def test_ride_counts_only_while_on(self):
        p = {'pos': (-72, -84, 3.96), 'expect': 'ride', 'min_move': 6.0, 'retry_min_z': 3.6}
        rows = lambda xs, zs: [(100 * k, x, -84, z) for k, (x, z) in enumerate(zip(xs, zs))]
        # never got on: on the floor and shoved along by the platform (Observed in game): no ride
        self.assertFalse(self.tm.judge(p, rows([-72] * 20 + [-72 + 0.2 * k for k in range(100)],
                                               [3.96] * 20 + [3.0] * 100), '', '')[0])
        # rode 10 units east, then dropped off (made-up case; not seen in game): still a ride
        self.assertTrue(self.tm.judge(p, rows([-72 + 0.1 * k for k in range(120)] + [-60] * 30,
                                              [3.96] * 120 + [3.0] * 30), '', '')[0])

    def lava(self, damage_fix, n, z=-1.0, died=None, sim=True, z_late=None, dead_mode=True):
        """10 s in the lava (rows every 100 ms, with the sim time); died: the death heartbeat (mode 7) at 2 s, then
        the body bobs up above the surface (z 0.8, Observed) and the sim time stops."""
        p = {'pos': (68, -68, -1), 'expect': 'lava', 'surface_z': 0.0}
        died = damage_fix == '1' if died is None else died
        bob = died and dead_mode
        rows = [(100 * k, 68, -68, 0.8 if bob and 20 <= k < 25 else z if z_late is None or k < 50 else z_late,
                 min(k, 30) * 100 if died else k * 100) for k in range(100)]
        modes = [(0, 0), (100, 2)] + ([(2000, 7)] if died and dead_mode else [])
        if not sim:
            rows = [r[:4] for r in rows]
        return self.tm.judge(p, rows, 'x', 'x' + 'damage_fix: local-only damage to obj 1 from obj 2\n' * n,
                             damage_fix, modes=modes)[0]

    def test_lava_against_damage_fix(self):
        self.assertTrue(self.lava('1', 2))
        self.assertFalse(self.lava('1', 0))
        self.assertTrue(self.lava('0', 0))
        self.assertFalse(self.lava('0', 1))
        self.assertFalse(self.lava(None, 0))
        self.assertFalse(self.lava('1', 2, z=3.0))     # not in the lava
        self.assertFalse(self.lava('0', 0, z_late=3.0))   # left the lava halfway: not in it for the whole wait
        # left the lava for a moment and came back: still a FAIL (every row counts, not only the last)
        p = {'pos': (68, -68, -1), 'expect': 'lava', 'surface_z': 0.0}
        rows = [(100 * k, 68, -68, 3.0 if 40 <= k < 45 else -1.0, 100 * k) for k in range(100)]
        self.assertFalse(self.tm.judge(p, rows, '', '', '0', modes=[(0, 2)])[0])

    def test_lava_needs_death_with_1_and_life_with_0(self):
        # review T3: with damage_fix=0 the hook is not installed, so "0 lines" can't fail; the sim time can
        self.assertFalse(self.lava('0', 0, died=True))   # the lava hurt with the fix off: the player died
        self.assertFalse(self.lava('1', 2, died=False))  # lines, but the player lived
        self.assertFalse(self.lava('0', 0, sim=False))   # no sim time: can't tell
        self.assertTrue(self.lava('1', 2, sim=False))    # the death heartbeat alone says it
        self.assertFalse(self.lava('1', 2, sim=False, dead_mode=False))
        self.assertTrue(self.lava('1', 2, dead_mode=False))           # the stopped sim time alone says it
        self.assertFalse(self.lava('0', 0, died=True, dead_mode=False))
        self.assertFalse(self.lava('1', 2, z_late=3.0, died=False))  # left the lava, no death
        # the bob above the surface after the death heartbeat doesn't count; before it, it would
        self.assertTrue(self.lava('1', 2))

    def swim(self, z, modes):
        p = {'pos': (64, 0, -6), 'expect': 'swim', 'surface_z': -1.0}
        rows = [(100 * k, 64, 0, z) for k in range(40)]
        return self.tm.judge(p, rows, '', '', modes=[(100 * k, m) for k, m in enumerate(modes)])

    def test_swim_needs_the_swim_mode(self):
        # review T2: a dry basin floor (z -9) passed "z below the surface"
        self.assertTrue(self.swim(-6, [0, 2, 2])[0])     # Observed in the pool: 0 (the state before), then 2
        self.assertFalse(self.swim(-9, [0, 0])[0])       # standing on a dry floor
        self.assertFalse(self.swim(-9, [])[0])           # no heartbeat after the place
        self.assertFalse(self.swim(-6, [2, 0])[0])       # swam, then stood (last mode counts)
        self.assertFalse(self.swim(0.5, [2])[0])         # above the surface
        self.assertIn('mode 2', self.swim(-6, [2])[1])

    def gate(self, ys, at, cross):
        p = {'pos': (14, 24, 3), 'expect': 'gate', 'axis': 1, 'at': at, 'cross': cross}
        return self.tm.judge(p, [(100 * k, 14, y, 3) for k, y in enumerate(ys)], '', '')[0]

    def test_stay_short_needs_a_push(self):
        # review T6: a bot that never moved passed "stay short"
        self.assertFalse(self.gate([24] * 40, 35.0, False))                       # never moved
        self.assertTrue(self.gate([24 + 0.3 * k for k in range(30)] + [32.67] * 10, 35.0, False))   # Observed: 32.67
        self.assertFalse(self.gate([24 + 0.3 * k for k in range(40)], 35.0, False))                 # crossed (35.7)
        self.assertFalse(self.gate([24 + 0.1 * k for k in range(40)], 35.0, False))                 # 27.9: too far
        self.assertTrue(self.gate([24 + 0.6 * k for k in range(40)], 42.0, True))
        self.assertFalse(self.gate([24] * 40, 42.0, True))
        # the same rule walking west (the crawlspace: x decreasing toward -96.5)
        p = {'pos': (-92, 0, 3), 'expect': 'gate', 'axis': 0, 'at': -96.5, 'cross': False}
        self.assertTrue(self.tm.judge(p, [(100 * k, -92 - 0.2 * min(k, 14), 0, 3) for k in range(40)], '', '')[0])
        self.assertFalse(self.tm.judge(p, [(100 * k, -92, 0, 3) for k in range(40)], '', '')[0])

    def test_must_not_climb_needs_a_jump(self):
        p = {'pos': (24, 81, 3), 'expect': 'climb', 'rise': 0}
        rows = lambda zs: [(100 * k, 24, 81, z) for k, z in enumerate(zs)]
        self.assertFalse(self.tm.judge(p, rows([3.0] * 30), '', '')[0])                    # never jumped
        self.assertTrue(self.tm.judge(p, rows([3.0, 4.0, 5.33, 4.0, 3.01] + [3.01] * 20), '', '')[0])  # Observed 5.33
        self.assertFalse(self.tm.judge(p, rows([3.0, 5.0, 8.0, 13.0] + [13.0] * 20), '', '')[0])       # climbed
        self.assertFalse(self.tm.judge(p, rows([3.0, 3.5, 3.0] + [3.0] * 20), '', '')[0])               # a bump

    def test_spec_gates_cant_pass_without_moving(self):
        # every "stay short" gate starts farther than NEAR from it, every "must not climb" needs PUSH_PEAK: a bot that
        # stays where it was placed FAILs them all
        n = 0
        for z in spec.ZONES + [spec.MISSION2]:
            for p in z.places:
                if p.expect == 'gate' and not p.args['cross']:
                    n += 1
                    self.assertGreater(abs(p.args['at'] - p.pos[p.args['axis']]), self.tm.NEAR, p.label)
                    still = {'pos': p.pos, 'expect': 'gate', **p.args}
                    self.assertFalse(self.tm.judge(still, [(100 * k, *p.pos) for k in range(40)], '', '')[0])
                if p.expect == 'climb' and p.args['rise'] == 0:
                    n += 1
                    still = {'pos': p.pos, 'expect': 'climb', **p.args}
                    self.assertFalse(self.tm.judge(still, [(100 * k, *p.pos) for k in range(40)], '', '')[0])
        self.assertEqual(n, 3)       # the closed door, the standing crawl, the 10 ledge

    def test_select_targets(self):
        zones = gen.zones_json(gen.select(None))
        todo, problem = self.tm.select_targets(zones[1], 'D,SF', False)
        self.assertIsNone(problem)
        self.assertEqual({z['key'] for z, _, _ in todo}, {'D', 'SF'})
        self.assertEqual([p['expect'] for _, _, p in todo][-2:], ['fall', 'fall'])     # falls run last
        self.assertIn('unknown', self.tm.select_targets(zones[1], 'D,Q', False)[1])      # review T4
        self.assertIn('no lava targets', self.tm.select_targets(zones[1], 'D', True)[1])  # review T4: was ALL PASS
        self.assertIn('unknown', self.tm.select_targets(zones[2], 'V', True)[1])
        self.assertEqual(len(self.tm.select_targets(zones[1], None, True)[0]), 1)
        self.assertEqual([p['expect'] for _, _, p in self.tm.select_targets(zones[1], '', False)[0]][-1], 'exit')

    def test_modes_in(self):
        lines = ['M,1,5,qa place 64 0 -6', 'S,2,5,50,10,64,0,-1,0000,0', 'L,3,5,50,64,0,-6',
                 'S,4,6,50,11,64,0,-6,0000,2', 'M,5,7,qa status', 'S,6,7,50,12,64,0,-6,0000,0']
        self.assertEqual(self.tm.modes_in(lines, 'qa place 64 0 -6'), [(2.0, 0), (4.0, 2)])
        self.assertEqual(self.tm.modes_in(lines, 'qa nothing'), [])

    def test_telemetry_timeout_fails_the_target(self):
        # review T8: after a timeout the script judged whatever rows were there
        tm = self.tm
        class Stub:
            TEST = tempfile.mkdtemp()
            @staticmethod
            def qa(lane, cmds):
                pass
        tel = os.path.join(Stub.TEST, 'tel.csv')
        with open(tel, 'w') as f:
            f.write('M,1,5,qa place 1 2 3\nL,2,5,20,1,2,3\n')      # no mark, no status row: never complete
        old = tm.lanes, tm.SYNC_S
        tm.lanes, tm.SYNC_S = Stub, 0.3
        try:
            self.addCleanup(shutil.rmtree, Stub.TEST, True)
            with self.assertRaises(tm.NoStatus):                       # qa() returned None: no status in 60 s
                tm.batch('host', ['place 1 2 3'], tel)
            Stub.qa = staticmethod(lambda lane, cmds: 'sim 5')
            with self.assertRaises(tm.TelemetryTimeout) as late:
                tm.batch('host', ['place 1 2 3'], tel)
            self.assertNotIsInstance(late.exception, tm.NoStatus)
            orig = tm._run_one
            def boom(*a):
                raise tm.TelemetryTimeout('telemetry: never arrived')
            tm._run_one = boom
            try:
                r = tm.run_one(None, {'key': 'D'}, 0, {'expect': 'stand', 'label': 'x', 'pos': (0, 0, 3)}, tel, tel)
            finally:
                tm._run_one = orig
            self.assertFalse(r['ok'])
            self.assertIn('telemetry', r['why'])
        finally:
            tm.lanes, tm.SYNC_S = old

    def test_marks(self):
        # --marks (refine item 3): one window per target for analyze.py, opened after the place has settled and before
        # the steps; without --marks the batches are the old ones
        tm = self.tm
        p = {'expect': 'climb', 'steps': ['cmd bind forward 2', 'wait 8000', 'cmd bind forward 0']}
        old = ['place 1 2 3', 'wait 300'] + p['steps'] + [f'wait {tm.WAIT["climb"]}']
        self.assertEqual(tm.target_cmds(p, 'place 1 2 3', []), old)
        self.assertEqual(tm.target_cmds(p, 'place 1 2 3', ['cmd bind crouch'], 'tm_SF_1'),
                         ['cmd bind crouch', 'place 1 2 3', 'wait 300', 'cmd mark tm_SF_1'] + old[2:])
        self.assertEqual(tm.target_cmds({'expect': 'fall'}, 'place 1 2 3', [], 'tm_SF_4'),
                         ['place 1 2 3', 'wait 300', 'cmd mark tm_SF_4', f'wait {tm.WAIT["fall"]}'])
        r = {'expect': 'ride'}
        self.assertEqual(tm.ride_cmds(r), ['cmd mark ride', f'wait {tm.WAIT["ride"]}'])
        self.assertEqual(tm.ride_cmds(r, 'tm_E_1'), ['cmd mark ride', 'cmd mark tm_E_1', f'wait {tm.WAIT["ride"]}'])
        self.assertEqual(tm.mark_label({'key': 'PT'}, 1), 'tm_PT_1')
        # analyze.py opens a window per mark, ending at the next batch's mark
        sys.path.insert(0, os.path.join(HERE, '..', 'qa'))
        import analyze
        M = [(0, 'qa cmd mark testmap 1 1'), (5, 'qa place 1 2 3'), (305, 'qa cmd mark tm_SF_1'),
             (9000, 'qa status'), (9500, 'qa cmd mark testmap 1 2')]
        self.assertEqual([s for s in analyze.mark_spans(M, 12000) if s[0] == 'tm_SF_1'], [('tm_SF_1', 305, 9500)])

    def test_run_one_passes_the_mark(self):
        # review of item 3 (T1-T3, T6): --marks must reach the batches and the result, for a plain target, a crouch
        # target, a ride (probe, then the ride batch) and the timeout path; without --marks no mark at all
        tm = self.tm
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, 'host'))
        for fn in ('T2MPFix.log', 'T2MPFix.ini'):
            open(os.path.join(d, 'host', fn), 'w').close()
        sent = []

        def fake_batch(lane, cmds, tel):
            sent.append(cmds)
            place = next((c for c in cmds if c.startswith('place ')), None)
            first = f'qa {place}' if place else 'qa cmd mark ride'
            return [f'M,0,0,{first}', 'L,1,0,1,0,0,9', 'L,9000,0,1,0,9,9', 'M,9001,0,qa status']

        class Lanes:
            TEST = d
        old = tm.lanes, tm.batch
        tm.lanes, tm.batch = Lanes, fake_batch
        try:
            class A:
                lane, damage_fix, shots, marks = 'host', None, False, True
            stand = {'label': 's', 'expect': 'stand', 'pos': (0, 0, 9)}
            crouch = dict(stand, crouch=True)
            ride = {'label': 'r', 'expect': 'ride', 'pos': (0, 0, 9), 'min_move': 6.0, 'retry_min_z': 3.5}
            for p, k in ((stand, 0), (crouch, 1), (ride, 2)):
                sent.clear()
                r = tm.run_one(A, {'key': 'E'}, k, p, 'tel', os.path.join(d, 'host', 'T2MPFix.log'))
                self.assertEqual(r['mark'], f'tm_E_{k}')
                marked = [c for c in sent if f'cmd mark tm_E_{k}' in c]
                self.assertEqual(len(marked), 1, sent)          # once, in the target's own (or the ride's) batch
                self.assertEqual(marked[0] is sent[-1], not p.get('crouch'))   # crouch: the release batch follows
            A.marks = False
            sent.clear()
            r = tm.run_one(A, {'key': 'E'}, 2, ride, 'tel', os.path.join(d, 'host', 'T2MPFix.log'))
            self.assertIsNone(r['mark'])
            self.assertFalse([c for b in sent for c in b if c.startswith('cmd mark tm_')])
            A.marks = True

            def timeout(lane, cmds, tel):
                raise tm.TelemetryTimeout('telemetry: never arrived')
            tm.batch = timeout
            r = tm.run_one(A, {'key': 'W'}, 3, stand, 'tel', os.path.join(d, 'host', 'T2MPFix.log'))
            self.assertEqual((r['ok'], r['mark']), (False, 'tm_W_3'))
            # item 2c: the batch that stands the player up again comes after the judgement, so its late telemetry can't fail it
            for z, ok in ((9, True), (5, False)):
                p = dict(crouch, pos=(0, 9, z))
                tm.batch = lambda lane, cmds, tel: (timeout if cmds[0] == 'cmd bind crouch' and len(cmds) == 2 else fake_batch)(lane, cmds, tel)
                r = tm.run_one(A, {'key': 'C'}, 1, p, 'tel', os.path.join(d, 'host', 'T2MPFix.log'))
                self.assertEqual((r['ok'], 'late' in r['why']), (ok, True), r)

            def hung(lane, cmds, tel):       # the game never ran it: the player may still be crouched
                raise tm.NoStatus('the game did not run it')
            tm.batch = lambda lane, cmds, tel: (hung if cmds[0] == 'cmd bind crouch' and len(cmds) == 2 else fake_batch)(lane, cmds, tel)
            r = tm.run_one(A, {'key': 'C'}, 1, dict(crouch, pos=(0, 9, 9)), 'tel', os.path.join(d, 'host', 'T2MPFix.log'))
            self.assertFalse(r['ok'], r)
        finally:
            tm.lanes, tm.batch = old

    def test_frozen(self):
        self.assertTrue(self.tm.frozen([(100 * k, 0, 0, 3, 500) for k in range(20)]))
        self.assertFalse(self.tm.frozen([(100 * k, 0, 0, 3, 500 + 100 * k) for k in range(20)]))
        self.assertFalse(self.tm.frozen([(100 * k, 0, 0, 3, 500) for k in range(5)]))       # too short to tell

    def test_batch_lines_wait_for_the_status_row(self):
        # T2MPFix flushes the CSV every 120 frames: the file can end mid-batch, even mid-line (session 5's race)
        old = ('M,1,5,qa cmd mark testmap 1 1\nM,2,5,qa place 1 2 3\nL,3,6,20,1,2,3\nM,4,7,qa status\n')
        new = 'M,10,9,qa cmd mark testmap 1 2\nM,11,9,qa place 1 2 3\nL,12,9,20,1,2,9.5\nL,13,10,20,1,2,9.0\n'
        self.assertIsNone(self.tm.batch_lines(old + new, 'testmap 1 2'))                      # status not there yet
        self.assertIsNone(self.tm.batch_lines(old + new + 'M,14,10,qa sta', 'testmap 1 2'))   # half a line
        got = self.tm.batch_lines(old + new + 'M,14,10,qa status\nL,15,10,20,1,2,8\n', 'testmap 1 2')
        self.assertEqual(len(got), 5)
        # the repeated place command: only this batch's rows, not the previous batch's
        self.assertEqual(self.tm.rows_in(got, 'qa place 1 2 3'), [(12.0, 1.0, 2.0, 9.5), (13.0, 1.0, 2.0, 9.0)])
        self.assertEqual(self.tm.rows_in(got, 'qa nothing'), [])

    def test_exit_and_end(self):
        # after the debrief's Continue: the next mission runs at its start (exit), or nothing runs (end: the menu)
        rows = [(100 * k, 0, 118, 3, 9000) for k in range(20)]
        running = [(100 * k, 0, -16, 3, 200 + 100 * k) for k in range(30)]
        idle = [(100 * k, 0, 44, 3, 9000) for k in range(30)]
        ex = {'pos': (0, 104, 3), 'expect': 'exit', 'next_start': (0, -16, 3)}
        end = {'pos': (0, 30, 3), 'expect': 'end'}
        self.assertTrue(self.tm.judge(ex, rows, '', '', None, running)[0])
        self.assertFalse(self.tm.judge(ex, rows, '', '', None, idle)[0])
        self.assertFalse(self.tm.judge(ex, rows, '', '', None, None)[0])                  # no debrief
        self.assertTrue(self.tm.judge(end, rows, '', '', None, idle)[0])
        self.assertFalse(self.tm.judge(end, rows, '', '', None, running)[0])
        self.assertFalse(self.tm.judge(end, rows, '', '', None, None)[0])


if __name__ == '__main__':
    unittest.main(verbosity=1)
