"""Static UI contract for the one-click music choices."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_oneclick_music_controls_are_explicit_and_opt_in():
    html = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
    backend = (ROOT / "web" / "app.py").read_text(encoding="utf-8")

    for element_id in (
        "oneclick-use-reference-audio",
        "oneclick-music-box",
        "oneclick-music-pick",
        "oneclick-music",
        "oneclick-music-name",
        "oneclick-music-remove",
    ):
        assert f'id="{element_id}"' in html
        assert '$("' + element_id + '")' in app_js

    assert '<input type="checkbox" id="oneclick-use-reference-audio" />' in html
    assert "默认关闭" in html
    assert 'name="oneclick-music-mode"' not in html
    assert 'music_mode: str = Form("none")' in backend
    assert 'oneClickMusicMode: "none"' in app_js
