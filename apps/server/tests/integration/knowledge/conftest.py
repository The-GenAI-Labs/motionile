from collections.abc import AsyncIterator, Iterator

import pytest
from tests.integration.knowledge.fixture_server import FixtureSite, running_site
from tests.integration.knowledge.support import KnowledgeApi, purge_knowledge
from tests.integration.media_support import MediaApi


@pytest.fixture
def fixture_site() -> Iterator[FixtureSite]:
    with running_site() as site:
        yield site


@pytest.fixture
async def knowledge_api(media_api: MediaApi) -> AsyncIterator[KnowledgeApi]:
    await purge_knowledge(media_api.database)
    api = KnowledgeApi(media_api)
    api.rebind(allow_private_fetch=True)
    yield api
    await purge_knowledge(media_api.database)
