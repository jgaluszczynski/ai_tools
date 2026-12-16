import importlib.util
import json
import re
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "build_deck.py"
spec = importlib.util.spec_from_file_location("slide_deck_build", SCRIPT)
build_deck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_deck)

SLIDES = """
<section class="slide cover">
  <h1>Hello <span class="hl">world</span> {{SLIDES}}</h1>
  <aside class="notes"><p>Say hi.</p></aside>
</section>
<section class="slide">
  <h2>Second &amp; last</h2>
  <ul class="dots"><li>a</li></ul>
</section>
"""


def run(tmp_path, *extra, slides=SLIDES):
    src = tmp_path / "slides.html"
    src.write_text(slides)
    out = tmp_path / "deck.html"
    code = build_deck.main(
        [str(src), "--out", str(out), "--title", "T <x>", *extra]
    )
    return code, out.read_text() if out.exists() else ""


def test_builds_with_embedded_default_fonts(tmp_path, capsys):
    code, html = run(tmp_path)
    assert code == 0
    assert "{{" not in re.sub(r"<h1>.*?</h1>", "", html, flags=re.S)
    assert html.count("@font-face") == len(
        json.loads((build_deck.DEFAULT_FONTS / "fonts.json").read_text())
    )
    assert "fonts.googleapis" not in html
    assert "<title>T &lt;x&gt;</title>" in html
    assert 'data-theme="light"' in html
    assert "2 slides, 1 with notes" in capsys.readouterr().out


def test_slide_text_is_not_substituted_again(tmp_path):
    _, html = run(tmp_path)
    assert 'Hello <span class="hl">world</span> {{SLIDES}}</h1>' in html


def test_first_slide_made_active(tmp_path):
    _, html = run(tmp_path)
    assert '<section class="slide cover active">' in html
    assert html.count(' active"') == 1


def test_dark_theme_and_system_fonts(tmp_path):
    code, html = run(
        tmp_path,
        "--theme",
        "dark",
        "--no-embed-fonts",
        "--serif",
        "system",
        "--sans",
        "Lora",
    )
    assert code == 0
    assert 'data-theme="dark"' in html
    assert "@font-face" not in html
    assert '--serif:"Iowan Old Style"' in html
    assert '--sans:"Lora",system-ui' in html


@pytest.mark.parametrize("bad", ["--theme=sepia"])
def test_rejects_unknown_theme(tmp_path, bad):
    code, _ = run(tmp_path, bad)
    assert code == 1


def test_rejects_fragment_without_slides(tmp_path):
    code, _ = run(tmp_path, slides="<div>nothing</div>")
    assert code == 1


def test_missing_font_file_is_an_error(tmp_path):
    d = tmp_path / "fonts"
    d.mkdir()
    (d / "fonts.json").write_text(
        json.dumps([{"family": "X", "file": "x.woff2"}])
    )
    code, _ = run(tmp_path, "--fonts", str(d))
    assert code == 1


def test_lint_warnings():
    many = "".join("<li>x</li>" for _ in range(8))
    slides = [
        (
            "slide",
            '<p>no headline</p><span class="hl">a</span>'
            '<span class="hl">b</span>',
        ),
        ("slide cover", f'<h2>t</h2><ul class="dots">{many}</ul>'),
    ]
    w = build_deck.lint(slides)
    assert any("slide 1: no h1/h2" in x for x in w)
    assert any("slide 1: more than one highlighted" in x for x in w)
    assert any("slide 2: 8 bullets" in x for x in w)
    assert any("slide 2: cover class" in x for x in w)
