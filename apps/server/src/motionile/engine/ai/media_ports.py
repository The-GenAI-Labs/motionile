from typing import Protocol

from motionile.engine.ai.ports import JobSnapshot, MediaInventory, SceneMediaRecord
from motionile.engine.ai.storyboard_v3 import SceneV3
from motionile.engine.media.resolve import MediaJob


class SceneMediaResolver(Protocol):
    async def resolve_scene(self, scene: SceneV3, job: MediaJob) -> list[SceneMediaRecord]: ...


class SceneMediaPort(Protocol):
    async def prepare(self, job: JobSnapshot) -> None: ...

    async def resolver(self, job: JobSnapshot) -> SceneMediaResolver: ...

    async def inventory(self, job: JobSnapshot) -> MediaInventory: ...
