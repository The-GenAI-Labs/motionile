from motionile.core.errors import ConflictError, NotFoundError


class ContactMessageNotFoundError(NotFoundError):
    default_code = "contact_message_not_found"
    title = "Contact message not found"


class ContactMessageHandledError(ConflictError):
    default_code = "contact_message_already_handled"
    title = "The message was already marked differently"
