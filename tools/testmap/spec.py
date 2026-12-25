"""Test-mission layout: the single source of truth for the T2MPFix test FM.

Mission 1 is a test range: a lit hub surrounded by eight rooms on a 68-unit grid, each zone at known coordinates.
Mission 2 is one small room with an exit. gen.py turns this file into brushes, DML, DromEd build scripts, FM strings,
zones.json and docs/TESTMAP.md; test_testmap.py checks it. Units are Dark units (about a foot).

Coordinates: x east, y north, z up. A floor is at z 0 unless a zone says otherwise. Every `place` target is the
player's centre: a standing player's centre is PLAYER['stand_z'] above the floor it stands on.

Nothing here is game data: only archetype, property and link *names* (as DromEd's dump_props_full lists them),
numbers and our own layout.

Object names must not be archetype names (compared without case): DromEd's DML `Create` silently makes nothing when
the name is taken (Observed: "door1", "key1" and "servant" clash with the gamesys archetypes Door1, Key1, servant).
build.sh checks every object and link in the saved missions (gen.py --check).

TESTMAP_MUTANT (environment) builds a deliberately broken FM for a judge's mutation twin; testmap.sh refuses to run
with it set. 'dry_pool': zone W's basin without its water (the swim targets must FAIL). Rebuild without it afterwards.
"""
import os

MUTANT = os.environ.get('TESTMAP_MUTANT', '')
assert MUTANT in ('', 'dry_pool'), f'unknown TESTMAP_MUTANT {MUTANT!r}'

# ---- the player (see docs/results/2026-12-09-test-missions.md: numbers marked there as Observed / Derived) -----------
# Observed in Thief2MP.exe 1.29 (0x548f10): 5 submodels at z +1.8 (head sphere r 1.2), -0.6 (body sphere r 1.2),
# -2.2, -2.6, -3.0 (points; -3.0 = foot). Crouching lowers the head by 2.03 (pose table 0x88ce08; Derived).
PLAYER = {
    'radius': 1.2,         # sphere radius of the player's physics model
    'stand_z': 3.0,        # centre above the floor (Observed live: start marker z 3 -> player z 3.000 on floor 0)
    'height': 6.0,         # floor to top of head when standing: 3.0 + 1.8 + 1.2
    'crouch_height': 3.97, # floor to top of head when crouching (the centre stays at stand_z; the head moves down)
}

GRID = 68               # distance between room centres
HALF = 28               # half-width of a grid room: walls between rooms are GRID - 2*HALF = 12 thick
DOOR_W, DOOR_H = 6, 9   # plain doorway between rooms

TEX = {                 # family/name from the template's TXLIST (families core_1, core_2, water, mine)
    'floor': 'core_1/cobls1', 'wall': 'core_2/stone2', 'hub': 'core_1/ftile3', 'detail': 'core_2/wdplanks',
    'ledge': 'core_1/granit2', 'water': 'water/blin', 'lava': 'water/l3in', 'pad': 'core_2/mosaic1',
    'tunnel': 'core_2/bricks', 'exit': 'core_2/marble',
}


# ---- building blocks ---------------------------------------------------------------------------------------------------
class Brush:
    """Axis-aligned box. kind: air | solid | water | flow. room=True turns it into a room brush (all walkable air and
    water must be in a room). A flow brush changes no medium: it puts the water inside it in flow group `group`."""
    def __init__(self, kind, box, tex=None, room=None, note='', group=None):
        x0, x1, y0, y1, z0, z1 = box
        assert x0 < x1 and y0 < y1 and z0 < z1, box
        assert (kind == 'flow') == (group is not None) and (kind == 'flow' or tex), (kind, group, tex)
        self.kind, self.box, self.tex, self.note, self.group = kind, tuple(float(v) for v in box), tex, note, group
        self.room = (kind in ('air', 'water')) if room is None else room

    def contains(self, p, eps=1e-6):
        x0, x1, y0, y1, z0, z1 = self.box
        return x0 - eps <= p[0] <= x1 + eps and y0 - eps <= p[1] <= y1 + eps and z0 - eps <= p[2] <= z1 + eps


class Obj:
    """A concrete object made with DML `Create <arch> "<name>"`. props: [(property, value)], value = DML text for a
    one-value property, or a dict {field: DML text} for a block. heading in degrees (0 = DromEd's 0)."""
    def __init__(self, name, arch, pos=None, heading=None, props=(), note=''):
        self.name, self.arch, self.pos, self.heading, self.props, self.note = name, arch, pos, heading, list(props), note


class Link:
    def __init__(self, src, dst, rel, fields=None):
        self.src, self.dst, self.rel, self.fields = src, dst, rel, fields or {}


class Place:
    """A `place x y z` target. expect: kind + numbers that tools/qa/testmap.py checks (see EXPECT_KINDS).
    steps: QA commands run right after the place (e.g. walk forward); crouch: crouch before the place, stand after.
    walk ((x, y), (x, y)): a straight walk at the target's z that a standing player fits along (test_testmap checks).
    The player keeps the start heading (north, +y), so `forward` walks north and `sidestep 1` east."""
    def __init__(self, label, pos, expect, steps=(), crouch=False, **kw):
        assert expect in EXPECT_KINDS, expect
        self.label, self.pos, self.expect, self.args = label, tuple(float(v) for v in pos), expect, kw
        self.steps, self.crouch = list(steps), crouch


EXPECT_KINDS = {
    'stand': 'stays standing: from 0.5 s on z within 0.5 of the start z and within 0.5 sideways',
    'fall': 'falls and lands: final z = args.land_z (within 0.5)',
    'swim': 'ends in the water, swimming: final z below args.surface_z and the last heartbeat has mode 2',
    'ride': 'moves with a moving platform: position changes by at least args.min_move while on it, from 1.2 s after the place until '
            'the player first drops below args.retry_min_z (the place is repeated until they are above it after 1.2 s: the '
            'platform position is unknown)',
    'teleport': 'passes within 2 of args.dest after walking onto the pad (placing a player inside a trigger does not '
                'fire it)',
    'climb': 'climbs: final z (args.peak: highest z) at least args.rise above the start (stairs, ladder, rope, mantle); '
             'args.rise 0 = must NOT climb (final z less than 0.5 up), but must jump (highest z at least 1 up)',
    'gate': 'walks along args.axis (0 x, 1 y) and crosses args.at (args.cross true) or stays short of it, but comes '
            'within 3 of it (false)',
    'lava': 'stays in the lava: with damage_fix=1 T2MPFix.log shows the damage and the player dies, with 0 no damage and the player is '
            'alive at the end',
    'look': 'a screenshot for the owner (lighting, AI, items); judged as stand',
    'exit': 'completes the goal: the debrief shows (sim time stops); after Continue mission 2 runs, the '
            'player within 1 of args.next_start',
    'end': 'completes the last mission\'s goal: the debrief shows; after Continue no mission runs (the main menu)',
}


def box_at(cx, cy, hx, hy, z0, z1):
    return (cx - hx, cx + hx, cy - hy, cy + hy, z0, z1)


def cell(i, j, z1, tex, z0=0):
    """The air of grid room (i, j): centre (i*GRID, j*GRID), 2*HALF square, floor z0, ceiling z1."""
    return Brush('air', box_at(i * GRID, j * GRID, HALF, HALF, z0, z1), tex)


def stand(x, y, floor=0.0):
    return (x, y, floor + PLAYER['stand_z'])


JUMP = ['cmd bind jump 1', 'wait 400', 'cmd bind jump 0']    # a bare `jump` toggles a held jump (Observed)
FROB = ['cmd bind use_item 1', 'wait 200', 'cmd bind use_item 0']   # frobs the object in the view centre (Observed)
# `+lookup` is a held key: it pitches the view up until `-lookup` releases it; a second `+lookup` without the release
# does nothing (Observed 2026-12-09). Climbing a ladder or rope goes up only while the view is pitched up.
LOOK_UP = ['cmd bind -lookup', 'cmd bind +lookup', 'wait 1500']
LOOK_LEVEL = ['cmd bind -lookup', 'cmd bind lookcenter']


def walk(verb, ms, jump_at=None, hold=400):
    """QA steps: hold a movement binding for ms (optionally press jump after jump_at ms and hold it for `hold` ms),
    then release it. Speeds 1-2 creep: the player stops at a ledge edge instead of walking off (Observed); use 4."""
    k, v = verb.split()
    if jump_at is None:
        return [f'cmd bind {verb}', f'wait {ms}', f'cmd bind {k} 0']
    return [f'cmd bind {verb}', f'wait {jump_at}', 'cmd bind jump 1', f'wait {hold}', 'cmd bind jump 0',
            f'wait {max(ms - jump_at - hold, 0)}', f'cmd bind {k} 0']


def light(name, x, y, z, brightness=120, radius=0):
    """An invisible point light (HackLight) baked into the lightmaps when DromEd relights."""
    return Obj(name, '"HackLight"', (x, y, z), props=[('Light', {'brightness': brightness,
                                                                  'radius (0 for infinite)': radius})])


# ---- rooms: air volumes; a zone names the rooms it needs, and only those are built ------------------------------------
ROOMS = {
    'hub': cell(0, 0, 20, TEX['hub']),
    'n':   cell(0, 1, 20, TEX['floor']),
    'ne':  cell(1, 1, 32, TEX['floor']),
    'e':   cell(1, 0, 20, TEX['floor']),
    'se':  cell(1, -1, 20, TEX['floor']),
    's':   cell(0, -1, 40, TEX['floor']),
    'sw':  cell(-1, -1, 24, TEX['floor']),
    'w':   cell(-1, 0, 20, TEX['floor']),
    'nw':  cell(-1, 1, 44, TEX['floor']),
    'c2':  Brush('air', (-132, -108, -12, 12, 0, 12), TEX['tunnel']),        # room behind the crawlspace
    'x':   Brush('air', (-12, 12, 108, 132, 0, 12), TEX['exit']),           # exit room north of n
}
WALL0, WALL1 = HALF, GRID - HALF          # a wall between two grid rooms spans 28..40 from the nearer centre


def doorway(a, b, w=DOOR_W, h=DOOR_H, at=0.0):
    """Air through the wall between grid rooms a and b (names in ROOMS); `at` shifts it along the wall."""
    (ax0, ax1, ay0, ay1, _, _), (bx0, bx1, by0, by1, _, _) = ROOMS[a].box, ROOMS[b].box
    if ax1 <= bx0 or bx1 <= ax0:          # side by side in x: the wall is perpendicular to x
        x0, x1 = (ax1, bx0) if ax1 <= bx0 else (bx1, ax0)
        cy = (max(ay0, by0) + min(ay1, by1)) / 2 + at
        return Brush('air', (x0, x1, cy - w / 2, cy + w / 2, 0, h), TEX['wall'], note=f'doorway {a}-{b}')
    y0, y1 = (ay1, by0) if ay1 <= by0 else (by1, ay0)
    cx = (max(ax0, bx0) + min(ax1, bx1)) / 2 + at
    return Brush('air', (cx - w / 2, cx + w / 2, y0, y1, 0, h), TEX['wall'], note=f'doorway {a}-{b}')


# plain connections, built when both rooms are built
CONNECTIONS = [('hub', 's'), ('hub', 'e'), ('hub', 'w'), ('nw', 'w'), ('ne', 'e'), ('se', 'e'), ('sw', 'w'),
               ('n', 'x')]


class Zone:
    def __init__(self, key, title, tests, rooms, brushes=(), objects=(), links=(), places=(), dml_post=()):
        self.key, self.title, self.tests, self.rooms = key, title, tests, list(rooms)
        self.brushes, self.objects, self.links = list(brushes), list(objects), list(links)
        self.places, self.dml_post = list(places), list(dml_post)


R, H = PLAYER['radius'], PLAYER['height']
TIGHT = round(2 * R + 0.5, 2)             # a one-player doorway


def _hub():
    start = Obj('StartingPoint', '"Marker"', stand(0, -20), heading=90,
                props=[('Scripts', {'Script 0': '"VictoryCheck"'})])
    return Zone('H', 'hub / arena', 'idle baseline, 8 players, spawn point', ['hub'],
                objects=[start], links=[Link('StartingPoint', 'Garrett', 'PlayerFactory')],
                places=[Place('hub centre', stand(0, 0), 'stand'), Place('start', stand(0, -20), 'stand')])


def _doors():
    w = [TIGHT, round(TIGHT + 1.0, 2), 4.2]   # the 4.2-wide one gets a real 4x8 door, with 0.1 slack all round
    h = [8, 8, 8.2]
    br = [doorway('hub', 'n', w=w[i], h=h[i], at=x) for i, x in enumerate((-14, 0, 14))]
    for b, label in zip(br, ('tight', 'loose', 'door')):
        b.note = f'doorway hub-n {label}'
    # Wood4x8: unlocked rotating door, centre of the doorway, z floor + 4; heading 180 swings it north (away from the hub)
    door = Obj('tm_door', '"Wood4x8"', (14, 34, 4), heading=180, note='frob to open')
    pl = [Place(f'before the {n} doorway', stand(x, 24), 'stand') for n, x in (('tight', -14), ('loose', 0), ('door', 14))]
    pl += [Place(f'walk north through the {n} doorway', stand(x, 24), 'gate', steps=walk('forward 2', 5000),
                 axis=1, at=42.0, cross=True) for n, x in (('tight', -14), ('loose', 0))]
    pl += [Place('walk into the closed door', stand(14, 24), 'gate', steps=walk('forward 2', 4000), axis=1, at=35.0,
                 cross=False),
           Place('frob the door, walk through', stand(14, 29.5), 'gate', axis=1, at=42.0, cross=True,
                 steps=FROB + ['wait 2500'] + walk('forward 2', 5000))]
    pl.append(Place('beyond the doorways', stand(0, 46), 'stand'))
    return Zone('D', 'doors', 'one-player doorways in the hub north wall; sticking on door frames (steer bug)',
                ['hub', 'n'], brushes=br, objects=[door], places=pl)


def _stairs_drops():
    br = [Brush('solid', (-96, -60, 76, 96, 0, 12), TEX['ledge'], note='balcony, top z 12')]
    for k in range(12):                    # 12 steps, rise 1, run 2, up to the balcony going north (rise 2 blocks)
        br.append(Brush('solid', (-96, -84, 52 + 2 * k, 76, 0, k + 1), TEX['detail'], note=f'step {k + 1}'))
    br.append(Brush('solid', (-56, -44, 44, 56, 0, 30), TEX['ledge'], note='tower, top z 30'))
    return Zone('SF', 'stairs and drops', 'ground following on stairs; gravity prediction and fall damage',
                ['nw', 'w'], brushes=br,
                places=[Place('foot of the stairs', stand(-90, 47), 'stand'),
                        Place('walk up the stairs', stand(-90, 47), 'climb', steps=walk('forward 2', 8000), rise=11.5),
                        Place('on the balcony', stand(-78, 86, 12), 'stand'),
                        Place('balcony edge, steps off south-east', stand(-66, 77.5, 12), 'stand'),
                        Place('above the floor beside the balcony (12 drop)', (-66, 70, 15), 'fall', land_z=3.0),
                        Place('on the tower (30 high)', stand(-50, 50, 30), 'stand'),
                        Place('above the floor beside the tower (30 drop, heavy damage)', (-50, 62, 33), 'fall',
                              land_z=3.0)])


MANTLE = (2.0, 3.0, 4.5, 6.0, 8.0, 10.0)   # knee .. head height, near the reach limit, above it
MANTLE_MAX = 8.0                           # highest ledge expected to be mantled (inferred: about 8.3 to 9.5)
MANTLE_X = (-24, -16, -8, 8, 16, 24)       # ledges 6 wide along the north wall of n; x -5..5 stays free for the
                                           # walk north into the exit room (doorway n-x at x -3..3)


def _mantle():
    br, pl = [], []
    for h, x in zip(MANTLE, MANTLE_X):
        br.append(Brush('solid', (x - 3, x + 3, 84, 96, 0, h), TEX['ledge'], note=f'mantle ledge {h}'))
        pl.append(Place(f'in front of the {h} ledge', stand(x, 81), 'stand'))
        pl.append(Place(f'run and jump at the {h} ledge', stand(x, 81), 'climb', steps=walk('forward 2', 3500, 300, 1500),
                        rise=h - 0.5 if h <= MANTLE_MAX else 0))
        pl.append(Place(f'on the {h} ledge', stand(x, 90, h), 'stand'))
    return Zone('M', 'mantle', 'mantling onto ledges 2 to 10 high', ['n'], brushes=br, places=pl)


def _crawl():
    # through the 12-thick wall between w (x -96..-40) and c2 (x -132..-108): x -108..-96 at y 0
    ch = 5.0                               # between the crouched (3.97) and the standing (6.0) height
    br = [Brush('air', (-108, -96, -2.0, 2.0, 0, ch), TEX['tunnel'], note=f'crawlspace, {ch} high')]
    return Zone('C', 'crawlspace', 'crouch-only tunnel: the ObjPosUpdate fallback', ['w', 'c2'], brushes=br,
                places=[Place('mouth of the crawlspace (w side)', stand(-92, 0), 'stand'),
                        Place('walk west into it standing: blocked', stand(-92, 0), 'gate',
                              steps=walk('sidestep -1', 4000), axis=0, at=-96.5, cross=False),
                        Place('walk west into it crouched: gets in', stand(-91, 0), 'gate', crouch=True,
                              steps=walk('sidestep -1', 8000), axis=0, at=-98.0, cross=True),
                        Place('behind the crawlspace', stand(-120, 0), 'stand')])


FLOWS = {1: ('bl', 'water/blin', 'water/blout'), 2: ('l3', 'water/l3in', 'water/l3out')}   # FLOW_TEX entries


def _ladder_rope():
    br = [Brush('solid', (44, 96, 84, 96, 0, 18), TEX['ledge'], note='ladder ledge, top z 18')]
    # heading 270: the ladder's climbable +x side faces the room (90 put it against the wall: no climbing, Observed)
    ladder = Obj('ladder1', '"ladder18"', (56, 84 - 0.25, 9), heading=270, note='18 high, against the ledge face')
    # PhysRope is stored {length, ?, desired length}: DML "Desired Length" fills the third dword only, and with the first
    # at 0 no rope appeared (Observed 2026-12-09). LG's MISS9 579 stores {24.94, 1, 30.0}.
    rope = Obj('rope1', '"PlacedRope"', (76, 64, 31), props=[('PhysRope', {'Desired Length': 30.0, 'Length': 30.0})],
               note='hangs from z 31 down to about z 1 (with 26 its end hung at about z 8.5: out of reach)')
    return Zone('LR', 'ladder and rope', 'climbing a ladder and a rope', ['ne', 'e'], brushes=br,
                objects=[ladder, rope],
                places=[Place('foot of the ladder', stand(56, 81), 'stand'),
                        # forward + jump grabs the ladder; with a level view forward then does nothing (the player hangs
                        # at z 4.1); with the view up it climbs at about 1.9/s; at the top a level view + forward steps
                        # onto the ledge (Observed 2026-12-09, same on LG's MISS2 ladder 513)
                        Place('jump onto the ladder, look up, climb, step onto the ledge', stand(56, 81), 'climb',
                              steps=walk('forward 2', 1300, 300) + LOOK_UP + ['cmd bind forward 2', 'wait 10000'] +
                              LOOK_LEVEL + ['wait 2500', 'cmd bind forward 0'], rise=17.5),
                        Place('on the ladder ledge', stand(70, 90, 18), 'stand'),
                        Place('below the rope', stand(76, 60), 'stand'),
                        Place('jump onto the rope, look up, climb, let go', stand(76, 60), 'climb', peak=True, rise=6.0,
                              steps=walk('forward 2', 1500, 200) + LOOK_UP +
                              walk('forward 2', 5000) + JUMP + ['wait 1500'] + LOOK_LEVEL)])


def _pool():
    pool = (56, 80, -12, 12, -12, -1)
    br = [Brush('air', (56, 80, -12, 12, -12, 0), TEX['water'], note='pool basin (room)'),
          Brush('water', pool, TEX['water'], room=False, note='pool, 11 deep, surface z -1'),
          Brush('flow', pool, group=1, note='pool flow group 1 (bl)')]
    if MUTANT == 'dry_pool':               # mutation twin of the swim judge: the basin without its water
        br = br[:1]
    for k in range(11):                    # exit steps at the east end, rise 1, run 1.5, tops -11 .. -1 (rise 2 stopped a
        x0 = 63.5 + 1.5 * k                # swimmer at x 75, Observed)
        br.append(Brush('solid', (x0, 80, -4, 4, -12, -11 + k), TEX['ledge'], note=f'pool step {k + 1}'))
    flow = Obj('flow_pool', '"Water Blue Flow Group"', props=[('FlowGroup', 1)])
    return Zone('W', 'pool', 'swimming; climbing out of water', ['e', 'hub'], brushes=br, objects=[flow],
                places=[Place('west edge of the pool', stand(52, 0), 'stand'),
                        Place('in the pool', (64, 0, -6), 'swim', surface_z=-1.0),
                        Place('run off the edge into the pool', stand(54, 0), 'swim', steps=walk('sidestep 4', 1500),
                              surface_z=-1.0),
                        Place('swim east up the steps and out (jump held)', (68, 0, -4), 'gate', axis=0, at=81.0,
                              cross=True, steps=walk('sidestep 4', 8000, 100, 7800))])


def _lava():
    trough = (56, 80, -76, -60, -4, 0)
    br = [Brush('water', trough, TEX['lava'], note='lava trough, 4 deep'),
          Brush('flow', trough, group=2, note='lava flow group 2 (l3)')]
    flow = Obj('flow_lava', '"Lava Flow Group"', props=[('FlowGroup', 2)], note='FireStim 10 inherited')
    return Zone('V', 'lava', 'damage_fix: lava (a flow group FireStim) hurts in multiplayer', ['se', 'e'],
                brushes=br, objects=[flow],
                places=[Place('beside the lava', stand(68, -54), 'stand'),
                        Place('in the lava', stand(68, -68, -4), 'lava', surface_z=0.0)])


def lift(name, x, y, z0, z1, active, speed, pause, button=False):
    """hammLift platform (6 x 6 x 0.945) on two TerrPts; TPath both ways. active: cycles by itself (StdElevator only)."""
    a, b = f'{name}_tp0', f'{name}_tp1'
    props = [('MovingTerrain', {'Active': active})]
    if active:
        props.append(('Scripts', {'Script 0': '"StdElevator"', "Don't Inherit": True}))
    objs = [Obj(a, '"TerrPt"', (x, y, z0)), Obj(b, '"TerrPt"', (x, y, z1)),
            Obj(name, '"hammLift"', (x, y, z0), props=props, note='top surface about 0.47 above its position')]
    f = {'Speed': speed, 'Pause (ms)': pause, 'Path Limit?': True}
    links = [Link(a, b, 'TPath', f), Link(b, a, 'TPath', f), Link(name, a, 'TPathInit'), Link(name, b, 'TPathNext')]
    return objs, links


LIFT_TOP = 0.47                            # hammLift: top surface above its position (PhysDims size z 0.945, centred)


def _elevators():
    # s room (x -28..28, y -96..-40). A block (top z 24) runs across it with a passage at the east end; the lifts
    # run up its south face, so a player on a lift faces the block (north) and its buttons.
    br = [Brush('solid', (-28, 20, -62, -50, 0, 24), TEX['ledge'], note='landing block, top z 24')]
    y = -62.5 - 3                          # lifts 0.5 off the block face: room for the buttons
    o1, l1 = lift('e1', -14, y, 0.5, 8.5, True, 3.0, 2000)
    o2, l2 = lift('e2', 2, y, 0.5, 24.5, False, 4.0, 0)
    # buttons at eye height (centre + about 2.6, Derived from screenshots): frob hits the object in the view centre
    buttons = [Obj('e2_up', '"Button"', (2, -62.13, 0.5 + LIFT_TOP + 5.6), heading=0,
                   note='on the block face behind the lift, at eye height for a player on it: calls it up'),
               Obj('e2_down', '"Button"', (8, -62.13, 5.5), heading=0, note='beside the lift: calls it down')]
    links = l1 + l2 + [Link('e2_up', 'e2_tp1', 'ControlDevice'), Link('e2_down', 'e2_tp0', 'ControlDevice')]
    on_e2 = stand(2, y, 0.5 + LIFT_TOP)
    return Zone('E', 'elevators', 'relobj != 0: E1 cycles 0.5..8.5 by itself; E2 rides 0.5..24.5 on its button',
                ['s', 'hub'], brushes=br, objects=o1 + o2 + buttons, links=links,
                places=[Place('beside the lifts', stand(-4, -80), 'stand'),
                        Place('ride E1 (retries until on it)', stand(-14, y, 8.5 + LIFT_TOP), 'ride', min_move=6.0,
                              retry_min_z=3.5, on='e1'),
                        # E2 stays at the top afterwards: this target runs once per game run (no top button yet)
                        Place('on E2 at the bottom, frob the up button', on_e2, 'climb', rise=20.0, peak=True, on='e2',
                              steps=FROB + ['wait 9000'])])


def _platform_teleport():
    # sw room (x -96..-40, y -96..-40)
    objs, links = lift('plat', -88, -84, 0.5, 0.5, True, 3.0, 1000)
    objs[1].pos = (-56, -84, 0.5)          # second point 32 east: a horizontal path
    pad = Obj('tele_pad', '"BoundsTrigger"', (-88, -52, 2),
              props=[('PhysDims', {'Size': (4.0, 4.0, 4.0)}),
                     ('Scripts', {'Script 0': '"TrigOBBPlayer"', "Don't Inherit": True})], note='4x4x4 player trigger')
    dest = Obj('tele_dest', '"TeleportTrap"', (-50, -52, 3), heading=90, note='the trap position is the destination')
    links += [Link('tele_pad', 'tele_dest', 'ControlDevice'), Link('tele_dest', 'StartingPoint', 'ControlDevice')]
    return Zone('PT', 'platform and teleport', 'relobj != 0 sideways; a 38-unit teleport (snap)', ['sw', 'w'],
                objects=objs + [pad, dest], links=links,
                places=[Place('ride the platform (retries until on it)', stand(-72, -84, 0.5 + LIFT_TOP), 'ride',
                              min_move=6.0, retry_min_z=3.6, on='plat'),
                        # fires once per game run: a second walk-on in the same run did nothing (Observed)
                        Place('walk onto the teleport pad', stand(-88, -58), 'teleport', dest=(-50.0, -52.0, 3.0),
                              steps=walk('forward 2', 1000))])


def _ai():
    pts = [(-18, -8), (18, -8), (18, 18), (-18, 18)]
    objs = [Obj(f'patrol{k}', '"TrolPt"', (x, y, 3)) for k, (x, y) in enumerate(pts)]
    links = [Link(f'patrol{k}', f'patrol{(k + 1) % 4}', 'AIPatrol') for k in range(4)]
    objs.append(Obj('tm_servant', '"FemServ3"', (-18, -8, 3.5), props=[('AI_Patrol', True)],
                    note='servant: never hostile (AI_NonHst on the archetype)'))
    return Zone('A', 'AI patrol', 'AI ghosts (stock): a non-hostile servant walks a loop in the hub', ['hub'],
                objects=objs, links=links, places=[Place('watch the patrol', stand(0, -26), 'look')])


def _items():
    tz = 1.288                             # table position z above the floor; items go about 1.6 above that
    objs = [Obj('table1', '"table"', (-68, 14, tz)),
            Obj('loot1', '"GoldCoinStack"', (-69.5, 14, tz + 1.6)),
            Obj('tm_key', '"Key3"', (-68, 14, tz + 1.6)),
            Obj('arrows1', '"broadhead"', (-66.5, 14, tz + 1.6)),
            Obj('body1', '"MaleServ1"', (-58, -10, 0.5), note='posed corpse (M-PosedCorpse), carryable')]
    return Zone('I', 'items and body', 'pickups and carrying', ['w', 'hub'], objects=objs,
                dml_post=['+MetaProp "body1" "M-PosedCorpse"'],
                places=[Place('at the table', stand(-68, 8), 'look'), Place('at the body', stand(-58, -16), 'look')])


def exit_goal(trig_pos, goal_pos):
    """A player trigger (8 x 8 x 4) that completes goal 0 (the mission's only goal, visible from the start)."""
    trig = Obj('exit_trig', '"BoundsTrigger"', trig_pos,
               props=[('PhysDims', {'Size': (8.0, 8.0, 4.0)}),
                      ('Scripts', {'Script 0': '"TrigOBBPlayer"', "Don't Inherit": True})])
    goal = Obj('exit_goal', '"QuestVarTrap"', goal_pos, props=[('TrapQVar', '"=1:goal_state_0"')])
    return ([trig, goal], [Link('exit_trig', 'exit_goal', 'ControlDevice')],
            ['+QuestVar "goal_state_0" = 0', '+QuestVar "goal_visible_0" = 1'])


def _exit():
    objs, links, post = exit_goal((0, 122, 2), (0, 112, 1))
    return Zone('X', 'exit', 'mission change: the only goal completes and mission 2 starts', ['n', 'x'],
                objects=objs, links=links, dml_post=post,
                places=[Place('walk into the exit trigger', stand(0, 104), 'exit', next_start=(0.0, -16.0, 3.0),
                              steps=walk('forward 2', 3000), walk=((0.0, 46.0), (0.0, 122.0)))])


ZONES = [_hub(), _doors(), _stairs_drops(), _mantle(), _crawl(), _ladder_rope(), _pool(), _lava(), _elevators(),
         _platform_teleport(), _ai(), _items(), _exit()]


# ---- mission 2: one room with an exit ----------------------------------------------------------------------------------
ROOMS['m2'] = Brush('air', (-24, 24, -24, 24, 0, 16), TEX['hub'])
ROOMS['m2x'] = Brush('air', (-8, 8, 36, 52, 0, 12), TEX['exit'])     # exit room north of m2


def _mission2():
    start = Obj('StartingPoint', '"Marker"', stand(0, -16), heading=90,
                props=[('Scripts', {'Script 0': '"VictoryCheck"'})])
    door = Brush('air', (-3, 3, 24, 36, 0, 9), TEX['wall'], note='doorway m2-m2x')
    objs, links, post = exit_goal((0, 44, 2), (0, 30, 1))
    return Zone('M2', 'mission 2 room', 'the mission change arrived; the exit ends the campaign', ['m2', 'm2x'],
                brushes=[door], objects=[start] + objs, links=[Link('StartingPoint', 'Garrett', 'PlayerFactory')] + links,
                dml_post=post,
                places=[Place('mission 2 start', stand(0, -16), 'stand'),
                        Place('walk into the exit trigger', stand(0, 30), 'end', steps=walk('forward 2', 3000),
                              walk=((0.0, -16.0), (0.0, 44.0)))])


MISSION2 = _mission2()

ARCHETYPE_TARGETS = {'Garrett'}     # link targets that are archetypes, not objects of the mission

AMBIENT = (160, 160, 160)

# Script modules (.osm) every mission loads, as LG's do (all 15 load convict, 13 also gen). Without them no script runs:
# no StdDoor, StdButton, TrigOBBPlayer, TrapTeleporter, VictoryCheck (Observed 2026-12-09: empty ScrModules chunk;
# doors, buttons, triggers and the exit did nothing; E1 still cycled, MovingTerrain needs no script).
SCRIPT_MODULES = ('convict', 'gen')

MISSIONS = {
    1: {'title': 'T2MPFix test range', 'zones': ZONES, 'goal': 'Walk into the exit room (north of the mantle room).'},
    2: {'title': 'T2MPFix test range: mission 2', 'zones': [MISSION2], 'goal': 'Mission 2: walk into the exit room (north) to end the test.'},
}
