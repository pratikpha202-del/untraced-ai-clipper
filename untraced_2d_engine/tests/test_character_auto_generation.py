import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from untraced_2d_engine.character_asset_pipeline import REQUIRED_CHARACTER_ASSET_PARTS, CharacterAssetPipelineError
from untraced_2d_engine.character_rig_qc import CharacterRigQCError
from untraced_2d_engine.character_auto_generation import (
    build_reference_sheet_prompt, generate_character_asset_pack, generate_story_character_asset_packs,
    generate_character_asset_packs_from_bible, _write_png,
)
from untraced_2d_engine.script_to_pipeline import parse_script
from services.local_vlm_character_rig_qc import _normalize_check_value
from untraced_2d_engine.procedural_character_pack import build_cpu_procedural_character_pack


class AutomaticCharacterGenerationTests(unittest.TestCase):
    def test_qwen_boolean_qc_checks_normalize_without_weakening_unknowns(self):
        self.assertEqual(_normalize_check_value(True), "pass")
        self.assertEqual(_normalize_check_value(False), "fail")
        self.assertEqual(_normalize_check_value("pass"), "pass")
        self.assertEqual(_normalize_check_value("fail"), "fail")
        self.assertEqual(_normalize_check_value(None), "fail")
        self.assertEqual(_normalize_check_value("unknown"), "fail")

    @staticmethod
    def qc_pass(**kwargs):
        return {
            "status": "pass",
            "confidence": 0.99,
            "supervisor": "independent_character_visual_qc",
            "model": "@cf/moondream/moondream3.1-9B-A2B",
            "checks": {
                "identity_match": "pass",
                "face_hair_consistency": "pass",
                "outfit_palette_consistency": "pass",
                "anatomy_and_proportions": "pass",
                "joint_alignment": "pass",
                "all_parts_present": "pass",
            },
            "defects": [],
            "correction_instructions": [],
        }
    def profile(self):
        return {
            "character_id": "hero", "identity_lock": True,
            "description": "young adult anime hero",
            "face": "soft angular face, dark eyes",
            "hair": "messy black hair",
            "skin_description": "warm medium-brown skin",
            "outfit": {"top": "forest-green overshirt"},
            "palette": {"hair": "black", "outfit": "forest green"},
            "identity_anchors": {"eyes": "dark brown"},
            "negative_constraints": ["no costume changes"],
        }

    @staticmethod
    def png(transparent):
        image = Image.new("RGBA", (24, 24), (0, 0, 0, 0) if transparent else (245, 245, 245, 255))
        image.paste((30, 90, 50, 255), (5, 5, 19, 19))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def test_reference_prompt_is_derived_from_bible_without_user_reference(self):
        prompt = build_reference_sheet_prompt(self.profile())
        self.assertIn("front view", prompt)
        self.assertIn("forest-green", prompt)
        self.assertIn("hero", prompt)

    def test_rig_part_prompt_requires_uniform_neutral_background(self):
        prompts = []
        def generator(*, prompt, reference_image):
            prompts.append(prompt)
            return self.png(transparent=reference_image is not None)
        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(
                self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass
            )
            self.assertTrue(result["qc"]["complete"])
        rig_prompt = prompts[1]
        self.assertIn("RGB (245,245,245)", rig_prompt)
        self.assertIn("#F5F5F5", rig_prompt)
        self.assertIn("every border pixel", rig_prompt)
        self.assertIn("gradients", rig_prompt.lower())

    def test_reference_prompt_stays_within_provider_limit_for_long_character_bible(self):
        profile = self.profile()
        profile["description"] = " ".join(["distinctive character description"] * 120)
        profile["face"] = " ".join(["consistent face and eye details"] * 80)
        profile["hair"] = " ".join(["recognizable hair silhouette"] * 80)
        profile["outfit"] = {"costume": " ".join(["fixed costume construction"] * 80)}
        profile["palette"] = {"colors": " ".join(["stable color palette"] * 60)}
        profile["identity_anchors"] = {"anchors": " ".join(["visual identity anchor"] * 60)}
        profile["negative_constraints"] = [" ".join(["never alter identity or costume"] * 100)]
        prompt = build_reference_sheet_prompt(profile)
        self.assertLessEqual(len(prompt), 2048)
        self.assertIn("front", prompt)
        self.assertIn("LOCKED CANON", prompt)
        self.assertIn("hero", prompt)

    def test_pipeline_retries_workers_ai_moderation_with_safe_neutral_prompt(self):
        prompts = []
        moderation_rejected = False

        def generator(*, prompt, reference_image):
            nonlocal moderation_rejected
            prompts.append(prompt)
            if reference_image is None:
                return self.png(transparent=False)
            if "Component: head" in prompt and not moderation_rejected:
                moderation_rejected = True
                raise RuntimeError("Private Workers AI generation failed: 3030 output flagged")
            return self.png(transparent=True)

        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(
                self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass
            )
            self.assertTrue(result["qc"]["complete"])
            self.assertEqual(result["generation_calls"], 18)
            self.assertTrue(moderation_rejected)
            safe_retry = next(p for p in prompts if "Isolated component: head" in p)
            self.assertIn("harmless", safe_retry)
            self.assertIn("fictional educational animation", safe_retry)
            self.assertLessEqual(len(safe_retry), 2048)

    def test_pipeline_generates_reference_then_sixteen_parts_and_manifest(self):
        calls = []
        def generator(*, prompt, reference_image):
            calls.append((prompt, reference_image))
            return self.png(transparent=reference_image is not None)

        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass)
            self.assertEqual(result["assets_generated"], 16)
            self.assertEqual(result["generation_calls"], 17)
            self.assertIsNone(calls[0][1])
            self.assertEqual(calls[1][1], Path(temp) / "character_reference.png")
            self.assertIn("#F5F5F5", calls[1][0])
            self.assertTrue(result["qc"]["complete"])
            self.assertTrue((Path(temp) / "character_asset_manifest.json").is_file())
            self.assertTrue(all((Path(temp) / f"{part}.png").is_file() for part in REQUIRED_CHARACTER_ASSET_PARTS))

    def test_pipeline_extracts_transparency_from_flat_neutral_rig_background(self):
        def generator(*, prompt, reference_image):
            return self.png(transparent=False)

        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass)
            self.assertTrue(result["qc"]["complete"])
            with Image.open(Path(temp) / "head.png") as part:
                self.assertEqual(part.mode, "RGBA")
                alpha_min, alpha_max = part.getchannel("A").getextrema()
                self.assertEqual(alpha_min, 0)
                self.assertEqual(alpha_max, 255)

    def test_cutout_accepts_small_isolated_rig_parts_such_as_eyes_and_mouth(self):
        image = Image.new("RGBA", (256, 256), (245, 245, 245, 255))
        image.paste((30, 40, 60, 255), (120, 120, 132, 132))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "small_part.png"
            info = _write_png(buffer.getvalue(), output, require_alpha=True)
            self.assertEqual(info["filename"], "small_part.png")
            with Image.open(output) as part:
                self.assertEqual(part.mode, "RGBA")
                self.assertEqual(part.getchannel("A").getextrema(), (0, 255))

    def test_cutout_accepts_mild_neutral_background_gradient(self):
        # Image models may introduce a subtle neutral brightness gradient even
        # when the canvas corners are all valid light-neutral background samples.
        image = Image.new("RGBA", (256, 256))
        pixels = image.load()
        for x in range(256):
            shade = 205 + round(50 * x / 255)
            for y in range(256):
                pixels[x, y] = (shade, shade, shade, 255)
        image.paste((30, 40, 60, 255), (116, 116, 140, 140))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "gradient_background.png"
            _write_png(buffer.getvalue(), output, require_alpha=True)
            with Image.open(output) as part:
                self.assertEqual(part.getchannel("A").getextrema(), (0, 255))
                self.assertEqual(part.getchannel("A").getbbox(), (116, 116, 140, 140))

    def test_cutout_accepts_tiny_isolated_details_at_production_resolution(self):
        # Small eyes/mouth/accessories can occupy much less than 0.15% of a
        # full-resolution generated canvas and must not be mistaken for an empty mask.
        image = Image.new("RGBA", (1024, 1024), (245, 245, 245, 255))
        image.paste((30, 40, 60, 255), (510, 510, 516, 516))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "tiny_detail.png"
            _write_png(buffer.getvalue(), output, require_alpha=True)
            with Image.open(output) as part:
                self.assertEqual(part.getchannel("A").getextrema(), (0, 255))
                self.assertEqual(part.getchannel("A").getbbox(), (510, 510, 516, 516))

    def test_cutout_accepts_uniform_tinted_background_without_erasing_foreground(self):
        image = Image.new("RGBA", (64, 64), (20, 40, 180, 255))
        image.paste((220, 150, 80, 255), (12, 12, 52, 52))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "tinted_background.png"
            _write_png(buffer.getvalue(), output, require_alpha=True)
            with Image.open(output) as part:
                self.assertEqual(part.getchannel("A").getextrema(), (0, 255))
                self.assertEqual(part.getchannel("A").getbbox(), (12, 12, 52, 52))

    def test_cutout_preserves_non_background_edge_pixels_without_rejecting_safe_background(self):
        image = Image.new("RGBA", (64, 64), (245, 245, 245, 255))
        image.paste((30, 40, 60, 255), (20, 20, 44, 44))
        # An isolated edge artifact must be preserved, not cause the whole rig
        # part to fail and not be erased as background.
        image.putpixel((0, 32), (10, 20, 30, 255))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "edge_artifact.png"
            _write_png(buffer.getvalue(), output, require_alpha=True)
            with Image.open(output) as part:
                self.assertEqual(part.getpixel((0, 32))[3], 255)
                self.assertEqual(part.getpixel((2, 32))[3], 0)
                self.assertEqual(part.getpixel((32, 32))[3], 255)

    def test_pipeline_rejects_nonuniform_background_after_one_corrective_retry(self):
        calls = []
        def generator(*, prompt, reference_image):
            calls.append(prompt)
            image = Image.new("RGBA", (32, 32))
            pixels = image.load()
            for x in range(32):
                color = (20 + x * 5, 40, 180 - x * 5)
                for y in range(32):
                    pixels[x, y] = (*color, 255)
            image.paste((220, 150, 80, 255), (8, 8, 24, 24))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            return buffer.getvalue()

        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(CharacterAssetPipelineError, "no stable uniform background") as raised:
                generate_character_asset_pack(self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass)
            self.assertIn("head.png", str(raised.exception))
            self.assertEqual(len(calls), 3)  # reference generation + failed rig output + one corrective retry
            self.assertIn("CRITICAL CORRECTION", calls[2])
            self.assertIn("all four corners", calls[2])

    def test_pipeline_recovers_head_cutout_on_corrective_retry(self):
        rig_calls = 0
        prompts = []
        def generator(*, prompt, reference_image):
            nonlocal rig_calls
            prompts.append(prompt)
            if reference_image is None:
                return self.png(transparent=False)
            rig_calls += 1
            if rig_calls == 1:
                image = Image.new("RGBA", (32, 32))
                pixels = image.load()
                for x in range(32):
                    color = (20 + x * 5, 40, 180 - x * 5)
                    for y in range(32):
                        pixels[x, y] = (*color, 255)
                image.paste((220, 150, 80, 255), (8, 8, 24, 24))
                buffer = io.BytesIO()
                image.save(buffer, format="PNG")
                return buffer.getvalue()
            return self.png(transparent=False)

        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(
                self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass
            )
            self.assertTrue(result["qc"]["complete"])
            self.assertEqual(result["generation_calls"], 18)
            self.assertEqual(rig_calls, 17)
            self.assertTrue(all(len(prompt) <= 2048 for prompt in prompts))
            self.assertIn("CRITICAL CORRECTION", prompts[2])
            self.assertIn("Component: head", prompts[2])
            with Image.open(Path(temp) / "head.png") as part:
                self.assertEqual(part.getchannel("A").getextrema(), (0, 255))

    def test_pipeline_extracts_safe_neutral_background_from_opaque_rig_parts(self):
        def generator(*, prompt, reference_image):
            return self.png(transparent=reference_image is None)
        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(self.profile(), temp, image_generator=generator, qc_supervisor=self.qc_pass)
            self.assertTrue(result["qc"]["complete"])
            with Image.open(Path(temp) / "head.png") as part:
                self.assertEqual(part.getchannel("A").getextrema(), (0, 255))

    def test_pipeline_requires_locked_bible_and_free_generator(self):
        profile = self.profile()
        profile["identity_lock"] = False
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(CharacterAssetPipelineError):
                generate_character_asset_pack(profile, temp, image_generator=lambda **kwargs: self.png(True))
            with self.assertRaises(CharacterAssetPipelineError):
                generate_character_asset_pack(self.profile(), temp, image_generator=None)



    def test_saved_production_character_bible_generates_dynamic_character_packs(self):
        bible = {
            "visual_style": "premium hand-drawn 2D anime",
            "global_negative_prompt": "no redesign, no costume changes",
            "characters": [
                {
                    "id": "mira", "name": "Mira", "age_range": "young adult",
                    "role": "student", "face_and_hair": "oval face, long dark hair",
                    "body_and_posture": "slim build, relaxed posture",
                    "fixed_costume": "cream kurta and blue jeans",
                    "distinctive_details": "small silver hair clip"
                },
                {
                    "id": "kabir", "name": "Kabir", "age_range": "young adult",
                    "role": "friend", "face_and_hair": "square face, short wavy hair",
                    "body_and_posture": "athletic build",
                    "fixed_costume": "green overshirt and dark trousers",
                    "distinctive_details": "right eyebrow scar"
                }
            ]
        }
        calls = []

        def generator(*, prompt, reference_image):
            calls.append((prompt, reference_image))
            return self.png(transparent=reference_image is not None)

        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_packs_from_bible(bible, temp, image_generator=generator, qc_supervisor=self.qc_pass)
            self.assertEqual(result["character_count"], 2)
            self.assertEqual(result["generation_calls"], 0)
            self.assertEqual(len(result["character_packs"]), 2)
            self.assertTrue(all(item["qc"]["complete"] for item in result["character_packs"]))
            self.assertEqual(calls, [])
            self.assertFalse(result["paid_services_allowed"])
            self.assertFalse(result["user_reference_required"])

    def test_cpu_pack_uploads_existing_local_reference_when_it_is_not_a_drive_checkpoint(self):
        profile = {
            "character_id": "mira",
            "display_name": "Mira",
            "identity_lock": True,
            "description": "young adult student with oval face, long dark hair and cream kurta",
            "face": "oval face",
            "hair": "long dark hair",
            "outfit": "cream kurta",
            "identity_anchors": ["silver hair clip"],
        }
        saved = []
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = Image.new("RGBA", (512, 768), (240, 235, 220, 255))
            reference.save(root / "character_reference.png", format="PNG")
            result = build_cpu_procedural_character_pack(
                profile,
                root,
                on_asset=lambda kind, name, path, info: saved.append((kind, name, info["sha256"])),
            )
            self.assertTrue(result["qc"]["complete"])
            expected_sha = __import__("hashlib").sha256(
                (root / "character_reference.png").read_bytes()
            ).hexdigest()
            self.assertIn(("reference", "character_reference", expected_sha), saved)
            self.assertIn("manifest", [kind for kind, _, _ in saved])

    def test_generation_resumes_drive_checkpointed_parts_without_new_ai_calls(self):
        saved_bytes = {}
        checkpoint = {"rig_parts": {}}

        def generator(*, prompt, reference_image):
            return self.png(transparent=reference_image is not None)

        def save(kind, name, path, info):
            key = (kind, name)
            saved_bytes[key] = path.read_bytes()
            record = {"drive_file_id": "drive-" + kind + "-" + name, "sha256": info["sha256"]}
            if kind == "reference":
                checkpoint["reference"] = record
            elif kind == "rig_part":
                checkpoint["rig_parts"][name] = record
            else:
                checkpoint["manifest"] = record

        with tempfile.TemporaryDirectory() as temp:
            first = generate_character_asset_pack(
                self.profile(), Path(temp) / "first", image_generator=generator, on_asset=save, qc_supervisor=self.qc_pass
            )
            self.assertEqual(first["generation_calls"], 17)
            self.assertEqual(len(saved_bytes), 18)

            def load(kind, name):
                return saved_bytes[(kind, name)]

            def no_generation(**kwargs):
                raise AssertionError("checkpointed character assets must not be regenerated")

            second = generate_character_asset_pack(
                self.profile(), Path(temp) / "second", image_generator=no_generation,
                existing_assets=checkpoint, asset_loader=load, qc_supervisor=self.qc_pass
            )
            self.assertEqual(second["generation_calls"], 0)
            self.assertEqual(second["resumed_assets"], 17)
            self.assertTrue(second["qc"]["complete"])

    def test_story_generation_creates_one_reference_and_rig_pack_per_detected_character(self):
        story = """A New Beginning
Cast: Mira, Kabir

Scene 1: Meeting (0-4 sec)
Visual: Mira waits near the station.
Mira: Are you ready?

Scene 2: Arrival (4-8 sec)
Visual: Kabir arrives at the station.
Kabir: Yes, let's go.

Scene 3: Departure (8-12 sec)
Visual: Mira and Kabir walk together.
Mira: Our story starts now.
"""
        scenes = parse_script(story)
        calls = []

        def generator(*, prompt, reference_image):
            calls.append((prompt, reference_image))
            return self.png(transparent=reference_image is not None)

        with tempfile.TemporaryDirectory() as temp:
            result = generate_story_character_asset_packs(
                story, scenes, temp, image_generator=generator, qc_supervisor=self.qc_pass
            )
            self.assertEqual(result["scene_count"], 3)
            self.assertEqual(result["character_count"], 2)
            self.assertEqual(len(result["character_packs"]), 2)
            self.assertEqual(result["generation_calls"], 34)
            self.assertEqual(len(calls), 34)
            self.assertFalse(result["user_reference_required"])
            self.assertFalse(result["paid_services_allowed"])
            self.assertTrue(all(pack["qc"]["complete"] for pack in result["character_packs"]))


    def test_visual_qc_is_disabled_and_structural_checks_still_complete(self):
        supervisor_calls = []
        def supervisor(**kwargs):
            supervisor_calls.append(kwargs)
            raise AssertionError("visual QC must not run when disabled by user")
        def generator(*, prompt, reference_image):
            return self.png(transparent=reference_image is not None)
        with tempfile.TemporaryDirectory() as temp:
            result = generate_character_asset_pack(
                self.profile(), temp, image_generator=generator, qc_supervisor=supervisor
            )
            self.assertEqual(result["generation_calls"], 17)
            self.assertEqual(supervisor_calls, [])
            self.assertTrue(result["qc"]["complete"])
            self.assertEqual(result["qc"]["visual_qc"]["status"], "skipped")
            self.assertEqual(result["qc"]["visual_qc"]["reason"], "disabled_by_user")
            manifest = __import__("json").loads((Path(temp) / "character_asset_manifest.json").read_text())
            self.assertFalse(manifest["rig_layout"]["visual_qc_required"])
            self.assertEqual(manifest["visual_qc"]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
