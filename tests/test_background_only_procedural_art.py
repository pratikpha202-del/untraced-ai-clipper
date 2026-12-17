from untraced_2d_engine.procedural_art import build_image_less_project


def test_background_only_mode_discards_character_and_vehicle_sprites(tmp_path):
    project = {
        "title": "Underwater ancient city",
        "aspect_ratio": "16:9",
        "fps": 24,
        "background_only_mode": True,
        "characters": {
            "CHAR_01": {"description": "a diver walking near an underwater ruin"}
        },
        "scenes": [{
            "id": "scene_001",
            "duration": 2,
            "visual_description": "An underwater city with a diver and a ship",
            "action": "A diver walks beside a ship",
            "character_ids": ["CHAR_01"],
            "camera": {"keyframes": [
                {"time": 0, "x": 0, "y": 0, "zoom": 1.0},
                {"time": 2, "x": 12, "y": 0, "zoom": 1.05},
            ]},
        }],
    }

    result = build_image_less_project(project, tmp_path)

    assert result["characters"] == {}
    assert result["scenes"][0]["sprites"] == []
    assert result["image_less_generated"] is True
    assert (tmp_path / result["scenes"][0]["background"]).is_file()
