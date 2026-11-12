from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, GetPromptResult, Prompt, PromptArgument, PromptMessage, TextContent

MAX_ARGUMENT_CHARS: Final = 500


@dataclass(frozen=True)
class PromptSpec:
    name: str
    title: str
    description: str
    arguments: tuple[PromptArgument, ...]
    template: str

    def definition(self) -> Prompt:
        return Prompt(name=self.name, title=self.title, description=self.description, arguments=list(self.arguments))


TOPIC = PromptArgument(name="topic", description="What the video should explain", required=True)

PROMPTS: Final = (
    PromptSpec(
        name="quick-video",
        title="Quick video",
        description="Make a narrated explainer video with Motionile AI in a few steps.",
        arguments=(TOPIC,),
        template=(
            "Make a Motionile explainer video about: {topic}\n\n"
            "1. Call search_topics with the subject; if a topic fits use its ID, otherwise use the text as the query.\n"
            "2. Call estimate with kind create and tell me the credits before anything is spent.\n"
            "3. After I agree, call create_video with maxCredits set to that estimate and a new idempotencyKey.\n"
            "4. Poll get_video every pollAfterSeconds until terminal is true.\n"
            "5. Share the player link from the result."
        ),
    ),
    PromptSpec(
        name="review-and-create",
        title="Review the storyboard, then create",
        description="Plan a video, review and edit its storyboard with me, then render it.",
        arguments=(TOPIC,),
        template=(
            "Plan a Motionile video about: {topic}\n\n"
            "1. Call estimate with kind create and tell me the credits.\n"
            "2. After I agree, call create_video with reviewStoryboard true, maxCredits and a new idempotencyKey.\n"
            "3. Poll get_video until the status is awaiting_approval, then call get_storyboard and show me every "
            "scene's narration.\n"
            "4. Apply the edits I ask for with update_storyboard, or replan with regenerate_storyboard.\n"
            "5. When I approve, call approve_storyboard and poll get_video until terminal is true."
        ),
    ),
    PromptSpec(
        name="create-explainer",
        title="Write the video yourself",
        description="Write the storyboard and scenes with your own model and render them on Motionile.",
        arguments=(
            TOPIC,
            PromptArgument(name="durationSeconds", description="Target length in seconds, 10 to 120"),
        ),
        template=(
            "Write a Motionile explainer video about: {topic} (target length: {durationSeconds} seconds)\n\n"
            "1. Call get_authoring_guide and list_styles; read get_skill for any style you use.\n"
            "2. Write a storyboard@2 document and check it with validate_storyboard until it is valid.\n"
            "3. Write one scene-module@1 per scene, or a scene-module@2 where a registry library or component "
            "helps, and check them with validate_scenes until they are valid.\n"
            "4. Call estimate with kind custom and tell me the credits.\n"
            "5. After I agree, call render_custom_video with maxCredits and a new idempotencyKey.\n"
            "6. Poll get_video until terminal is true and share the player link."
        ),
    ),
    PromptSpec(
        name="grounded-video",
        title="Video from my sources",
        description="Make a video grounded in my own knowledge sources, with citations.",
        arguments=(
            TOPIC,
            PromptArgument(name="url", description="A web page to add as a source first"),
        ),
        template=(
            "Make a Motionile video about: {topic}, grounded in my sources. Source to add: {url}\n\n"
            "1. If a source URL is given, call add_source_url and poll get_source until it is ready.\n"
            "2. Call list_sources and pick the ready sources that fit.\n"
            "3. Call estimate with kind create, those sourceIds and showSourcesCard, and tell me the credits.\n"
            "4. After I agree, call create_video with the sourceIds, maxCredits and a new idempotencyKey.\n"
            "5. Poll get_video until terminal is true and list the sources it used."
        ),
    ),
    PromptSpec(
        name="publish-video",
        title="Publish a video",
        description="Draft captions for my connected accounts, review them with me, then publish.",
        arguments=(PromptArgument(name="videoId", description="The finished video to publish", required=True),),
        template=(
            "Publish my Motionile video {videoId}.\n\n"
            "1. Call list_connected_accounts and ask me which accounts to use.\n"
            "2. Call draft_publication for the video and those accounts, then show me every caption and issue.\n"
            "3. Apply my changes in the composer link if I want any.\n"
            "4. Only when I say publish, call publish with maxCredits set to the estimate and a new idempotencyKey.\n"
            "5. Poll get_publication until terminal is true and give me the post links."
        ),
    ),
)
PROMPTS_BY_NAME: Final = {prompt.name: prompt for prompt in PROMPTS}


def bounded(value: str | None) -> str:
    text = (value or "").strip()
    return text[:MAX_ARGUMENT_CHARS] if text else "not given"


def prompt_result(name: str, arguments: Mapping[str, str] | None) -> GetPromptResult:
    spec = PROMPTS_BY_NAME.get(name)
    if spec is None:
        raise MCPError(INVALID_PARAMS, f"Unknown prompt: {name}")
    values = arguments or {}
    missing = [argument.name for argument in spec.arguments if argument.required and not values.get(argument.name)]
    if missing:
        raise MCPError(INVALID_PARAMS, f"Missing prompt arguments: {', '.join(missing)}")
    text = spec.template.format(**{argument.name: bounded(values.get(argument.name)) for argument in spec.arguments})
    return GetPromptResult(
        description=spec.description,
        messages=[PromptMessage(role="user", content=TextContent(type="text", text=text))],
    )
