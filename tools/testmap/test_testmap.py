"""Offline checks of the test-FM spec and generator: python3 -I tools/testmap/test_testmap.py

The geometry model is the generator's own: brushes are applied in order and the last brush that contains a point
decides its medium (Dark CSG order); outside every brush is solid. These checks catch layout mistakes before a
DromEd build; they don't replace the in-game checks of tools/qa/testmap.sh.
"""
import os, struct, sys, tempfile, unittest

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
        order = ['load_file tm1_br.mis', 'dbmod_load tm1_obj.dml', 'dbmod_load tm1_link.dml', 'portalize',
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


if __name__ == '__main__':
    unittest.main(verbosity=1)
