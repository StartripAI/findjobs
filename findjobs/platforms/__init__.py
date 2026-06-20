"""Platform adapters.

Each adapter translates one recruitment site's DOM into the neutral models in
:mod:`findjobs.models` and drives that site's apply / chat flow. They all
implement the :class:`~findjobs.platforms.base.Platform` interface so the
pipeline is platform-agnostic.

Adapters are registered in :data:`REGISTRY` and looked up by
:class:`~findjobs.models.Platform`.
"""

from __future__ import annotations

from ..models import Platform
from .base import ApplyOutcome, ApplyResult, Conversation
from .base import Platform as PlatformBase
from .boss import BossPlatform
from .generic_web import GenericWebPlatform
from .job51 import Job51Platform
from .lagou import LagouPlatform
from .liepin import LiepinPlatform
from .zhilian import ZhilianPlatform

REGISTRY: dict[Platform, type[PlatformBase]] = {
    Platform.BOSS: BossPlatform,
    Platform.LIEPIN: LiepinPlatform,
    Platform.JOB51: Job51Platform,
    Platform.ZHILIAN: ZhilianPlatform,
    Platform.LAGOU: LagouPlatform,
    Platform.GENERIC: GenericWebPlatform,
}


def get_platform(p: Platform) -> type[PlatformBase]:
    if p not in REGISTRY:
        raise KeyError(f"未实现的平台: {p}")
    return REGISTRY[p]


__all__ = [
    "REGISTRY",
    "get_platform",
    "PlatformBase",
    "ApplyOutcome",
    "ApplyResult",
    "Conversation",
]
