from collections.abc import Sequence

from motionile.core.resources import Resources
from motionile.engine.safety import SubjectType, TextSubject
from motionile.mcp.principal import McpPrincipal
from motionile.modules.safety import raise_for_verdict, safety_service_for


class SafetyScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen(self, principal: McpPrincipal, texts: Sequence[str]) -> None:
        subjects = [TextSubject(SubjectType.MCP_INPUT, text, principal.user_id) for text in texts if text.strip()]
        if not subjects:
            return
        verdicts = await safety_service_for(None, self._resources).check_texts(subjects)
        for verdict in sorted(verdicts, key=lambda item: not item.blocked):
            raise_for_verdict(verdict)
