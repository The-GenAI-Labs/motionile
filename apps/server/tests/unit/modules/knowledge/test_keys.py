from uuid import UUID

import pytest

from motionile.core.storage.base import validate_key
from motionile.modules.media import knowledge_document_key, user_knowledge_prefix, user_media_prefix

USER = UUID("0199eb00-0000-7000-8000-0000000000a1")
OTHER = UUID("0199eb00-0000-7000-8000-0000000000ff")
SOURCE = UUID("0199eb00-0000-7000-8000-0000000000b2")


def test_knowledge_documents_live_under_the_owners_private_prefix() -> None:
    assert user_knowledge_prefix(USER) == f"knowledge/u/{USER}/"
    assert knowledge_document_key(USER, SOURCE, "pdf") == f"knowledge/u/{USER}/{SOURCE}/document.pdf"
    assert validate_key(knowledge_document_key(USER, SOURCE, "docx")).startswith(user_knowledge_prefix(USER))


def test_knowledge_keys_never_touch_the_cdn_prefix_or_another_users_prefix() -> None:
    key = knowledge_document_key(USER, SOURCE, "md")

    assert not key.startswith("media/")
    assert not key.startswith(user_media_prefix(USER))
    assert not key.startswith(user_knowledge_prefix(OTHER))


@pytest.mark.parametrize("ext", ["", "PDF", "pdf/", ".pdf", "../x", "waytoolongext"])
def test_extensions_are_validated(ext: str) -> None:
    with pytest.raises(ValueError, match="invalid file extension"):
        knowledge_document_key(USER, SOURCE, ext)
