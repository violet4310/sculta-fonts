"""Use any installed font, in any language, with Sculta's text3d().

    python sculta_fonts.py sign.sculta --out sign.3mf --render sign.png
    python sculta_fonts.py sign.sculta --expand plain.sculta

Write text3d() as usual. Calls that contain characters outside Sculta's built-in
font, or that pass font=, are replaced with extrude2d() outlines read from a
TrueType/OpenType font. Everything else in the script is left untouched.

    a = text3d("你好", height=10, depth=2)
    b = text3d("Claude\\n你好", height=10, depth=2, font="simkai.ttf")

Arguments after the script name go to `sculta eval --strict`. --expand writes the
plain Sculta script instead of running it.
"""
import functools
import os
import re
import subprocess
import sys

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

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
ALIASES = {"h": "height", "size": "height", "d": "depth", "t": "depth", "center": "at", "rotate": "rot"}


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


@functools.lru_cache(None)
def load_font(name):
    """Return (cmap, glyph set). name: friendly name, font file name, or path; None for the default."""
    for candidate in FONTS.get(name, [name]) if name else DEFAULT_FONTS:
        file, _, face = candidate.partition("#")
        path = file if os.path.isfile(file) else installed_fonts().get(file.lower())
        if path:
            break
    else:
        raise TextError(f"font not found: {name or 'default'}. Use a font file name, a path, or one of: "
                        + ", ".join(FONTS))
    font = TTFont(path, fontNumber=int(face or 0), lazy=True)
    # Variable CJK fonts often default to Thin, which is unprintable: use Bold.
    bold = "fvar" in font and any(a.axisTag == "wght" for a in font["fvar"].axes)
    return font.getBestCmap(), font.getGlyphSet(location={"wght": 700} if bold else None)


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


def line_shapes(text, cmap, glyphs, scale, mid, dy):
    shapes, pen_x = [], 0
    for ch in text:
        name = cmap[ord(ch)]
        shapes += glyph_shapes([clean([((x + pen_x) * scale, (y - mid) * scale + dy) for x, y in c])
                                for c in contours(glyphs, name, TOLERANCE / scale)])
        pen_x += glyphs[name].width
    if not shapes:
        return []
    xs = [x for outer, _ in shapes for x, _ in outer]
    shift = (max(xs) + min(xs)) / 2
    move = lambda poly: [(x - shift, y) for x, y in poly]
    return [(move(outer), [move(h) for h in holes]) for outer, holes in shapes]


def text_shapes(text, font=None):
    """[(outer, [hole, ...]), ...] centred in XY, with 国 (or H, if absent) REF units tall."""
    cmap, glyphs = load_font(font)
    lines = text.split("\\n")
    missing = sorted({ch for ch in "".join(lines) if ord(ch) not in cmap})
    if missing:
        raise TextError(f"font {font or 'default'} has no glyph for: {' '.join(missing)}")
    ref = next((cmap[ord(c)] for c in "国H" + "".join(lines).strip() if ord(c) in cmap), None)
    ys = [y for c in contours(glyphs, ref, 1) for _, y in c] if ref else []
    if not ys:
        raise TextError(f'nothing to model in "{text}"')
    scale, mid = REF / (max(ys) - min(ys)), (max(ys) + min(ys)) / 2
    shapes = []
    for i, line in enumerate(lines):
        shapes += line_shapes(line, cmap, glyphs, scale, mid, ((len(lines) - 1) / 2 - i) * LINE_PITCH)
    if not shapes:
        raise TextError(f'nothing to model in "{text}"')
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
