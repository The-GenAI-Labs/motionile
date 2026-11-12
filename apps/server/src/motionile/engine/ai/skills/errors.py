from uuid import UUID


class NoStyleSkillError(Exception):
    code = "no_style_skill"

    def __init__(self, slug: str) -> None:
        super().__init__(f"the style skill {slug} is not available")
        self.slug = slug


class PinnedSkillUnavailableError(Exception):
    code = "pinned_skill_unavailable"

    def __init__(self, skill_id: UUID | None = None) -> None:
        super().__init__("a pinned skill is no longer available")
        self.skill_id = skill_id


class PinnedSkillsUnfitError(Exception):
    code = "pinned_skills_unfit"

    def __init__(self, reason: str) -> None:
        super().__init__(f"the pinned skills do not fit: {reason}")
        self.reason = reason


class FormatUnavailableError(Exception):
    code = "format_unavailable"

    def __init__(self, video_type: str) -> None:
        super().__init__(f"the format skill {video_type} is not available")
        self.video_type = video_type
