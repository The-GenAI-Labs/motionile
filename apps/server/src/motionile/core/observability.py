from motionile.core.config import Settings
from motionile.core.error_tracking import init_error_tracking
from motionile.core.metrics import configure_metrics


def configure_observability(settings: Settings) -> None:
    configure_metrics(settings)
    init_error_tracking(settings)
