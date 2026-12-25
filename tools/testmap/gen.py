"""Generate the T2MPFix test FM sources from spec.py.

  python3 -I tools/testmap/gen.py --template <tmpl_tex.mis> --out <dir> [--zones H,D,...] [--doc docs/TESTMAP.md]
  python3 -I tools/testmap/gen.py --check <tm<N>.mis> --mission N [--zones H,D,...]

Writes into <dir>:
  tm<N>_br.mis        the template with our brushes (and nothing else changed)
  tm<N>_obj.dml       Create blocks (//@pre phase)
  tm<N>_link.dml      links, metaproperties, stims, quest vars (second dbmod_load)
  tm<N>_build.cmd     DromEd command file: load, script modules, rooms, DML, portalize, lighting, rooms/AI paths,
                      save tm<N>.mis
                      (the tm prefix keeps DromEd's output away from the lane's own MISS<N>.MIS)
  fm/strings/missflag.str, fm/intrface/miss<N>/english/goals.str
  zones.json          place targets and expectations for tools/qa/testmap.py
--check reads a mission DromEd saved and lists every difference from the spec: a missing object, link or script
module (DromEd drops bad DML without a word: a name that is already an archetype's, a link with no block before the
next statement), a brush whose medium, centre or size differs, an object at another position or heading, and a
property in PROP_FIELDS with another value (a stale FM, built before a spec change, fails here).
The template is a DromEd-made empty mission with texture families (see build.sh). No game data is written here:
the template comes from the user's own DromEd.
"""
import argparse, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mis   # noqa: E402
import spec  # noqa: E402

MEDIA = {'solid': 0, 'air': 1, 'water': 2}


def select(zone_keys=None):
    """{mission: [Zone]} with mission 1 cut down to zone_keys (the hub is always kept)."""
    out = {}
    for n, m in spec.MISSIONS.items():
        zs = m['zones']
        if n == 1 and zone_keys:
            unknown = set(zone_keys) - {z.key for z in zs}
            if unknown:
                sys.exit(f'unknown zones: {sorted(unknown)}; known: {[z.key for z in zs]}')
            zs = [z for z in zs if z.key == 'H' or z.key in zone_keys]
        out[n] = zs
    return out


def layout(zones):
    """Brush list (ids 1..n in order) and objects/links for one mission."""
    rooms = []
    for z in zones:
        rooms += [r for r in z.rooms if r not in rooms]
    brushes = [spec.ROOMS[r] for r in rooms]
    brushes += [spec.doorway(a, b) for a, b in spec.CONNECTIONS if a in rooms and b in rooms]
    objects, links, post = [], [], []
    for r in rooms:                        # one light near the ceiling of each room, baked by relight_level
        x0, x1, y0, y1, z0, z1 = spec.ROOMS[r].box
        objects.append(spec.light(f'light_{r}', (x0 + x1) / 2, (y0 + y1) / 2, z1 - 2))
    for z in zones:
        brushes += z.brushes
        objects += z.objects
        links += z.links
        post += z.dml_post
    return rooms, brushes, objects, links, post


def fmt(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, float):
        return f'{v:.3f}'.rstrip('0').rstrip('.') if v != int(v) else f'{v:.1f}'
    if isinstance(v, (tuple, list)) and v and isinstance(v[0], (tuple, list)):
        return ' -> '.join(f'({fmt(x)})' for x in v)            # a path: (x, y) -> (x, y)
    if isinstance(v, (tuple, list)):
        return ', '.join(fmt(float(x)) for x in v)
    return str(v)


def heading_hex(deg):
    return format(round(deg % 360 * 65536 / 360) & 0xffff, 'x')


def dml_objects(objects):
    out = ['DML1', '//@pre', '']
    for o in objects:
        out += [f'Create {o.arch} "{o.name}"', '{']
        if o.pos is not None:
            out += ['\t+ObjProp "Position"', '\t{', f'\t\t"Location" {fmt(o.pos)}']
            if o.heading is not None:
                out.append(f'\t\t"Heading" {heading_hex(o.heading)}')
            out.append('\t}')
        for name, val in o.props:
            if isinstance(val, dict):
                out += [f'\t+ObjProp "{name}"', '\t{'] + [f'\t\t"{k}" {fmt(v)}' for k, v in val.items()] + ['\t}']
            else:
                out.append(f'\t+ObjProp "{name}" = {fmt(val)}')
        out += ['}', '']
    return '\n'.join(out) + '\n'


def dml_links(links, post):
    # Every link gets a block, empty without data: DromEd 1.29 swallows the statement after a bare `+Link` line
    # (probably read as the optional LinkID), and the parse never recovers (Observed: all later links were lost).
    out = ['DML1', '']
    for l in links:
        dst = l.dst if isinstance(l.dst, int) else f'"{l.dst}"'
        out += [f'+Link "{l.src}" {dst} "{l.rel}"', '{'] + [f'\t"{k}" {fmt(v)}' for k, v in l.fields.items()] + ['}']
    out += [''] + list(post)
    return '\n'.join(out) + '\n'


def build_cmd(n, brushes):
    out = [f'load_file tm{n}_br.mis'] + [f'script_load {s}' for s in spec.SCRIPT_MODULES]
    for i, b in enumerate(brushes, 1):
        if b.room:
            out += [f'brush_select {i}', 'brush_to_room 0']
    # objects before portalize (tried against the assert "Moving terrain ... didn't generate any cells": its cause was a lift without its TPath links)
    out += [f'dbmod_load tm{n}_obj.dml', f'dbmod_load tm{n}_link.dml', 'portalize', 'optimize',
            'set_lighting_mode 2', 'ambient %d %d %d' % spec.AMBIENT, 'relight_level 0', 'rooms_compile',
            'ai_build_path_database', f'wr_dump tm{n}_wr', f'save_mission tm{n}.mis', 'quit_game']
    return '\n'.join(out) + '\n'


def brush_records(brushes, tx):
    recs = []
    for i, b in enumerate(brushes, 1):
        x0, x1, y0, y1, z0, z1 = b.box
        pos, half = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), ((x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2)
        if b.kind == 'flow':
            recs.append(mis.fbrush(i, pos, half, b.group))
            continue
        if b.tex not in tx:
            sys.exit(f'texture {b.tex} is not in the template TXLIST')
        recs.append(mis.tbrush(i, MEDIA[b.kind], pos, half, tx[b.tex]))
    return recs


def missflag(missions):
    last = max(missions)
    lines = ['// T2MPFix test FM (generated by tools/testmap/gen.py)', '']
    for n in sorted(missions):
        lines.append(f'miss_{n}: "no_briefing,no_loadout{",end" if n == last else ""}"')
    return '\n'.join(lines) + '\n'


def goals(text):
    # Open: the MP debrief shows an empty goal line with this file, with LF and with CRLF (Observed 2026-12-09)
    return f'text_0: "{text}"\nfiction_0: "{text}"\n'


def zones_json(sel):
    out = {}
    for n, zones in sel.items():
        out[n] = [{'key': z.key, 'title': z.title, 'tests': z.tests,
                   'places': [{'label': p.label, 'pos': p.pos, 'expect': p.expect, 'steps': p.steps,
                               'crouch': p.crouch, **p.args} for p in z.places]}
                  for z in zones]
    return out


def testmap_md(sel):
    rows = ['# T2MPFix test FM: zones and coordinates', '',
            'Generated by `tools/testmap/gen.py` from `tools/testmap/spec.py`; do not edit by hand.',
            'Mission 1 is a test range, mission 2 a small follow-up. `place x y z` (QA channel) puts the local',
            f"player's centre there; a standing player's centre is {spec.PLAYER['stand_z']:g} above the floor.", '',
            '| Mission | Zone | What it tests | Place target | `place` | Expectation |', '|---|---|---|---|---|---|']
    for n, zones in sel.items():
        for z in zones:
            for p in z.places:
                args = ', '.join(f'{k} {fmt(v)}' for k, v in p.args.items())
                how = ('crouched; ' if p.crouch else '') + '; '.join(p.steps)
                rows.append(f'| {n} | {z.key} {z.title} | {z.tests} | {p.label} | `place {fmt(p.pos).replace(",", "")}` '
                            f'| {p.expect}{" (" + args + ")" if args else ""}{" after `" + how + "`" if how else ""} |')
    rows += ['', 'Expectations:', ''] + [f'- `{k}`: {v}' for k, v in spec.EXPECT_KINDS.items()]
    return '\n'.join(rows) + '\n'


def write(path, text, mode='w'):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, mode, newline='\n' if mode == 'w' else None) as f:
        f.write(text)


def generate(template, out, zone_keys=None, doc=None):
    os.makedirs(out, exist_ok=True)
    sel = select(zone_keys)
    tm = mis.read(template)
    tx = mis.txlist(tm)
    for n, zones in sel.items():
        rooms, brushes, objects, links, post = layout(zones)
        m = mis.read(template)
        mis.set_brushes(m, brush_records(brushes, tx))
        for g in sorted({b.group for b in brushes if b.kind == 'flow'}):
            name, tin, tout = spec.FLOWS[g]
            mis.set_flow_tex(m, g, name, tx[tin], tx[tout])
        mis.write(m, os.path.join(out, f'tm{n}_br.mis'))
        write(os.path.join(out, f'tm{n}_obj.dml'), dml_objects(objects))
        write(os.path.join(out, f'tm{n}_link.dml'), dml_links(links, post))
        write(os.path.join(out, f'tm{n}_build.cmd'), build_cmd(n, brushes))
        write(os.path.join(out, 'fm', 'intrface', f'miss{n}', 'english', 'goals.str'), goals(spec.MISSIONS[n]['goal']))
    write(os.path.join(out, 'fm', 'strings', 'missflag.str'), missflag(sel))
    write(os.path.join(out, 'zones.json'), json.dumps(zones_json(sel), indent=1) + '\n')
    if doc:
        write(doc, testmap_md(select(None)))
    return sel


def _str(b):
    return b.split(b'\0')[0].decode('latin1')


# Properties --check compares: (property, field) -> (decoder of the saved record, kind). Field None = a one-value
# property. Layouts read from saved missions (2026-12-09); properties and fields not listed here are not compared.
PROP_FIELDS = {
    ('FlowGroup', None): (lambda b: struct.unpack_from('<i', b)[0], 'int'),
    ('AI_Patrol', None): (lambda b: struct.unpack_from('<i', b)[0] != 0, 'bool'),
    ('TrapQVar', None): (lambda b: _str(b[4:]), 'str'),                     # u32 length, then the text
    ('Light', 'brightness'): (lambda b: struct.unpack_from('<f', b)[0], 'float'),
    ('PhysDims', 'Size'): (lambda b: struct.unpack_from('<3f', b, 32), 'vec'),
    ('PhysRope', 'Length'): (lambda b: struct.unpack_from('<f', b)[0], 'float'),
    ('PhysRope', 'Desired Length'): (lambda b: struct.unpack_from('<f', b, 8)[0], 'float'),
    ('Scripts', 'Script 0'): (lambda b: _str(b[:32]), 'str'),               # 4 x 32-byte names, u32 don't inherit
    ("Scripts", "Don't Inherit"): (lambda b: struct.unpack_from('<I', b, 128)[0] != 0, 'bool'),
}
POS_EPS = 0.01        # position tolerance (the saved floats are the DML's)
HEADING_EPS = 2       # heading tolerance in 1/65536 turns


def same(kind, want, got):
    if kind == 'vec':
        return all(abs(float(a) - b) <= 1e-3 for a, b in zip(want, got))
    if kind == 'float':
        return abs(float(want) - got) <= 1e-3
    if kind == 'str':
        return str(want).strip('"') == got
    return want == got


def check_brushes(m, brushes):
    """Problems of the saved BRLIST against the spec brushes (ids 1..n in order, as brush_records writes them)."""
    have, out = mis.brush_list(m), []
    for i, b in enumerate(brushes, 1):
        x0, x1, y0, y1, z0, z1 = b.box
        pos, half = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), ((x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2)
        media = -4 if b.kind == 'flow' else MEDIA[b.kind]
        what = f'brush {i} ({b.kind}{", " + b.note if b.note else ""})'
        if i not in have:
            out.append(f'{what} is missing')
            continue
        gm, gbase, gpos, ghalf = have[i]
        if gm != media or (b.kind == 'flow' and gbase != b.group):
            out.append(f'{what}: medium {gm} (group {gbase}) in the mission, spec {media}')
        elif any(abs(a - c) > 1e-3 for a, c in zip(pos + half, gpos + ghalf)):
            box = tuple(round(v, 3) for k in range(3) for v in (gpos[k] - ghalf[k], gpos[k] + ghalf[k]))
            out.append(f'{what}: box {box} in the mission, spec {b.box}')
    # beyond the spec's brushes DromEd adds only room brushes (media -5, brush_to_room; Observed: one per mission)
    out += [f'brush {i} (medium {have[i][0]}) is in the mission but not in the spec'
            for i in sorted(have) if i > len(brushes) and have[i][0] != -5]
    return out


def check_objects(m, objects, ids):
    """Problems of positions, headings and PROP_FIELDS properties of the spec objects found in the mission."""
    pos = mis.prop_records(m, 'Position')
    recs = {}
    out = []
    for o in objects:
        oid = ids.get(o.name.lower())
        if oid is None:
            continue                                   # reported as missing
        if o.pos is not None:
            b = pos.get(oid)
            if b is None or len(b) < 22:
                out.append(f'object {o.name} has no position')
            else:
                loc, head = struct.unpack_from('<3f', b), struct.unpack_from('<H', b, 20)[0]
                if any(abs(float(a) - c) > POS_EPS for a, c in zip(o.pos, loc)):
                    out.append(f'object {o.name} at {tuple(round(v, 3) for v in loc)} in the mission, spec {o.pos}')
                if o.heading is not None:
                    want = int(heading_hex(o.heading), 16)
                    if min((head - want) % 65536, (want - head) % 65536) > HEADING_EPS:
                        out.append(f'object {o.name}: heading {head:#06x} in the mission, spec {want:#06x}')
        for name, val in o.props:
            fields = val.items() if isinstance(val, dict) else [(None, val)]
            for field, want in fields:
                if (name, field) not in PROP_FIELDS:
                    continue
                dec, kind = PROP_FIELDS[(name, field)]
                if name not in recs:
                    recs[name] = mis.prop_records(m, name)
                b = recs[name].get(oid)
                label = f'{name}{"." + field if field else ""}'
                if b is None:
                    out.append(f'object {o.name}: property {label} is not set')
                    continue
                got = dec(b)
                if not same(kind, want, got):
                    out.append(f'object {o.name}: {label} = {got!r} in the mission, spec {want!r}')
    return out


def check(path, n, zone_keys=None):
    """Problems (strings) of the saved mission `path` against mission n of the spec: missing objects, links and
    script modules; brushes, object positions/headings and PROP_FIELDS properties that differ.
    A link to an archetype (spec.ARCHETYPE_TARGETS) only needs its source and relation, with a negative target."""
    m = mis.read(path)
    ids = {name.lower(): oid for oid, name in mis.symnames(m).items() if oid > 0}
    have = set(mis.links(m))
    _, brushes, objects, links, _ = layout(select(zone_keys)[n])
    out = [f'object {o.name} ({o.arch}) is missing' for o in objects if o.name.lower() not in ids]
    out += check_brushes(m, brushes)
    out += check_objects(m, objects, ids)
    mods = [s.lower().removesuffix('.osm') for s in mis.script_modules(m)]   # DromEd saves 'convict.osm'
    out += [f'script module {s} is not loaded (ScrModules: {mods})' for s in spec.SCRIPT_MODULES if s not in mods]
    for l in links:
        src, dst = ids.get(l.src.lower()), ids.get(l.dst.lower()) if isinstance(l.dst, str) else l.dst
        if l.dst in spec.ARCHETYPE_TARGETS:
            ok = any(r == l.rel and s == src and d < 0 for r, s, d in have)
        else:
            ok = (l.rel, src, dst) in have
        if not ok:
            out.append(f'link {l.src} -> {l.dst} {l.rel} is missing')
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--template')
    ap.add_argument('--out')
    ap.add_argument('--zones', help='comma-separated zone keys for mission 1 (default: all)')
    ap.add_argument('--doc', help='also write the coordinates doc here (docs/TESTMAP.md)')
    ap.add_argument('--check', metavar='MIS', help='check a saved mission against the spec instead of generating')
    ap.add_argument('--mission', type=int, default=1)
    a = ap.parse_args()
    keys = a.zones.split(',') if a.zones else None
    if a.check:
        bad = check(a.check, a.mission, keys)
        for b in bad:
            print(f'mission {a.mission}: {b}')
        ok = ('all spec brushes, objects (positions, checked properties), links and script modules match the saved '
              'mission')
        print(f'mission {a.mission}: ' + (f'FAIL, {len(bad)} problem(s)' if bad else ok))
        sys.exit(1 if bad else 0)
    if not (a.template and a.out):
        ap.error('--template and --out are required (or --check)')
    sel = generate(a.template, a.out, keys, a.doc)
    for n, zones in sel.items():
        print(f'mission {n}: zones {" ".join(z.key for z in zones)}')


if __name__ == '__main__':
    main()
