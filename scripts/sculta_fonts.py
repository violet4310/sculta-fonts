"""Use any installed font, in any language, with Sculta's text3d().

    python sculta_fonts.py sign.sculta --out sign.3mf --render sign.png
    python sculta_fonts.py sign.sculta --expand plain.sculta

Write text3d() as usual. Calls that contain characters outside Sculta's built-in
font, or that pass font=, are replaced with extrude2d() outlines read from a
TrueType/OpenType font. Everything else in the script is left untouched.

    a = text3d("你好", height=10, depth=2)
    b = text3d("Claude\\n你好", height=10, depth=2, font="simkai.ttf")
    c = text3d("مرحبا", height=10, depth=2)

Scripts whose letters join or combine, or run right to left (Arabic, Hebrew, Hindi,
Thai, ...), also need: pip install uharfbuzz python-bidi

Arguments after the script name go to `sculta eval --strict`. --expand writes the
plain Sculta script instead of running it.
"""
import functools
import logging
import os
import re
import subprocess
import sys
import unicodedata

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from fontTools.unicodedata import script as script_of

SCULTA = "sculta-3d@0.4.7"
REF = 100.0  # outlines are built at this glyph height, then scaled to height=
TOLERANCE = 0.1  # max curve flattening error, in the same units (0.1% of height)
SIMPLIFY = (0.2, 0.1, 0.05)  # then drop points this close to the outline, see simplify_shape()
DIGITS = 5
LINE_PITCH = 1.5 * REF

# Friendly names -> candidate files. "#n" picks a face inside a .ttc collection.
FONTS = {
    "思源黑体": ["NotoSansSC-VF.ttf", "NotoSansSC[wght].ttf", "NotoSansSC-Bold.otf", "NotoSansSC-Bold.ttf",
             "SourceHanSansSC-Bold.otf", "NotoSansCJK-Bold.ttc#2"],
    "微软雅黑": ["msyh.ttc"],
    "微软雅黑粗体": ["msyhbd.ttc"],
    "黑体": ["simhei.ttf"],
    "楷体": ["simkai.ttf"],
    "仿宋": ["simfang.ttf"],
    "等线粗体": ["Dengb.ttf"],
    "隶书": ["STLITI.TTF"],
    "行楷": ["STXINGKA.TTF"],
    "魏碑": ["STXINWEI.TTF"],
}
DEFAULT_FONTS = FONTS["思源黑体"] + FONTS["微软雅黑粗体"] + ["Hiragino Sans GB.ttc"]
# Without font=, text the default font lacks is looked up here, then in every other installed font.
FALLBACK_FONTS = [
    "arialbd.ttf", "Arial Bold.ttf", "segoeuib.ttf",  # Vietnamese, Greek, Arabic, Hebrew, Armenian, Georgian
    "malgunbd.ttf", "Nirmala.ttc#1", "NirmalaB.ttf", "LeelaUIb.ttf", "mmrtextb.ttf",  # Korean, Indic, Thai-Khmer, Burmese
    "ebrimabd.ttf", "gadugib.ttf", "himalaya.ttf", "monbaiti.ttf",  # Ethiopic, Cherokee, Tibetan, Mongolian
    "mvboli.ttf", "seguihis.ttf", "simsunb.ttf", "seguisym.ttf"]  # Thaana, Syriac, rare Chinese, symbols
ALIASES = {"h": "height", "size": "height", "d": "depth", "t": "depth", "center": "at", "rotate": "rot"}


logging.getLogger("fontTools").setLevel(logging.ERROR)  # no warnings about odd metadata in installed fonts


class TextError(Exception):
    pass


def font_dirs():
    home = os.path.expanduser("~")
    if os.name == "nt":
        return [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", home), "Microsoft", "Windows", "Fonts")]
    if sys.platform == "darwin":
        return ["/System/Library/Fonts", "/Library/Fonts", home + "/Library/Fonts"]
    return ["/usr/share/fonts", "/usr/local/share/fonts", home + "/.local/share/fonts", home + "/.fonts"]


@functools.lru_cache(None)
def installed_fonts():
    return {f.lower(): os.path.join(root, f)
            for d in font_dirs() for root, _, files in os.walk(d) for f in files}


class Font:
    def __init__(self, path, face=0):
        font = TTFont(path, fontNumber=face, lazy=True)
        self.path, self.face = path, face
        self.cmap = font.getBestCmap() or {}
        self.upem = font["head"].unitsPerEm
        self.order = font.getGlyphOrder()
        # Variable CJK fonts often default to Thin, which is unprintable: use Bold.
        bold = "fvar" in font and any(a.axisTag == "wght" for a in font["fvar"].axes)
        self.location = {"wght": 700} if bold else {}
        self.glyphs = font.getGlyphSet(location=self.location or None)

    def has(self, chars):
        return all(ord(c) in self.cmap for c in chars)

    @functools.cached_property
    def shaper(self):
        import uharfbuzz
        with open(self.path, "rb") as f:
            font = uharfbuzz.Font(uharfbuzz.Face(f.read(), self.face))
        font.set_variations(self.location)
        return font


@functools.lru_cache(None)
def open_font(spec):
    """Font for "file", "path" or "file#face"; None if there is no such file."""
    file, _, face = spec.partition("#")
    path = file if os.path.isfile(file) else installed_fonts().get(file.lower())
    return Font(path, int(face or 0)) if path else None


def candidates(name):
    """Fonts to look for a character in. name: friendly name, font file name, or path; None for automatic."""
    if name:
        font = next(filter(None, map(open_font, FONTS.get(name, [name]))), None)
        if not font:
            raise TextError(f"font not found: {name}. Use a font file name, a path, or one of: " + ", ".join(FONTS))
        yield font
        return
    yield from filter(None, map(open_font, DEFAULT_FONTS + FALLBACK_FONTS))
    for file in sorted(installed_fonts(), key=lambda f: ("bold" not in f, f)):
        if file.endswith((".ttf", ".otf", ".ttc")) and not re.search("lastresort|notdef|blank", file):
            try:
                yield open_font(file)
            except Exception:  # damaged or unsupported font file
                continue


def invisible(ch):
    """Joiners, direction marks and variation selectors: no glyph needed."""
    return unicodedata.category(ch) == "Cf" or ch == "\u034f" or "\ufe00" <= ch <= "\ufe0f"


def with_scripts(chars):
    """[(char, script)]. Punctuation, digits and marks take the script next to them."""
    scripts = [None if script_of(c) in ("Zyyy", "Zinh", "Zzzz") else script_of(c) for c in chars]
    last = next(filter(None, scripts), "Zyyy")
    out = []
    for ch, script in zip(chars, scripts):
        last = script or last
        out.append((ch, last))
    return out


def choose_fonts(lines, name):
    """{(char, script): Font}. The letters of one script share a font if possible, so that they match and join."""
    groups = {}
    for line in lines:
        for ch, script in with_scripts([c for c in line if not invisible(c)]):
            groups.setdefault(script, {}).setdefault(ch)
    fonts, missing = {}, set()
    for script, chars in groups.items():
        letters = [c for c in chars if script_of(c) == script] or list(chars)
        main = next((f for f in candidates(name) if f.has(letters)), None)
        for ch in chars:
            font = main if main and main.has(ch) else next((f for f in candidates(name) if f.has(ch)), None)
            fonts[ch, script] = font
            if not font:
                missing.add(ch)
    if missing:
        raise TextError((f"font {name} has" if name else "installed fonts have") + " no glyph for: "
                        + " ".join(sorted(missing)))
    return fonts


def needs_shaping(text):
    """Do letters join, combine or run right to left? Otherwise they can simply be put side by side."""
    return any(unicodedata.bidirectional(c) in ("R", "AL", "AN") or unicodedata.category(c) in ("Mn", "Mc")
               or script_of(c) in ("Mong", "Phag") for c in text if not invisible(c))


class FlattenPen(BasePen):
    """Collect glyph contours as polygons, flattening the curves."""

    def __init__(self, glyphs, tolerance):
        super().__init__(glyphs)
        self.tolerance = tolerance
        self.contours = []

    def _moveTo(self, p):
        self.contours.append([p])

    def _lineTo(self, p):
        self.contours[-1].append(p)

    def _qCurveToOne(self, c, p):
        a = self._getCurrentPoint()
        bend = max(abs(a[i] - 2 * c[i] + p[i]) for i in (0, 1)) / 4
        self._sample(bend, lambda t: tuple(
            (1 - t) ** 2 * a[i] + 2 * t * (1 - t) * c[i] + t * t * p[i] for i in (0, 1)))

    def _curveToOne(self, c, d, p):
        a = self._getCurrentPoint()
        bend = max(max(abs(a[i] - 2 * c[i] + d[i]), abs(c[i] - 2 * d[i] + p[i])) for i in (0, 1)) * 0.75
        self._sample(bend, lambda t: tuple(
            (1 - t) ** 3 * a[i] + 3 * t * (1 - t) ** 2 * c[i] + 3 * t * t * (1 - t) * d[i] + t ** 3 * p[i]
            for i in (0, 1)))

    def _sample(self, bend, point):
        n = max(1, int((bend / self.tolerance) ** 0.5 + 0.999))
        self.contours[-1].extend(point(k / n) for k in range(1, n + 1))


def contours(glyphs, name, tolerance):
    pen = FlattenPen(glyphs, tolerance)
    glyphs[name].draw(pen)
    return pen.contours


def signed_area(poly):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2


def contains(poly, p):
    inside = False
    for a, b in zip(poly, poly[1:] + poly[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


def clean(poly):
    """Round, then drop repeated points and zero-width spikes (some fonts contain them)."""
    out = []
    for x, y in poly:
        p = (round(x, DIGITS), round(y, DIGITS))
        if not out or p != out[-1]:
            out.append(p)
    i = 0
    while len(out) > 2 and i < len(out):
        a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        dot, cross = u[0] * v[0] + u[1] * v[1], u[0] * v[1] - u[1] * v[0]
        if b == c or (dot < 0 and abs(cross) < -0.05 * dot):
            del out[i]
            i = max(0, i - 2)  # the neighbours may form a new spike
        else:
            i += 1
    return out


def split_loops(poly):
    """Cut a contour that crosses itself, as in many variable fonts, into simple loops.

    Loops keep their direction, so filled parts and counters still differ in winding.
    """
    side = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    n, crossings = len(poly), [[] for _ in poly]
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        for j in range(i + 2, n - (i == 0)):
            c, d = poly[j], poly[(j + 1) % n]
            if max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]):
                continue
            s, t = side(a, b, c), side(a, b, d)
            if s != t and s * t <= 0 and side(c, d, a) * side(c, d, b) <= 0:
                p = tuple(round(c[k] + s / (s - t) * (d[k] - c[k]), DIGITS) for k in (0, 1))
                crossings[i].append(p)
                crossings[j].append(p)
    if not any(crossings):
        return [poly]
    path = []
    for a, points in zip(poly, crossings):
        path += [a] + sorted(points, key=lambda p: (p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2)
    loops, stack = [], []
    for p in clean(path):
        if p in stack:  # back at a crossing: close a loop
            k = stack.index(p)
            loops.append(stack[k:])
            del stack[k + 1:]
        else:
            stack.append(p)
    return [loop for loop in map(clean, loops + [stack]) if len(loop) >= 3 and abs(signed_area(loop)) > 0.5]


def simplify(points, tolerance):
    """Douglas-Peucker for an open polyline."""
    if len(points) < 3:
        return points
    a, b = points[0], points[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy

    def distance(p):
        t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2)) if length2 else 0
        return ((p[0] - a[0] - t * dx) ** 2 + (p[1] - a[1] - t * dy) ** 2) ** 0.5

    far = max(range(1, len(points) - 1), key=lambda i: distance(points[i]))
    if distance(points[far]) <= tolerance:
        return [a, b]
    return simplify(points[:far + 1], tolerance)[:-1] + simplify(points[far:], tolerance)


def simplify_closed(poly, tolerance):
    if len(poly) < 4:
        return poly
    far = max(range(len(poly)), key=lambda i: (poly[i][0] - poly[0][0]) ** 2 + (poly[i][1] - poly[0][1]) ** 2)
    return clean(simplify(poly[:far + 1], tolerance)[:-1] + simplify(poly[far:] + poly[:1], tolerance)[:-1])


def touches(polys):
    """Does any contour cross or touch itself or another one?"""
    edges = [(k, i, len(p), p[i], p[(i + 1) % len(p)]) for k, p in enumerate(polys) for i in range(len(p))]
    side = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    for n, (k, i, size, a, b) in enumerate(edges):
        for k2, j, _, c, d in edges[n + 1:]:
            if (max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0])
                    or max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1])
                    or (k == k2 and j - i in (1, size - 1))):
                continue
            if side(a, b, c) * side(a, b, d) <= 0 and side(c, d, a) * side(c, d, b) <= 0:
                return True
    return False


def simplify_shape(outer, holes):
    """Drop needless points: Sculta's add()/cut() often fails on the many tiny edges of brush fonts.

    Uses the coarsest tolerance that does not make the outline touch itself.
    """
    for tolerance in SIMPLIFY:
        polys = [simplify_closed(p, tolerance) for p in [outer, *holes]]
        if min(map(len, polys)) >= 3 and not touches(polys):
            return polys[0], polys[1:]
    return outer, holes


def glyph_shapes(polys):
    """Group contours into [outer, holes]. Overlapping outers are fine: they get unioned."""
    polys = [loop for p in polys if len(p) >= 3 and abs(signed_area(p)) > 1e-3 for loop in split_loops(p)]
    if not polys:
        return []
    # The largest contour is always an outer one. Same winding = outer, opposite = hole.
    ccw = signed_area(max(polys, key=lambda p: abs(signed_area(p)))) > 0
    shapes = [[p, []] for p in sorted(polys, key=lambda p: abs(signed_area(p))) if (signed_area(p) > 0) == ccw]
    for hole in (p for p in polys if (signed_area(p) > 0) != ccw):
        owner = next((s for s in shapes if sum(contains(s[0], q) for q in hole) * 2 > len(hole)), None)
        if owner:
            owner[1].append(hole)
    return [simplify_shape(*s) for s in shapes]


def visual_order(line):
    """[(char, right to left?)], from left to right."""
    from bidi import get_display
    # A bracket followed by a mark shows its direction: the mark ends up on its left if it runs right to left.
    mark = "\u034f"
    line = get_display("".join(c + mark if unicodedata.mirrored(c) else c for c in line if c != mark))
    kinds = ["R" if unicodedata.bidirectional(c) in ("R", "AL") else unicodedata.bidirectional(c) for c in line]
    i = 0
    while i < len(line) - 1:
        if line[i] == mark or (line[i + 1] == mark and unicodedata.mirrored(line[i])):
            kinds[i:i + 2] = ["", "R"] if line[i] == mark else ["L", ""]
            i += 1
        i += 1
    for i in reversed(range(len(line) - 1)):
        if kinds[i] in ("NSM", "BN"):  # accents and joiners belong to the letter on their right
            kinds[i] = kinds[i + 1]
    return [(c, kind == "R") for c, kind in zip(line, kinds) if c != mark]


def shape(line, fonts):
    """Yield (font, glyph name, x, y, advance) in font units, using HarfBuzz."""
    import uharfbuzz
    order = visual_order(line)
    runs = []
    for (ch, script), (_, rtl) in zip(with_scripts([c for c, _ in order]), order):
        font = fonts.get((ch, script)) or (runs[-1][0] if runs else None)
        if runs and runs[-1][:3] == [font, script, rtl]:
            runs[-1][3].append(ch)
        else:
            runs.append([font, script, rtl, [ch]])
    for font, script, rtl, chars in runs:
        if not font:
            continue
        buffer = uharfbuzz.Buffer()
        buffer.add_str("".join(reversed(chars) if rtl else chars))
        buffer.direction = "rtl" if rtl else "ltr"
        buffer.script = script
        buffer.guess_segment_properties()
        uharfbuzz.shape(font.shaper, buffer)
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
            yield font, font.order[info.codepoint], pos.x_offset, pos.y_offset, pos.x_advance


def side_by_side(line, fonts):
    for ch, script in with_scripts([c for c in line if not invisible(c)]):
        font = fonts[ch, script]
        name = font.cmap[ord(ch)]
        yield font, name, 0, 0, font.glyphs[name].width


def line_shapes(glyphs, em, base):
    """Outlines of one line, centred in X. em: font size, base: y of the baseline."""
    shapes, pen_x = [], 0
    for font, name, dx, dy, advance in glyphs:
        scale = em / font.upem
        shapes += glyph_shapes([clean([((x + dx) * scale + pen_x, (y + dy) * scale + base) for x, y in c])
                                for c in contours(font.glyphs, name, TOLERANCE / scale)])
        pen_x += advance * scale
    if not shapes:
        return []
    xs = [x for outer, _ in shapes for x, _ in outer]
    return moved(shapes, -(max(xs) + min(xs)) / 2, 0)


def moved(shapes, dx, dy):
    move = lambda poly: [(x + dx, y + dy) for x, y in poly]
    return [(move(outer), [move(h) for h in holes]) for outer, holes in shapes]


def text_shapes(text, font=None):
    """[(outer, [hole, ...]), ...] centred in XY, with 国 (or H, if absent) REF units tall."""
    lines = unicodedata.normalize("NFC", text).split("\\n")
    fonts = choose_fonts(lines, font)
    shaped = needs_shaping("".join(lines))
    if shaped:
        try:
            import bidi, uharfbuzz  # noqa: E401, F401
        except ImportError:
            raise TextError(f'"{text}" needs two more packages: pip install uharfbuzz python-bidi') from None
    # The first visible character's font sets the size and the baseline.
    main = next((f for (ch, _), f in fonts.items() if not ch.isspace()), None)
    ref = main and next((main.cmap[ord(c)] for c in "国H" if main.has(c)), None)
    if main and not ref:
        ref = next(main.cmap[ord(ch)] for (ch, _), f in fonts.items() if f is main and not ch.isspace())
    ys = [y for c in contours(main.glyphs, ref, 1) for _, y in c] if ref else []
    if not ys:
        raise TextError(f'nothing to model in "{text}"')
    em = REF * main.upem / (max(ys) - min(ys))
    mid = (max(ys) + min(ys)) / 2 * em / main.upem
    shapes = []
    for i, line in enumerate(lines):
        shapes += line_shapes((shape if shaped else side_by_side)(line, fonts), em,
                              ((len(lines) - 1) / 2 - i) * LINE_PITCH - mid)
    if not shapes:
        raise TextError(f'nothing to model in "{text}"')
    if shaped:  # these scripts reach far above or below H: centre what is really there
        ys = [y for outer, _ in shapes for _, y in outer]
        shapes = moved(shapes, 0, -(max(ys) + min(ys)) / 2)
    return shapes


def text_expr(text, height="0.5", depth="0.1", font=None, rot=None, at=None, z0=None):
    """Sculta expression for the text, placed the way the built-in text3d() places it."""
    fmt = lambda poly: "[" + ",".join(f"({x:.{DIGITS}f},{y:.{DIGITS}f})" for x, y in poly) + "]"
    parts = []
    for outer, holes in text_shapes(text, font):
        extra = f", holes=[{','.join(map(fmt, holes))}]" if holes else ""
        parts.append(f"extrude2d({fmt(outer)}, 0, 1{extra})")
    expr = f"union([{', '.join(parts)}]) | scale(({height})/{REF:g}, ({height})/{REF:g}, {depth})"
    if rot:
        if not rot.startswith("("):
            raise TextError(f"rot= must be a literal (x, y, z), got {rot}")
        expr += f" | rot{rot}"
    tail = f" | align_z0({z0})" if z0 else ""
    if at and at.startswith("["):
        return f"union([{expr} | move(p_){tail} for p_ in {at}])"
    return expr + (f" | move({at})" if at else "") + tail


def split_args(src, start):
    """Split call arguments at top-level commas. Returns (args, index after the closing paren)."""
    args, depth, begin, i = [], 0, start, start
    while i < len(src):
        ch = src[i]
        if ch == '"':
            i = src.find('"', i + 1)
            if i < 0:
                break
        elif ch in "([":
            depth += 1
        elif ch in ")]" and depth:
            depth -= 1
        elif ch == ")" or (ch == "," and not depth):
            args.append(src[begin:i].strip())
            begin = i + 1
            if ch == ")":
                return [a for a in args if a], i + 1
        i += 1
    raise TextError("unterminated text3d( call")


def expand(src):
    """Replace the text3d() calls Sculta cannot handle. Comments and other strings are left alone."""
    out, pos = [], 0
    for m in re.finditer(r'#[^\n]*|"[^"\n]*"|\btext(?:3d)?\s*\(', src):
        if m.start() < pos or m.group()[0] in '#"':
            continue
        args, end = split_args(src, m.end())
        named, positional = {}, []
        for a in args:
            kv = re.match(r"(\w+)\s*=(?!=)\s*(.*)", a, re.S)
            if kv:
                named[ALIASES.get(kv[1], kv[1])] = kv[2]
            else:
                positional.append(a)
        named.update(zip(("text", "height", "depth"), positional))
        text = named.get("text", "")
        if not re.fullmatch(r'"[^"]*"', text):
            continue
        if "font" not in named and re.fullmatch(r'"[A-Za-z0-9 \-._:]*"', text):
            continue  # Sculta's own font covers this
        unknown = set(named) - {"text", "height", "depth", "font", "rot", "at", "z0"}
        if unknown:
            raise TextError(f"text3d(): unknown argument {', '.join(sorted(unknown))}")
        named["text"] = text[1:-1]
        if "font" in named:
            named["font"] = named["font"].strip('"')
        out += [src[pos:m.start()], text_expr(**named)]
        pos = end
    return "".join(out) + src[pos:]


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        with open(argv[0], encoding="utf-8-sig") as f:
            script = expand(f.read())
    except (TextError, OSError) as e:
        print(f"ERR: {e}", file=sys.stderr)
        return 1
    if argv[1:2] == ["--expand"] and len(argv) == 3:
        with open(argv[2], "w", encoding="utf-8", newline="\n") as f:
            f.write(script)
        return 0
    npx = "npx.cmd" if os.name == "nt" else "npx"
    cmd = [npx, "-y", SCULTA, "eval", "--strict", *argv[1:], "-"]
    return subprocess.run(cmd, input=script.encode("utf-8")).returncode


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
