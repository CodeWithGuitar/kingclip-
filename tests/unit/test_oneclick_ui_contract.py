"""Static UI contract for the one-click music choices."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_oneclick_music_controls_exist_in_served_html():
    html = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
    for element_id in ("oneclick-music-box", "oneclick-music-pick", "oneclick-music", "oneclick-music-name"):
        assert f'id="{element_id}"' in html
        assert f'$(" {element_id}")' not in app_js
    assert 'name="oneclick-music-mode" value="reference" checked' in html
    assert 'name="oneclick-music-mode" value="none"' in html
    assert 'name="oneclick-music-mode" value="custom"' in html
