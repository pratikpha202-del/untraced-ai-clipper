import tempfile, unittest
from pathlib import Path
from unittest.mock import patch, Mock
from untraced_2d_engine.open_source_pipeline import OpenSourceToolError, find_blender, render_blender_environment, blender_scene_script_path, toolchain_report

class OpenSourcePipelineTests(unittest.TestCase):
    def test_tool_profiles_describe_roles(self):
        r=toolchain_report()
        self.assertIn("camera",r["blender"]["role"])
        self.assertIn("skeleton",r["opentoonz"]["role"])
        self.assertIn("anime",r["krita"]["role"])
    def test_missing_blender_is_optional_and_clear(self):
        with patch("untraced_2d_engine.open_source_pipeline.shutil.which",return_value=None):
            self.assertIsNone(find_blender())
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaisesRegex(OpenSourceToolError,"not installed"):
                    render_blender_environment("college_ride",Path(d)/"plate.png")
    def test_unknown_environment_rejected(self):
        with self.assertRaisesRegex(ValueError,"unsupported environment"):
            render_blender_environment("unknown","plate.png")
    def test_blender_builder_is_present_and_uses_render_api(self):
        p=blender_scene_script_path()
        self.assertTrue(p.is_file())
        self.assertIn("bpy.ops.render.render",p.read_text())
    def test_success_requires_real_nonempty_output(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"plate.png"
            def fake_run(command,**kwargs):
                out.write_bytes(b"png"); return Mock(returncode=0,stdout="",stderr="")
            with patch("untraced_2d_engine.open_source_pipeline.find_blender",return_value="/usr/bin/blender"), patch("untraced_2d_engine.open_source_pipeline.subprocess.run",side_effect=fake_run):
                self.assertEqual(render_blender_environment("college_ride",out),out.resolve())
                self.assertGreater(out.stat().st_size,0)

if __name__=="__main__": unittest.main()
