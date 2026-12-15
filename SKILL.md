---
name: sculta-fonts
description: Make 3D text in almost any language (Chinese, Japanese, Korean, Arabic, Hebrew, Hindi, Thai, Cyrillic, lowercase and more) or any installed font with the Sculta (sculta-3d) modeling engine. Use when a Sculta script needs text3d() with characters outside A-Z 0-9 - . _ :, when Sculta reports "text3d: unsupported character(s)", or when the user wants a specific font on a 3D sign, keychain, nameplate, or label.
---

# Text in any font for Sculta

Sculta's built-in `text3d()` font has only `A-Z 0-9 space - . _ :`, and lowercase comes out as capitals.
`scripts/sculta_fonts.py` runs a `.sculta` script after replacing the `text3d()` calls Sculta cannot handle
with `extrude2d()` outlines read from an installed font.

Requires Python 3.8+ with `fonttools` (`pip install fonttools`) and Node.js 18+ (it runs `npx sculta-3d`).
Scripts that join, combine or run right to left (Arabic, Hebrew, Hindi, Thai, Burmese, Tibetan, ...) also need
`pip install uharfbuzz python-bidi`; the script says so when they are missing.

## Use

1. Write the script normally. `text3d()` accepts any characters, plus `font=`:

   ```
   units("mm")
   tag = box(84, 26, 3) | bevel(vertical, 4) | cut(cyl(3, 10), at=(-34, 0, 0))
   _label = text3d("平安喜乐", height=14, depth=2, font="simkai.ttf") | align(x, center, 5) | on(tag, gap=-0.5)
   keychain = tag | add(_label)
   ```

2. Run it in place of `sculta eval`. Further arguments are passed to `sculta eval --strict`:

   ```bash
   python scripts/sculta_fonts.py tag.sculta --critique --out tag.3mf --render tag.png
   ```

   To feed `sculta-mcp` or another Sculta command, write a plain script with `--expand plain.sculta`.

3. Look at the rendered PNG before reporting success.

## Arguments

- `text`, `height`/`h`/`size`, `depth`/`d`/`t`, `at`/`center`, `rot`/`rotate`, `z0` behave as in the built-in `text3d()`.
  `height` is the height of 国 (or of H, in fonts without Chinese). `rot` must be a literal `(x, y, z)`.
- `\n` in the text starts a new line; lines are centred.
- Type right-to-left and combining text in normal reading order. Do not reverse it or use presentation forms.
  Texts with such scripts are centred on what is visible, because they reach far above or below the height of H.
- `font` is a font file name (`"simkai.ttf"`), a path, a face in a collection (`"NotoSansCJK-Bold.ttc#2"`),
  or one of 思源黑体 微软雅黑 微软雅黑粗体 黑体 楷体 仿宋 等线粗体 隶书 行楷 魏碑.
  Without it, Noto Sans SC is used if installed, then Microsoft YaHei Bold, then Hiragino Sans GB. Text these lack gets
  another installed font, chosen per script, so one text can mix languages. A named font is used for the whole text.
  Pass `font=` when the result must be the same on every machine.
- Plain `A-Z 0-9` text without `font=` still uses Sculta's built-in font.

## Pitfalls

- Chinese characters are made of separate strokes. For printing, `add()` the text to a plate or `cut()` it into one;
  text alone falls apart, and lint reports `FLOATING_SHELL`.
- Sink text into the plate, by about 0.5 mm: `on(plate, gap=-0.5)`, or `z0=` below the plate's top face. Text that only
  rests on the surface often fails with `SCULTA_BOOLEAN_APPROXIMATE`, above all in brush fonts (隶书 行楷 魏碑).
  Engraving with `cut()` has no such problem. If a sunk text still fails, change the depth it is sunk or the `height` slightly.
- Dense characters have narrow gaps: about 0.2-0.3 mm at `height=8.5` in a bold font. Use `height` 15 or more for a 0.4 mm nozzle.
- `ERR: ... has no glyph for` means the font lacks that character. Choose another font.
- Check the font's license before selling the result. Noto Sans SC is open (OFL); Microsoft YaHei is not.
