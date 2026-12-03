from .base import Platform
from .bluesky import Bluesky
from .linkedin import LinkedIn
from .meta import Facebook, Instagram, Threads
from .x import X
from .youtube import YouTube

REGISTRY: dict[str, type[Platform]] = {
    cls.name: cls for cls in (X, Bluesky, Facebook, Instagram, Threads, LinkedIn, YouTube)
}

__all__ = ["REGISTRY", "Platform"]
