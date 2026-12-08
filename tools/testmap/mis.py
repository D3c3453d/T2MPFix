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
