from typing import Final

from motionile.core.resources import Resources
from motionile.mcp.links import WebLinks
from motionile.mcp.models.catalog import (
    CategoryNode,
    CategoryTree,
    SubcategoryNode,
    TopicDetail,
    TopicPath,
    TopicSummary,
)
from motionile.modules.catalog import CatalogService

EXPLORE_PREFIX: Final = "/explore/"
PATH_PARTS: Final = 3
MILLISECONDS: Final = 1000


def topic_path(path: str | None) -> TopicPath | None:
    if path is None or not path.startswith(EXPLORE_PREFIX):
        return None
    parts = path.removeprefix(EXPLORE_PREFIX).split("/")
    if len(parts) != PATH_PARTS:
        return None
    return TopicPath(category=parts[0], subcategory=parts[1], topic=parts[2])


class CatalogAdapter:
    def __init__(self, resources: Resources, links: WebLinks) -> None:
        self._resources = resources
        self._links = links

    def _summary(  # noqa: PLR0913
        self,
        *,
        topic_id: object,
        title: str,
        summary: str | None,
        difficulty: str,
        duration_ms: int,
        path: TopicPath | None,
    ) -> TopicSummary:
        return TopicSummary(
            id=str(topic_id),
            title=title,
            summary=summary,
            difficulty=difficulty,
            suggested_duration_seconds=max(1, duration_ms // MILLISECONDS),
            path=path,
            url=self._links.explore(path.category, path.subcategory, path.topic) if path is not None else None,
        )

    async def tree(self) -> CategoryTree:
        resources = self._resources
        async with resources.database.transaction() as session:
            tree = await CatalogService(session, resources.redis_store, resources.cursor_codec).tree()
        return CategoryTree(
            categories=[
                CategoryNode(
                    slug=item.slug,
                    name=item.name,
                    description=item.description,
                    subcategories=[
                        SubcategoryNode(slug=child.slug, name=child.name, description=child.description)
                        for child in item.children
                    ],
                )
                for item in tree.categories
            ]
        )

    async def search(self, query: str, limit: int) -> list[TopicSummary]:
        resources = self._resources
        async with resources.database.transaction() as session:
            found = await CatalogService(session, resources.redis_store, resources.cursor_codec).search(query, limit)
        return [
            self._summary(
                topic_id=item.id,
                title=item.title,
                summary=item.summary,
                difficulty=item.difficulty,
                duration_ms=item.suggested_duration_ms,
                path=topic_path(item.path),
            )
            for item in found
        ]

    async def topic(self, category: str, subcategory: str, topic: str) -> TopicDetail:
        resources = self._resources
        async with resources.database.transaction() as session:
            detail = await CatalogService(session, resources.redis_store, resources.cursor_codec).topic_detail(
                category, subcategory, topic
            )
        found = detail.topic
        return TopicDetail(
            topic=self._summary(
                topic_id=found.id,
                title=found.title,
                summary=found.summary,
                difficulty=found.difficulty,
                duration_ms=found.suggested_duration_ms,
                path=TopicPath(category=category, subcategory=subcategory, topic=topic),
            ),
            category_name=detail.category.name,
            subcategory_name=detail.subcategory.name,
            skill_hints=list(found.skill_hints),
            related=[
                self._summary(
                    topic_id=item.id,
                    title=item.title,
                    summary=item.summary,
                    difficulty=item.difficulty,
                    duration_ms=item.suggested_duration_ms,
                    path=TopicPath(category=category, subcategory=subcategory, topic=item.slug),
                )
                for item in detail.related_topics
            ],
        )
