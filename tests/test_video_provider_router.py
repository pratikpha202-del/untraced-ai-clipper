"""Tests for the free-only provider router."""
import unittest

from services.local_2d_video_provider import Local2DVideoProvider
from services.video_provider_router import (
    ProviderPolicyError,
    VideoProviderRouter,
    build_free_only_router,
)


class FakeProvider:
    def __init__(self, label):
        self.label = label
        self.calls = []

    def generate(self, prompt):
        self.calls.append(prompt)
        return f"{self.label}:{prompt}"


class VideoProviderRouterTests(unittest.TestCase):
    def test_default_router_uses_owned_offline_engine(self):
        router = build_free_only_router()
        selected = router.resolve()
        self.assertEqual(selected.name, "untraced_local")
        self.assertIsInstance(selected.provider, Local2DVideoProvider)


    def test_local_provider_leaves_project_aspect_and_fps_as_defaults(self):
        import inspect
        signature = inspect.signature(Local2DVideoProvider.generate)
        self.assertIsNone(signature.parameters["aspect"].default)
        self.assertIsNone(signature.parameters["fps"].default)

    def test_local_provider_is_preferred_over_free_remote(self):
        local = FakeProvider("local")
        remote = FakeProvider("free")
        router = build_free_only_router(local, {"free_api": remote})
        self.assertEqual(router.available(), ["untraced_local", "free_api"])
        self.assertEqual(router.generate("scene"), "local:scene")
        self.assertEqual(local.calls, ["scene"])
        self.assertEqual(remote.calls, [])

    def test_paid_provider_is_never_selected_automatically(self):
        local = FakeProvider("local")
        paid = FakeProvider("paid")
        router = VideoProviderRouter()
        router.register("local", local, cost_class="local")
        router.register("paid_cloud", paid, cost_class="paid")
        self.assertEqual(router.resolve().name, "local")
        self.assertNotIn("paid_cloud", router.available())
        self.assertEqual(router.generate("scene"), "local:scene")
        self.assertEqual(paid.calls, [])

    def test_explicit_paid_preference_is_rejected(self):
        router = VideoProviderRouter()
        router.register("paid_cloud", FakeProvider("paid"), cost_class="paid")
        with self.assertRaisesRegex(ProviderPolicyError, "blocked by free_only"):
            router.resolve("paid_cloud")

    def test_no_free_provider_fails_closed_without_paid_fallback(self):
        router = VideoProviderRouter()
        router.register("paid_cloud", FakeProvider("paid"), cost_class="paid")
        with self.assertRaisesRegex(ProviderPolicyError, "Paid fallback is blocked"):
            router.resolve()

    def test_unknown_policy_and_cost_class_are_rejected(self):
        with self.assertRaises(ProviderPolicyError):
            VideoProviderRouter(policy="allow_paid")
        router = VideoProviderRouter()
        with self.assertRaises(ProviderPolicyError):
            router.register("mystery", FakeProvider("x"), cost_class="unknown")


if __name__ == "__main__":
    unittest.main()
