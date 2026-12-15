# sculta-fonts

3D text in almost any language, and any font, for [Sculta](https://github.com/wrong-nebula/sculta)'s `text3d()`: Chinese, Japanese, Korean, Arabic, Hebrew, Hindi, Thai, Cyrillic, lowercase and more. Works today with the published `sculta-3d` 0.4.7, as a command-line script or an AI agent skill.

[中文说明](#中文说明)

![Sign with greetings in twelve languages, from Chinese and Arabic to Hindi and Tibetan](examples/languages.png)

Sculta's built-in font covers `A-Z 0-9 - . _ :`, which keeps the engine small. Anything else stops with
`text3d: unsupported character(s)`. This script reads the outlines from a font on your computer and hands them to
Sculta as `extrude2d()` shapes, so the result is an ordinary watertight solid you can `add()`, `cut()` and export.

## Quick start

Needs Python 3.8+ and Node.js 18+.

```bash
pip install fonttools
python scripts/sculta_fonts.py examples/keychain.sculta --out keychain.3mf --render keychain.png
```

Write `text3d()` as usual, with an optional `font=`:

```
a = text3d("你好", height=10, depth=2)
b = text3d("Hello\nПривет", height=10, depth=2, font="arialbd.ttf")
c = text3d("مرحبا", height=10, depth=2)
```

Without `font=`, a suitable installed font is chosen for each script, so one text can mix languages.

Scripts whose letters join, combine or run right to left, such as Arabic, Hebrew, Hindi, Thai, Burmese or Tibetan, need
two more packages. They are shaped with HarfBuzz, the engine used by Chrome and Android:

```bash
pip install uharfbuzz python-bidi
```

Everything after the script name is passed to `sculta eval --strict`. To get a plain Sculta script instead, for
example for `sculta-mcp`, use `--expand plain.sculta`.

**As an agent skill:** copy this folder into your agent's skills directory, such as `~/.claude/skills/sculta-fonts`.
[SKILL.md](SKILL.md) lists all arguments and pitfalls.

## Tested

Windows 11, Python 3.12, `sculta-3d` 0.4.7. Each character was built under `--strict`, and its volume was compared with
the glyph's area as rendered separately by FreeType.

| Characters | Fonts | Passed |
|---|---|---|
| All 3,755 GB2312 level-1 characters | Noto Sans SC (Bold), Microsoft YaHei Bold | all |
| 751 of them (every fifth) | 8 other Windows fonts, each | all |

Volumes were within 1.6% of the rendered area, and within 2.9% in the hairline font FangSong.

Text joined to a plate: 40 four-character Chinese texts and 12 English, Russian and Japanese ones, in each of 10 fonts.

| Placement | Built under `--strict` |
|---|---|
| sunk 0.5 mm into the plate with `add()` | 518 / 520 |
| engraved with `cut()` | 518 / 520 |
| resting exactly on the surface with `add()` | 395 / 520 |

So sink raised text slightly: `on(plate, gap=-0.5)`. The failures on the surface are mostly brush fonts.

Joining and right-to-left scripts: 2,719 real words and names (months, countries, languages) in 27 languages: Arabic,
Persian, Urdu, Pashto, Sorani Kurdish, Uyghur, Hebrew, Yiddish, Hindi, Marathi, Nepali, Bengali, Assamese, Punjabi,
Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam, Sinhala, Thai, Lao, Khmer, Burmese, Tibetan and Dzongkha.

| Check | Result |
|---|---|
| Same shapes as Windows' own text layout (DirectWrite) | 2,713 / 2,719 |
| sunk 0.5 mm into a plate with `add()` | 2,718 / 2,719 |
| engraved with `cut()` (20 per language) | 539 / 540 |

The six differences are the order of two number ranges in Arabic text and slightly wider spacing in four words in
Devanagari. These checks compare shapes; native readers have not reviewed the results yet.

The macOS and Linux font folders are supported in code but have not been tested yet.

## Limits

- You need an installed font that has the characters. Windows comes with fonts for all scripts tested above.
- No vertical text; Mongolian comes out lying on its side. Emoji are single-colour outlines.
- Chinese, Japanese, Korean, Cyrillic, Greek and Latin text is set without kerning, unless the same text also contains a script that needs HarfBuzz.
- In right-to-left text, a number range like `1990-2000` follows the Unicode rules and reads from right to left.
- No fonts are included. Check your font's license before selling prints; Noto Sans SC is open (OFL).

Unofficial, and not affiliated with the Sculta project. If Sculta gains its own `font=`
([#386](https://github.com/wrong-nebula/sculta/issues/386)), use that instead. MIT licensed; contains no Sculta code.

## 中文说明

让 Sculta 的 `text3d()` 支持中文和几乎所有语言（日文、韩文、俄文、阿拉伯文、希伯来文、印地文、泰文、藏文、小写字母等），并且可以换字体。

![中文钥匙扣](examples/keychain.png)

```bash
pip install fonttools
python scripts/sculta_fonts.py examples/keychain.sculta --out keychain.3mf --render keychain.png
```

`.sculta` 文件照常写，`font` 可以不填：

```
a = text3d("平安喜乐", height=14, depth=1.5, font="楷体")
```

- 可用的字体名：思源黑体、微软雅黑、微软雅黑粗体、黑体、楷体、仿宋、等线粗体、隶书、行楷、魏碑；也可以写字体文件名或路径。
- 文字里写 `\n` 换行。
- 不写 `font` 时，会按文字种类自动挑选电脑上已有的字体，一段文字里可以混用多种语言。
- 阿拉伯文、希伯来文、印地文、泰文、缅甸文、藏文等需要连写、组合或从右往左排的文字，要多装两个库：`pip install uharfbuzz python-bidi`。中日韩俄文不用装。
- 文字要往底板里沉一点，例如 `on(tag, gap=-0.5)`；刚好贴着表面时，隶书、行楷、魏碑经常合并失败。
- 汉字笔画是分开的，3D 打印要加在底板上；0.4mm 喷嘴建议字高 15mm 以上。
- 微软雅黑等字体商用需要授权，要卖的东西建议用开源的思源黑体。
- 想当 AI 技能用，把整个文件夹复制到技能目录，例如 `~/.claude/skills/sculta-fonts`。
