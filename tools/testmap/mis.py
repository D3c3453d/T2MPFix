"""Dark tagfile (.mis) read/write: replace the brush chunks of a DromEd-made template (layout: docs/NOTES.md,
"Test missions from text sources")."""
import struct

def read(path):
    with open(path, 'rb') as f:
        b = f.read()
    toc_off = struct.unpack_from('<I', b, 0)[0]
    n = struct.unpack_from('<I', b, toc_off)[0]
    toc = [struct.unpack_from('<12sII', b, toc_off + 4 + i * 20) for i in range(n)]
    data = {name: (b[off:off + 24], b[off + 24:off + 24 + size]) for name, off, size in toc}
    order = [name for name, off, size in sorted(toc, key=lambda e: e[1])]
    return {'head': b[:272], 'toc': [e[0] for e in toc], 'order': order, 'data': data}

def write(m, path):
    out = bytearray(m['head'])
    where = {}
    for name in m['order']:
        hdr, d = m['data'][name]
        where[name] = (len(out), len(d))
        out += hdr + d
    toc_off = len(out)
    out += struct.pack('<I', len(m['toc']))
    for name in m['toc']:
        out += struct.pack('<12sII', name, *where[name])
    struct.pack_into('<I', out, 0, toc_off)
    with open(path, 'wb') as f:
        f.write(out)

def key(m, short):
    return next(k for k in m['data'] if k.split(b'\0')[0] == short.encode())

FACE = struct.pack('<hhhhh', -1, 0, 16, 0, 0)          # tex -1 (brush default), rot 0, scale 16, x/y align 0
TIL = bytes.fromhex('000000000000100000001000')       # per face, as DromEd writes it for a new brush

def brush(bid, media, pos, half, ang=(0, 0, 0), time=0, primal=1, base=0, nfaces=6):
    hdr = struct.pack('<hhihbb3f3f3hhf3f3hbB4b4x', bid, time, primal, base, media, 0, *pos, *half, *ang, -1, 4.0,
                      0, 0, 0, 0, 0, 0, 0, nfaces, 0, 0, 0, 0)
    assert len(hdr) == 76, len(hdr)
    return hdr + FACE * nfaces

def set_brushes(m, brushes):
    """brushes: list of brush() records, ids 1..n in order."""
    bl = key(m, 'BRLIST'); h, _ = m['data'][bl]; m['data'][bl] = (h, b''.join(brushes))
    tl = key(m, 'TILIST'); h, _ = m['data'][tl]
    nf = sum(r[0x43] for r in brushes if struct.unpack_from('<b', r, 10)[0] >= 0)   # terrain faces only
    m['data'][tl] = (h, struct.pack('<I', nf) + TIL * nf)
    bh = key(m, 'BRHEAD'); h, d = m['data'][bh]
    d = bytearray(d); struct.pack_into('<ii', d, 0x68, 1, len(brushes) + 1); m['data'][bh] = (h, bytes(d))

def txlist(m):
    """{'family/name' (lower case): texture id} from a template's TXLIST."""
    d = m['data'][key(m, 'TXLIST')][1]
    _, count, nfam = struct.unpack_from('<III', d, 0)
    fams = [d[12 + 16 * i:28 + 16 * i].split(b'\0')[0].decode().lower() for i in range(nfam)]
    out, o = {}, 12 + 16 * nfam
    for i in range(count):
        fam = d[o + 1] - 1; name = d[o + 4:o + 20].split(b'\0')[0].decode().lower()
        out[f'{fams[fam]}/{name}' if fam < len(fams) else name] = i; o += 20
    return out

def tbrush(bid, media, pos, half, tex):
    """Terrain brush with all six faces using texture id tex."""
    r = bytearray(brush(bid, media, pos, half))
    for f in range(6):
        struct.pack_into('<h', r, 76 + 10 * f, tex)
    return bytes(r)


def fbrush(bid, pos, half, group):
    """Flow brush (media -4): marks the water cells inside it as flow group `group`; no face data."""
    return brush(bid, -4, pos, half, primal=0, base=group)[:76]


def set_flow_tex(m, group, name, tex_in, tex_out):
    """FLOW_TEX entry `group` (32 bytes: in texture id, out texture id, name[28]); unused entries hold 247/248."""
    k = key(m, 'FLOW_TEX'); h, d = m['data'][k]; d = bytearray(d)
    struct.pack_into('<hh28s', d, 32 * group, tex_in, tex_out, name.encode())
    m['data'][k] = (h, bytes(d))


def _chunk(m, short):
    k = next((k for k in m['data'] if k.split(b'\0')[0] == short.encode()), None)
    return m['data'][k][1] if k else b''


def symnames(m):
    """{object id: name} from P$SymName (records: i32 obj, u32 size, then u32 length and the name)."""
    d, o, out = _chunk(m, 'P$SymName'), 0, {}
    while o + 8 <= len(d):
        oid, sz = struct.unpack_from('<iI', d, o)
        out[oid] = d[o + 12:o + 8 + sz].split(b'\0')[0].decode('latin1')
        o += 8 + sz
    return out


def script_modules(m):
    """Script module names from ScrModules (128-byte names)."""
    d = _chunk(m, 'ScrModules')
    return [n for n in (d[i:i + 128].split(b'\0')[0].decode('latin1') for i in range(0, len(d), 128)) if n]


def links(m):
    """[(relation, src, dst)] from the L$ chunks. A link record is i32 id, i32 src, i32 dst, i16 flavor; the flavor
    indexes this file's Relations chunk (32-byte names, numbered from 1)."""
    rel = _chunk(m, 'Relations')
    rels = [rel[i:i + 32].split(b'\0')[0].decode() for i in range(0, len(rel), 32)]
    out = []
    for k, (_, d) in m['data'].items():
        if not k.startswith(b'L$'):
            continue
        for o in range(0, len(d) - 13, 14):
            _, src, dst, fl = struct.unpack_from('<iiih', d, o)
            out.append((rels[fl - 1] if 0 < fl <= len(rels) else f'?{fl}', src, dst))
    return out


def prop_records(m, name):
    """{object id: raw bytes} of the property chunk P$<name> (records: i32 obj, u32 size, data)."""
    d, o, out = _chunk(m, 'P$' + name), 0, {}
    while o + 8 <= len(d):
        oid, sz = struct.unpack_from('<iI', d, o)
        out[oid] = d[o + 8:o + 8 + sz]
        o += 8 + sz
    return out


def brush_list(m):
    """{brush id: (media, base, pos, half)} from BRLIST (76-byte headers, then 10 bytes per face; flow brushes
    (media -4) have no faces). DromEd pads the chunk with zeros after the last record: a record with id 0 ends it."""
    d, o, out = m['data'][key(m, 'BRLIST')][1], 0, {}
    while o + 76 <= len(d):
        bid, _, _, base, media = struct.unpack_from('<hhihb', d, o)
        if bid <= 0:
            break
        pos, half = struct.unpack_from('<3f', d, o + 12), struct.unpack_from('<3f', d, o + 24)
        nf = d[o + 0x43]
        out[bid] = (media, base, pos, half)
        o += 76 + (10 * nf if media != -4 else 0)
    return out
