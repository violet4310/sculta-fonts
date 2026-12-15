"""python -m unittest discover tests   (needs Node.js, a CJK font, uharfbuzz and python-bidi)"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import sculta_fonts as sf


def build(expr):
    """Run a one-part script; return (volume, bbox min, bbox max)."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.sculta")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'units("mm")\npts = [(0, 0, 0), (40, 0, 0)]\na = {expr}\n')
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "sculta_fonts.py"), path],
                           capture_output=True, encoding="utf-8")
    m = re.search(r"- a: .*WT=ok NM=0.* vol=(\S+) bbox=\[(.*?)\]\.\.\[(.*?)\]", r.stdout)
    if r.returncode or not m:
        raise AssertionError(r.stdout + r.stderr)
    return float(m[1]), [float(v) for v in m[2].split(",")], [float(v) for v in m[3].split(",")]


class Expand(unittest.TestCase):
    def test_untouched(self):
        src = ('# text3d("中文")\na = text3d("AB-1", height=10, depth=2)  # text3d("测试")\n'
               'b = box(1, 1, 1) | mat("text3d(")\n')
        self.assertEqual(sf.expand(src), src)

    def test_line_numbers_kept(self):
        src = 'a = box(1,1,1)\nb = text3d("你好",\n height=10)\nc = text3d("好")\n'
        self.assertEqual(sf.expand(src).count("\n"), src.count("\n") - 1)  # only the call itself is joined

    def test_errors(self):
        for src in ('a = text3d("\u0378")', 'a = text3d("你好", font="arialbd.ttf")', 'a = text3d("你", font="no-such-font")', 'a = text3d("你", bold=1)',
                    'a = text3d("　")'):
            with self.assertRaises(sf.TextError, msg=src):
                sf.expand(src)


class Shaping(unittest.TestCase):
    """Windows only where a font is named: the expected glyphs depend on it."""

    def order(self, text):
        return "".join(c for c, _ in sf.visual_order(text))

    def test_right_to_left_order(self):
        self.assertEqual(self.order("אבג abc 12"), "abc 12 גבא")
        self.assertEqual(self.order("abc (אב) d"), "abc (בא) d")
        self.assertEqual([r for c, r in sf.visual_order("(אב)")], [True] * 4)  # mirrored brackets
        self.assertEqual([r for c, r in sf.visual_order("אב (cd)") if c in "()"], [True, True])
        self.assertEqual([r for c, r in sf.visual_order("אב ab (cd)") if c in "()"], [False, False])

    def glyphs(self, text):
        return [(name, round(adv)) for _, name, _, _, adv in sf.shape(text, sf.choose_fonts([text], None))]

    def test_letters_join_and_combine(self):
        alone = [self.glyphs(c)[0][0] for c in "بيت"]
        joined = [name for name, _ in self.glyphs("بيت")][::-1]
        self.assertTrue(all(a != b for a, b in zip(alone[:2], joined[:2])), (alone, joined))
        self.assertLess(len(self.glyphs("क्ष")), 3)  # three characters, one conjunct

    def test_plain_text_needs_no_shaping(self):
        for text in ("你好，世界", "こんにちは", "Привет & Hello!", "안녕", "Café"):
            self.assertFalse(sf.needs_shaping(text), text)
        for text in ("مرحبا", "שלום", "नमस्ते", "สวัสดี", "မင်္ဂလာပါ"):
            self.assertTrue(sf.needs_shaping(text), text)

    def test_one_font_per_script(self):
        fonts = sf.choose_fonts(["你好 مرحبا ปู่"], None)
        for script in ("Hani", "Arab", "Thai"):
            self.assertEqual(len({f for (_, s), f in fonts.items() if s == script}), 1, script)


class Build(unittest.TestCase):
    def test_height_depth_centre(self):
        _, lo, hi = build('text3d("国", height=10, depth=2)')
        for got, want in ((hi[1] - lo[1], 10), (lo[1] + hi[1], 0), (lo[0] + hi[0], 0), (lo[2], 0), (hi[2], 2)):
            self.assertAlmostEqual(got, want, delta=0.02)

    def test_placement_matches_builtin(self):
        """rot/at/center/z0 must move the text the way the built-in font is moved."""
        base = build('text3d("国", height=10, depth=2)')
        size = [h - l for l, h in zip(*base[1:])]
        for args in ("at=(1,2,3)", "center=(5,0,0)", "z0=3", "z0=3, at=(1,2,9)", "rot=(90,0,0)",
                     "rot=(90,0,0), at=(1,2,3)", "rot=(90,0,0), z0=3"):
            _, lo, hi = build(f'text3d("国", height=10, depth=2, {args})')
            _, rlo, rhi = build(f'box({size[0]}, {size[1]}, 2, z0=0) | move(0,0,0)'
                                + "".join(f" | {op}" for op in self.ops(args)))
            for got, want in zip(lo + hi, rlo + rhi):
                self.assertAlmostEqual(got, want, delta=0.03, msg=args)

    @staticmethod
    def ops(args):
        kv = dict(re.findall(r"(\w+)=(\([^)]*\)|\d+)", args))
        if "rot" in kv:
            yield "rot" + kv["rot"]
        if "at" in kv or "center" in kv:
            yield "move" + kv.get("at", kv.get("center"))
        if "z0" in kv:
            yield f"align_z0({kv['z0']})"

    def test_other_scripts_on_a_plate(self):
        for text in ("مرحبا بالعالم", "שלום (עולם)", "नमस्ते दुनिया", "สวัสดี", "မင်္ဂလာပါ", "안녕하세요"):
            _, lo, hi = build(f'box(140, 40, 3, z0=0) | add(text3d("{text}", height=10, depth=2, z0=2.5))')
            self.assertAlmostEqual(hi[2], 4.5, delta=0.01, msg=text)

    def test_lists_lines_and_engraving(self):
        one = build('text3d("福", height=10, depth=2)')[0]
        self.assertAlmostEqual(build('text3d("福", height=10, depth=2, at=[(0,0,0),(40,0,0)])')[0], 2 * one, delta=0.1)
        self.assertAlmostEqual(build('text3d("福\\n福", height=10, depth=2)')[0], 2 * one, delta=0.1)
        self.assertAlmostEqual(build('box(20,20,4,z0=0) | cut(text3d("福", height=10, depth=2, z0=3))')[0],
                               1600 - one / 2, delta=0.1)


if __name__ == "__main__":
    unittest.main()
