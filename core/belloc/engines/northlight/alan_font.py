# SPDX-License-Identifier: GPL-3.0-or-later
"""Растравыя шрыфты Alan Wake. Формулы адаптаваныя са зборшчыка Дзеда Агея."""
import struct
import zlib

from .aw2_archive import require

CHANNEL_SHIFT = {0: 8, 1: 4, 2: 0, 3: 12}


class Font:
    def __init__(self, b):
        p = 0
        self.ver, nv = struct.unpack_from('<II', b, p)
        require(self.ver == 3 and 0 < nv <= 65536 and len(b) <= 12 * 1024 * 1024,
                "Невядомы фармат растравага шрыфту Alan Wake")
        p += 8
        self.verts = [list(struct.unpack_from('<4f', b, p + i * 16)) for i in range(nv)]
        p += nv * 16
        ni = struct.unpack_from('<I', b, p)[0]
        require(0 < ni <= 65536, "Пашкоджаны індэкс шрыфту")
        p += 4
        self.idx = list(struct.unpack_from('<%dH' % ni, b, p))
        p += ni * 2
        ng = struct.unpack_from('<I', b, p)[0]
        require(0 < ng <= 65536, "Пашкоджаныя гліфы шрыфту")
        p += 4
        self.glyphs = [bytearray(b[p + i * 44:p + i * 44 + 44]) for i in range(ng)]
        p += ng * 44
        self.cmap = list(struct.unpack_from('<65536H', b, p))
        require(max(self.cmap) < ng, "Табліца сімвалаў спасылаецца на невядомы гліф")
        p += 131072
        tl = struct.unpack_from('<I', b, p)[0]
        p += 4
        self.dds_offset = p
        dds = b[p:p + tl]
        p += tl
        if p != len(b):
            raise ValueError('binfnt: нечаканы памер файла')
        self.dds_header = dds[:128]
        self.h, self.w = struct.unpack_from('<II', dds, 12)
        masks = struct.unpack_from('<5I', dds, 88)
        require(dds[:4] == b'DDS ' and masks == (16, 0xf00, 0xf0, 0xf, 0xf000)
                and 0 < self.h <= 2048 and 0 < self.w <= 2048,
                "binfnt: непадтрыманыя памеры або фармат тэкстуры DDS")
        self.px = list(struct.unpack_from('<%dH' % (self.w * self.h), dds, 128))
        self.dds_tail = dds[128 + self.w * self.h * 2:]
        for glyph in self.glyphs:
            vs, nv, start, ni, channel = struct.unpack_from('<4HI', glyph)
            require(vs + nv <= len(self.verts) and start + ni <= len(self.idx) and channel in CHANNEL_SHIFT,
                    "Гліф па-за межамі шрыфту")

    def build(self):
        o = bytearray(struct.pack('<II', self.ver, len(self.verts)))
        for v in self.verts:
            o += struct.pack('<4f', *v)
        o += struct.pack('<I', len(self.idx)) + struct.pack('<%dH' % len(self.idx), *self.idx)
        o += struct.pack('<I', len(self.glyphs))
        for g in self.glyphs:
            o += bytes(g)
        o += struct.pack('<65536H', *self.cmap)
        tex = self.dds_header + struct.pack('<%dH' % len(self.px), *self.px) + self.dds_tail
        o += struct.pack('<I', len(tex)) + tex
        return bytes(o)

    # --- даведка пра гліф ---
    def glyph_info(self, ch):
        gi = self.cmap[ord(ch)]
        if not gi:
            return None
        g = self.glyphs[gi]
        vs, nv, is_, ni = struct.unpack_from('<4H', g, 0)
        chan = struct.unpack_from('<I', g, 8)[0]
        v = self.verts[vs:vs + nv]
        return dict(index=gi, vstart=vs, istart=is_, chan=chan, verts=v,
                    x0=min(a[0] for a in v), x1=max(a[0] for a in v),
                    y0=min(a[1] for a in v), y1=max(a[1] for a in v),
                    px0=int(round(min(a[2] for a in v) * self.w)), px1=int(round(max(a[2] for a in v) * self.w)),
                    py0=int(round(min(a[3] for a in v) * self.h)), py1=int(round(max(a[3] for a in v) * self.h)))

    def get_bitmap(self, info):
        s = CHANNEL_SHIFT[info['chan']]
        rows = []
        for y in range(info['py0'], info['py1']):
            base = y * self.w
            rows.append([(self.px[base + x] >> s) & 15 for x in range(info['px0'], info['px1'])])
        return rows

    def channel_used(self, chan):
        """Маска занятых пікселяў у канале (з улікам прамавугольнікаў усіх гліфаў)."""
        s = CHANNEL_SHIFT[chan]
        used = bytearray(self.w * self.h)
        for i, p in enumerate(self.px):
            if (p >> s) & 15:
                used[i] = 1
        for g in self.glyphs:
            if struct.unpack_from('<I', g, 8)[0] != chan:
                continue
            vs, nv = struct.unpack_from('<2H', g, 0)
            v = self.verts[vs:vs + nv]
            if not v:
                continue
            x0 = int(min(a[2] for a in v) * self.w)
            x1 = int(max(a[2] for a in v) * self.w + 1)
            y0 = int(min(a[3] for a in v) * self.h)
            y1 = int(max(a[3] for a in v) * self.h + 1)
            for y in range(max(0, y0), min(self.h, y1)):
                for x in range(max(0, x0), min(self.w, x1)):
                    used[y * self.w + x] = 1
        return used

    def find_free(self, bw, bh, pad=2):
        """Шукае вольнае месца bw x bh у любым канале. Вяртае (канал, x, y)."""
        for chan in (0, 3, 1, 2):
            used = self.channel_used(chan)
            W, H = self.w, self.h
            # сумарная табліца для хуткай праверкі прамавугольнікаў
            S = [[0] * (W + 1) for _ in range(H + 1)]
            for y in range(H):
                row = 0
                base = y * W
                Sy, Sy1 = S[y], S[y + 1]
                for x in range(W):
                    row += used[base + x]
                    Sy1[x + 1] = Sy[x + 1] + row
            tw, th = bw + 2 * pad, bh + 2 * pad
            for y in range(H - th, -1, -1):   # ад нізу тэкстуры, дзе звычайна пуста
                for x in range(0, W - tw + 1):
                    if S[y + th][x + tw] - S[y][x + tw] - S[y + th][x] + S[y][x] == 0:
                        return chan, x + pad, y + pad
        return None

    def put_bitmap(self, chan, x, y, bmp):
        s = CHANNEL_SHIFT[chan]
        mask = ~(15 << s) & 0xFFFF
        for j, row in enumerate(bmp):
            base = (y + j) * self.w
            for i, val in enumerate(row):
                k = base + x + i
                self.px[k] = (self.px[k] & mask) | ((val & 15) << s)

    def add_glyph(self, code, template, bmp, chan, x, y, y_bottom, scale, advance=None):
        """Дадае новы гліф (метрыкі бяруцца з гліфа template) з растрам bmp,
        змешчаным у тэкстуру ў (x, y). y_bottom — ніз квадрата ў адзінках шрыфта."""
        src = self.glyph_info(template)
        g = bytearray(self.glyphs[src['index']])
        vstart, istart = len(self.verts), len(self.idx)
        h, w = len(bmp), len(bmp[0])
        X0, X1 = 0.0, w / scale
        Y0, Y1 = y_bottom, y_bottom + h / scale
        u0, u1 = x / float(self.w), (x + w) / float(self.w)
        v0, v1 = y / float(self.h), (y + h) / float(self.h)
        # той жа парадак вяршынь, што ў арыгінале: нізлева, нізправа, верхправа, верхлева
        self.verts += [[X0, Y0, u0, v1], [X1, Y0, u1, v1], [X1, Y1, u1, v0], [X0, Y1, u0, v0]]
        # нумары вяршынь у індэксах — адносна пачатку гліфа (0..3), як у арыгінале
        self.idx += [0, 1, 2, 0, 2, 3]
        struct.pack_into('<4H', g, 0, vstart, 4, istart, 6)
        struct.pack_into('<I', g, 8, chan)
        if advance is not None:
            struct.pack_into('<f', g, 20, advance)
            struct.pack_into('<f', g, 28, advance)
        self.glyphs.append(g)
        self.cmap[ord(code)] = len(self.glyphs) - 1

    def advance(self, ch):
        return struct.unpack_from('<f', self.glyphs[self.glyph_info(ch)['index']], 20)[0]

    def scale(self, info):
        return (info['px1'] - info['px0']) / (info['x1'] - info['x0'])


# ---------------------------------------------------------------------------
#  Складанне новых літар з частак існуючых
# ---------------------------------------------------------------------------

def _rows_with_ink(bmp):
    return [i for i, r in enumerate(bmp) if any(r)]


def _ink_height(bmp):
    rows = _rows_with_ink(bmp)
    return rows[-1] - rows[0] + 1


def _crop_cols(rows):
    cols = [i for i in range(len(rows[0])) if any(r[i] for r in rows)]
    return [r[cols[0]:cols[-1] + 1] for r in rows], cols[0]


def _split_top_mark(bmp, body_h=None):
    """Аддзяляе знак над літарай (дужку, кропкі). Ідзём ад нізу: літара, прамежак, знак.
    body_h — вышыня літары без знака; калі не зададзена — да першага пустога радка.
    (Прамавугольнік гліфа ў атласе можа захопліваць краі суседніх літар зверху,
    таму ад верху не шукаем.) Вяртае (знак, прамежак_у_радках)."""
    ink = [bool(any(r)) for r in bmp]
    j = len(bmp) - 1
    while j >= 0 and not ink[j]:
        j -= 1
    if body_h:
        j = j - body_h
    else:
        while j >= 0 and ink[j]:
            j -= 1
    body_top = j + 1
    while j >= 0 and not ink[j]:
        j -= 1
    mark_end = j + 1
    while j >= 0 and ink[j]:
        j -= 1
    mark_top = j + 1
    cols = [i for i in range(len(bmp[0])) if any(r[i] for r in bmp[body_top:])]
    mark = [r[cols[0]:cols[-1] + 1] for r in bmp[mark_top:mark_end]]
    mark, _ = _crop_cols(mark)
    return mark, body_top - mark_end


def _put_mark_on_top(base, mark, gap):
    """Ставіць знак над літарай па цэнтры. Дадае радкі зверху, калі не хапае месца."""
    gap = max(gap, 1)
    mh, mw = len(mark), len(mark[0])
    w = len(base[0])
    top = _rows_with_ink(base)[0]
    extra = max(0, mh + gap + 1 - top)
    out = [[0] * w for _ in range(extra)] + [list(r) for r in base]
    top += extra
    cols = [i for i in range(w) if any(r[i] for r in base)]
    cx = (cols[0] + cols[-1] + 1) / 2.0
    mx = int(round(cx - mw / 2.0))
    my = top - gap - mh
    for j in range(mh):
        for i in range(mw):
            if 0 <= mx + i < w:
                out[my + j][mx + i] = max(out[my + j][mx + i], mark[j][i])
    return out


def compose_marked(f, base_ch, donor_ch, plain_ch):
    """base_ch + знак з donor_ch (plain_ch — тая ж літара без знака). Вяртае (растр, y_bottom, scale, advance)."""
    bi = f.glyph_info(base_ch)
    base = f.get_bitmap(bi)
    plain = f.get_bitmap(f.glyph_info(plain_ch)) if plain_ch else None
    mark, gap = _split_top_mark(f.get_bitmap(f.glyph_info(donor_ch)), _ink_height(plain) if plain else None)
    return _put_mark_on_top(base, mark, gap), bi['y0'], f.scale(bi), f.advance(base_ch)


def compose_stem(f, src_ch, dot_from=None):
    """Асобная вертыкальная палка (І/і) — правая частка Ы/ы. dot_from — адкуль узяць кропку."""
    si = f.glyph_info(src_ch)
    bmp = f.get_bitmap(si)
    w = len(bmp[0])
    cols = [i for i in range(w) if any(r[i] for r in bmp)]
    # правы кавалак: калонкі пасля апошняга пустога прамежку
    right = cols[-1]
    k = len(cols) - 1
    while k > 0 and cols[k - 1] == cols[k] - 1:
        k -= 1
    c0, c1 = cols[k], right
    left_pad = cols[0]                # палі + левы адступ, як у Ы
    stem = [[0] * left_pad + r[c0:c1 + 1] + [0] * left_pad for r in bmp]
    scale = f.scale(si)
    pad_units = (si['x1'] - si['x0']) - f.advance(src_ch)     # колькі «лішняга» шырыні мае квадрат
    adv = len(stem[0]) / scale - pad_units
    if dot_from:
        # кропка: адна з дзвюх кропак ï (у i кропка часта датыкаецца да палкі)
        mark, gap = _split_top_mark(f.get_bitmap(f.glyph_info(dot_from)))
        cols = [i for i in range(len(mark[0])) if any(r[i] for r in mark)]
        k = 0
        while k + 1 < len(cols) and cols[k + 1] == cols[k] + 1:
            k += 1
        mark = [r[cols[0]:cols[k] + 1] for r in mark]
        stem = _put_mark_on_top(stem, mark, gap)
    return stem, si['y0'], scale, adv


# Літары, якіх няма ў рускім шрыфце гульні, і як іх скласці.
# Лацінскія I/i/Ë/ë у шрыфце для старонак рукапісу — іншай гарнітуры, чым кірыліца,
# таму не бярэм іх цалкам, а складаем з кірылічных частак.
NEW_LETTERS = [
    (u'Ў', 'marked', (u'У', u'Й', u'И')),
    (u'ў', 'marked', (u'у', u'й', u'и')),
    (u'Ё', 'marked', (u'Е', u'Ë', u'E')),
    (u'ё', 'marked', (u'е', u'ë', u'e')),
    (u'І', 'stem', (u'Ы', None)),
    (u'і', 'stem', (u'ы', u'ï')),
]
ALIASES = {u'Ъ': u'ъ', u'ʼ': u'’'}   # Ъ амаль не трэба; ʼ -> ’


# Калі лацініца і кірыліца ў шрыфце аднаго малюнка, І/і/Ё/ё бяром гатовымі
# з лацінскіх I/i/Ë/ë — гэта натуральней за склейку.
LATIN_TWINS = {u'І': u'I', u'і': u'i', u'Ё': u'Ë', u'ё': u'ë'}


def _ink_crop(bmp):
    rows = [r for r in bmp if any(r)]
    return _crop_cols(rows)[0] if rows else []


def same_design(f, pairs=((u'o', u'о'), (u'x', u'х'), (u'e', u'е'), (u'H', u'Н'))):
    """Ці аднолькавыя лацінскія і кірылічныя літары-двайняты (o/о, x/х, e/е, H/Н)."""
    for a, b in pairs:
        ia, ib = f.glyph_info(a), f.glyph_info(b)
        if not ia or not ib:
            return False
        ca, cb = _ink_crop(f.get_bitmap(ia)), _ink_crop(f.get_bitmap(ib))
        if len(ca) != len(cb) or not ca or len(ca[0]) != len(cb[0]):
            return False
        diff = sum(abs(x - y) for ra, rb in zip(ca, cb) for x, y in zip(ra, rb))
        if diff > len(ca) * len(ca[0]) * 0.5:      # у сярэднім менш за паўкроку яркасці на піксель
            return False
    return True


def patch_font(data):
    """Дадае ў шрыфт беларускія літары. Вяртае новыя байты шрыфта."""
    f = Font(data)
    twins = same_design(f)
    for ch, kind, args in NEW_LETTERS:
        if f.cmap[ord(ch)]:
            continue
        if twins and ch in LATIN_TWINS and f.cmap[ord(LATIN_TWINS[ch])]:
            f.cmap[ord(ch)] = f.cmap[ord(LATIN_TWINS[ch])]
            continue
        if kind == 'marked':
            bmp, y_bottom, scale, adv = compose_marked(f, *args)
            template = args[0]
        else:
            bmp, y_bottom, scale, adv = compose_stem(f, *args)
            template = args[0]
        spot = f.find_free(len(bmp[0]), len(bmp))
        if spot is None:
            raise ValueError('у тэкстуры шрыфта няма месца для літары ' + ch)
        chan, x, y = spot
        f.put_bitmap(chan, x, y, bmp)
        f.add_glyph(ch, template, bmp, chan, x, y, y_bottom, scale, adv)
    for ch, src in ALIASES.items():
        if not f.cmap[ord(ch)] and f.cmap[ord(src)]:
            f.cmap[ord(ch)] = f.cmap[ord(src)]
    return f.build()


TYPEWRITER_SIZE = 1024
TYPEWRITER_MAGIC = b"AWT1"
TYPEWRITER_ASSET = "fonts/aw-typewriter.awt"
TYPEWRITER_LICENSE = "fonts/TT2020_LICENSE.txt"


def typewriter(template, asset):
    """Дапаўняе загалоўкі рухавіка метрыкамі і растрамі шрыфту TT2020."""
    donor = Font(template)
    require(asset.startswith(TYPEWRITER_MAGIC), "Непадтрыманы рэсурс шрыфту TT2020")
    stream = zlib.decompressobj()
    source = stream.decompress(asset[len(TYPEWRITER_MAGIC):], 4 * 1024 * 1024 + 1)
    require(len(source) <= 4 * 1024 * 1024 and stream.eof and not stream.unused_data,
            "Пашкоджаны рэсурс шрыфту TT2020")
    pixels = TYPEWRITER_SIZE ** 2 * 2
    require(len(source) > pixels + 131072, "Няпоўны рэсурс шрыфту TT2020")
    geometry, bitmap = source[:-pixels], source[-pixels:]
    dds = bytearray(donor.dds_header)
    struct.pack_into("<II", dds, 12, TYPEWRITER_SIZE, TYPEWRITER_SIZE)
    result = struct.pack("<I", donor.ver) + geometry + struct.pack("<I", 128 + pixels) + bytes(dds) + bitmap
    check_letters(result)
    return result


def check_letters(data):
    font = Font(data)
    require(all(font.cmap[ord(c)] for c in "ІіЎўЁё"), "У шрыфце не хапае беларускіх літар")
