from dataclasses import dataclass, field

from motionile.engine.skill_archive import read_archive
from motionile.modules.skills.packager import SKILL_ARCHIVE_LIMITS, ArchiveContents, contents_of


@dataclass
class InProcessArchiveInspector:
    inspected: list[int] = field(default_factory=list[int])

    async def inspect(self, data: bytes) -> ArchiveContents:
        self.inspected.append(len(data))
        return contents_of(read_archive(data, SKILL_ARCHIVE_LIMITS))
