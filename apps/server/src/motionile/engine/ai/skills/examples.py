import json
import re
from dataclasses import dataclass, field
from typing import Final

from pydantic import JsonValue, TypeAdapter, ValidationError

from motionile.engine.ai.scenes.models import ComponentUse, ComposableModule, SceneAsset, SceneModule, SceneModuleV2
from motionile.engine.ai.skills.loader import SkillDocument, SkillLibraryError

EXAMPLE_SCENE_ID: Final = "demo"
EXAMPLE_HEADING: Final = re.compile(r"^#### Example(?P<runtime> \(runtime@1\.2\))?: (?P<title>.+)$")
ANY_HEADING: Final = re.compile(r"^#{1,4} ")
NARRATION_LINE: Final = re.compile(r'^Narration: "(?P<text>.+)"$')
LIBRARIES_LINE: Final = re.compile(r"^Libraries: (?P<names>[a-z0-9]+(?:, [a-z0-9]+)*)$")
FENCE_OPEN: Final = re.compile(r"^```(?P<language>[a-z]+)(?: id=(?P<asset>[a-z][a-z0-9-]{0,31}))?$")
FENCE_CLOSE: Final = "```"
V1_LANGUAGES: Final = frozenset({"js", "css", "svg"})
V2_LANGUAGES: Final = frozenset({*V1_LANGUAGES, "json"})
COMPONENTS_ADAPTER: Final = TypeAdapter(list[ComponentUse])


@dataclass(frozen=True, slots=True)
class SkillExample:
    skill: str
    title: str
    narration: str
    builder: str
    css: str
    assets: tuple[SceneAsset, ...]
    runtime_one_two: bool = False
    libraries: tuple[str, ...] = ()
    components: tuple[ComponentUse, ...] = ()

    def scene_module(self, scene_id: str = EXAMPLE_SCENE_ID) -> ComposableModule:
        if not self.runtime_one_two:
            return SceneModule(scene_id=scene_id, builder=self.builder, css=self.css, assets=list(self.assets))
        return SceneModuleV2.model_validate(
            {
                "sceneId": scene_id,
                "builder": self.builder,
                "css": self.css,
                "assets": [asset.model_dump(by_alias=True) for asset in self.assets],
                "libraries": list(self.libraries),
                "components": [component.model_dump(by_alias=True) for component in self.components],
            }
        )


@dataclass(frozen=True, slots=True)
class FencedBlock:
    language: str
    asset: str | None
    text: str


@dataclass(frozen=True, slots=True)
class ExampleSection:
    title: str
    runtime_one_two: bool
    lines: list[str] = field(default_factory=list[str])


def example_sections(body: str) -> list[ExampleSection]:
    sections: list[ExampleSection] = []
    current: ExampleSection | None = None
    in_fence = False
    for line in body.split("\n"):
        if line.startswith(FENCE_CLOSE):
            in_fence = not in_fence
        heading = None if in_fence else EXAMPLE_HEADING.match(line)
        if heading is not None:
            current = ExampleSection(heading["title"].strip(), heading["runtime"] is not None)
            sections.append(current)
        elif current is not None and not in_fence and ANY_HEADING.match(line):
            current = None
        elif current is not None:
            current.lines.append(line)
    return sections


def fenced_blocks(lines: list[str], origin: str) -> list[FencedBlock]:
    blocks: list[FencedBlock] = []
    index = 0
    while index < len(lines):
        opening = FENCE_OPEN.match(lines[index])
        index += 1
        if opening is None:
            continue
        content: list[str] = []
        while index < len(lines) and lines[index] != FENCE_CLOSE:
            content.append(lines[index])
            index += 1
        if index == len(lines):
            raise SkillLibraryError((f"{origin}: a code fence is never closed",))
        index += 1
        blocks.append(FencedBlock(opening["language"], opening["asset"], "\n".join(content)))
    return blocks


def narration_of(lines: list[str], origin: str) -> str:
    matches = [match for line in lines if (match := NARRATION_LINE.match(line)) is not None]
    if len(matches) != 1:
        raise SkillLibraryError((f"{origin}: an example needs exactly one Narration line",))
    return matches[0]["text"]


def libraries_of(lines: list[str], origin: str, *, runtime_one_two: bool) -> tuple[str, ...]:
    matches = [match for line in lines if (match := LIBRARIES_LINE.match(line)) is not None]
    if len(matches) > 1 or (matches and not runtime_one_two):
        raise SkillLibraryError((f"{origin}: only a runtime@1.2 example takes one Libraries line",))
    return tuple(matches[0]["names"].split(", ")) if matches else ()


def single_block(blocks: list[FencedBlock], language: str, origin: str, *, required: bool) -> str:
    found = [block for block in blocks if block.language == language and block.asset is None]
    if len(found) > 1 or (required and not found):
        raise SkillLibraryError(
            (f"{origin}: an example needs {'exactly' if required else 'at most'} one {language} block",)
        )
    return found[0].text if found else ""


def components_of(blocks: list[FencedBlock], origin: str) -> tuple[ComponentUse, ...]:
    text = single_block(blocks, "json", origin, required=False)
    if not text:
        return ()
    try:
        raw: JsonValue = json.loads(text)
        return tuple(COMPONENTS_ADAPTER.validate_python(raw))
    except (ValueError, ValidationError) as error:
        raise SkillLibraryError((f"{origin}: the json block must be a list of components",)) from error


def build_example(skill: str, section: ExampleSection) -> SkillExample:
    origin = f"{skill}: example {section.title!r}"
    blocks = fenced_blocks(section.lines, origin)
    languages = V2_LANGUAGES if section.runtime_one_two else V1_LANGUAGES
    unknown = sorted({block.language for block in blocks} - languages)
    if unknown:
        raise SkillLibraryError((f"{origin}: unsupported code blocks: {', '.join(unknown)}",))
    assets = tuple(
        SceneAsset(id=block.asset, svg=block.text) for block in blocks if block.language == "svg" and block.asset
    )
    if len(assets) != sum(1 for block in blocks if block.language == "svg"):
        raise SkillLibraryError((f"{origin}: every svg block needs an id",))
    example = SkillExample(
        skill=skill,
        title=section.title,
        narration=narration_of(section.lines, origin),
        builder=single_block(blocks, "js", origin, required=True),
        css=single_block(blocks, "css", origin, required=False),
        assets=assets,
        runtime_one_two=section.runtime_one_two,
        libraries=libraries_of(section.lines, origin, runtime_one_two=section.runtime_one_two),
        components=components_of(blocks, origin),
    )
    try:
        example.scene_module()
    except ValidationError as error:
        raise SkillLibraryError((f"{origin}: the example is not a valid scene module",)) from error
    return example


def extract_examples(document: SkillDocument) -> tuple[SkillExample, ...]:
    return tuple(build_example(document.slug, section) for section in example_sections(document.body))
