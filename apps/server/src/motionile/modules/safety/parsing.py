import sys

from motionile.core.config import Settings
from motionile.engine.ai.rag.sandboxed import ParseProcessConfig


def parse_process_for(settings: Settings) -> ParseProcessConfig:
    process = settings.process_environment
    safety = settings.safety
    allowed = {"PATH": process.path, "SYSTEMROOT": process.system_root}
    return ParseProcessConfig(
        memory_mib=safety.parser_memory_mib,
        cpu_seconds=safety.parser_cpu_seconds,
        wall_seconds=float(safety.parser_wall_seconds),
        require_limits=sys.platform != "win32",
        environment={name: value for name, value in allowed.items() if value},
    )
