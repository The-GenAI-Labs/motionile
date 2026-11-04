from motionile.core.errors import ConflictError, NotFoundError


class ReportNotFoundError(NotFoundError):
    default_code = "report_not_found"
    title = "Report not found"


class ReportAlreadyHandledError(ConflictError):
    default_code = "report_already_handled"
    title = "The report was already handled differently"


class ReportActionNotApplicableError(ConflictError):
    default_code = "report_action_not_applicable"
    title = "This action does not apply to the report"


class ShareLinkNotFoundError(NotFoundError):
    default_code = "share_link_not_found"
    title = "Share link not found"


class ModeratedUserNotFoundError(NotFoundError):
    default_code = "user_not_found"
    title = "User not found"
