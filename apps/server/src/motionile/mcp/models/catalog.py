from typing import Annotated

from pydantic import Field, StringConstraints

from motionile.mcp.models.common import Slug, ToolInput, ToolOutput


class ListCategoriesInput(ToolInput):
    pass


class SubcategoryNode(ToolOutput):
    slug: str
    name: str
    description: str | None


class CategoryNode(ToolOutput):
    slug: str
    name: str
    description: str | None
    subcategories: list[SubcategoryNode]


class CategoryTree(ToolOutput):
    categories: list[CategoryNode]


class SearchTopicsInput(ToolInput):
    query: Annotated[str, StringConstraints(min_length=2, max_length=120)] = Field(
        description="Words to look for in topic titles and summaries"
    )
    limit: int = Field(default=10, ge=1, le=20, description="How many topics to return")


class TopicPath(ToolOutput):
    category: str
    subcategory: str
    topic: str


class TopicSummary(ToolOutput):
    id: str
    title: str
    summary: str | None
    difficulty: str
    suggested_duration_seconds: int
    path: TopicPath | None
    url: str | None


class TopicSearchResults(ToolOutput):
    topics: list[TopicSummary]


class GetTopicInput(ToolInput):
    category: Slug = Field(description="Category slug from list_categories or a topic path")
    subcategory: Slug = Field(description="Subcategory slug")
    topic: Slug = Field(description="Topic slug")


class TopicDetail(ToolOutput):
    topic: TopicSummary
    category_name: str
    subcategory_name: str
    skill_hints: list[str]
    related: list[TopicSummary]
