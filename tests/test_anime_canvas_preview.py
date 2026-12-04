from services.anime_canvas_preview import anime_canvas_preview_html


def test_canvas_preview_contains_animation_controls_and_scene():
    html = anime_canvas_preview_html()
    assert "<canvas" in html
    assert "requestAnimationFrame" in html
    assert 'id="toggle"' in html
    assert 'id="speed"' in html
    assert "Ayan" in html and "Naziya" in html
    assert "final MP4 is rendered" in html
