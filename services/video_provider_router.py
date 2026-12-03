"""Fail-closed provider routing for UNTRACED video generation.

The default policy is free_only. Local/owned providers are preferred; explicitly
verified free providers are optional. Paid and unknown providers are never
selected as fallbacks.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


CostClass = Literal["local", "free_verified", "paid"]


class ProviderPolicyError(RuntimeError):
    """Raised when a provider is not permitted by the active cost policy."""


@dataclass(frozen=True)
class ProviderRegistration:
    name: str
    provider: Any
    cost_class: CostClass
    enabled: bool = True


class VideoProviderRouter:
    """Choose providers without ever silently crossing the free/paid boundary."""

    def __init__(self, policy: str = "free_only") -> None:
        if policy != "free_only":
            raise ProviderPolicyError("UNTRACED currently supports only the free_only policy.")
        self.policy = policy
        self._providers: dict[str, ProviderRegistration] = {}

    def register(
        self,
        name: str,
        provider: Any,
        *,
        cost_class: CostClass,
        enabled: bool = True,
    ) -> None:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Provider name is required.")
        if cost_class not in {"local", "free_verified", "paid"}:
            raise ProviderPolicyError("Unknown provider cost class; refusing registration.")
        self._providers[clean_name] = ProviderRegistration(
            clean_name, provider, cost_class, bool(enabled)
        )

    def available(self) -> list[str]:
        """Return allowed providers in deterministic preference order."""
        order = {"local": 0, "free_verified": 1}
        allowed = [
            item for item in self._providers.values()
            if item.enabled and item.cost_class in order
        ]
        allowed.sort(key=lambda item: (order[item.cost_class], item.name))
        return [item.name for item in allowed]

    def resolve(self, preferred: str | None = None) -> ProviderRegistration:
        """Resolve an allowed provider; paid/unknown providers fail closed."""
        if preferred:
            item = self._providers.get(preferred)
            if item is None:
                raise ProviderPolicyError(f"Provider is not registered: {preferred}")
            if not item.enabled:
                raise ProviderPolicyError(f"Provider is disabled: {preferred}")
            if item.cost_class == "paid":
                raise ProviderPolicyError(
                    f"Provider '{preferred}' is paid and blocked by free_only policy."
                )
            return item

        names = self.available()
        if not names:
            raise ProviderPolicyError(
                "No local or verified-free video provider is available. "
                "Paid fallback is blocked; configure an owned local engine."
            )
        return self._providers[names[0]]

    def generate(self, *args: Any, preferred: str | None = None, **kwargs: Any) -> Any:
        """Call the selected provider's generate method without paid fallback."""
        registration = self.resolve(preferred)
        generate = getattr(registration.provider, "generate", None)
        if not callable(generate):
            raise ProviderPolicyError(
                f"Provider '{registration.name}' has no callable generate method."
            )
        return generate(*args, **kwargs)


def build_free_only_router(local_provider: Any = None, free_providers: dict[str, Any] | None = None) -> VideoProviderRouter:
    """Build the production-safe router; default to UNTRACED's owned offline engine."""
    router = VideoProviderRouter(policy="free_only")
    if local_provider is None:
        from services.local_2d_video_provider import Local2DVideoProvider
        local_provider = Local2DVideoProvider()
    router.register("untraced_local", local_provider, cost_class="local")
    for name, provider in (free_providers or {}).items():
        router.register(name, provider, cost_class="free_verified")
    return router
