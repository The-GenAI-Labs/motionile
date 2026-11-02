import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from motionile.engine.ai.scenes.models import SceneModule, scene_root_class
from motionile.engine.ai.search.domains import host_of
from motionile.engine.ai.storyboard import SOURCES_SCENE_ID, StoryboardLimits

MAX_CARD_ENTRIES: Final = 4
MAX_TITLE_CHARACTERS: Final = 56
MAX_HOST_CHARACTERS: Final = 48
DEFAULT_LANGUAGE: Final = "en"
ROOT_PLACEHOLDER: Final = "__ROOT__"
ENTRIES_PLACEHOLDER: Final = "__ENTRIES__"
HEADING_PLACEHOLDER: Final = "__HEADING__"
MORE_PLACEHOLDER: Final = "__MORE__"
BACKSLASH: Final = chr(92)
JSON_ESCAPES: Final = {"<": BACKSLASH + "u003c", ">": BACKSLASH + "u003e", "&": BACKSLASH + "u0026"}
ELLIPSIS: Final = "\N{HORIZONTAL ELLIPSIS}"


@dataclass(frozen=True, slots=True)
class CardText:
    heading: str
    narration: str


CARD_TEXTS: Final[Mapping[str, CardText]] = MappingProxyType(
    {
        "en": CardText("Sources", "These are the sources used in this video."),
        "hi": CardText("स्रोत", "इस वीडियो में इस्तेमाल किए गए स्रोत ये हैं।"),
    }
)


@dataclass(frozen=True, slots=True)
class CardSource:
    title: str
    uri: str | None


@dataclass(frozen=True, slots=True)
class CardEntry:
    title: str
    host: str


def card_text(language: str) -> CardText:
    return CARD_TEXTS.get(language.split("-", maxsplit=1)[0].lower(), CARD_TEXTS[DEFAULT_LANGUAGE])


def card_duration_ms(language: str, limits: StoryboardLimits | None = None) -> int:
    return (limits or StoryboardLimits()).spoken_duration_ms(card_text(language).narration)


def clipped(text: str, limit: int) -> str:
    line = " ".join("".join(character if character.isprintable() else " " for character in text).split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + ELLIPSIS


def card_entries(sources: Sequence[CardSource]) -> tuple[list[CardEntry], int]:
    unique: dict[tuple[str, str], CardEntry] = {}
    for source in sources:
        host = (host_of(source.uri) or "") if source.uri else ""
        title = clipped(source.title, MAX_TITLE_CHARACTERS) or host
        if not title:
            continue
        unique.setdefault(
            (title, host), CardEntry(title=title, host=clipped(host.removeprefix("www."), MAX_HOST_CHARACTERS))
        )
    entries = list(unique.values())
    return entries[:MAX_CARD_ENTRIES], max(len(entries) - MAX_CARD_ENTRIES, 0)


def json_literal(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    for character, replacement in JSON_ESCAPES.items():
        encoded = encoded.replace(character, replacement)
    return encoded


CARD_BUILDER = """const ENTRIES = __ENTRIES__;
const HEADING = __HEADING__;
const MORE = __MORE__;
const IN_SECONDS = 0.35;
const STAGGER_SECONDS = 0.14;
const START_SECONDS = 0.15;
const latest = Math.max(ctx.duration - IN_SECONDS, 0);
const at = (index) => Math.min(START_SECONDS + index * STAGGER_SECONDS, latest);
const stage = document.createElement("div");
stage.className = "mo-sc-stage";
const heading = document.createElement("p");
heading.className = "mo-sc-heading";
heading.dir = "auto";
heading.textContent = HEADING;
const list = document.createElement("ul");
list.className = "mo-sc-list";
stage.append(heading, list);
ctx.root.append(stage);
ctx.timeline.fromTo(heading, { opacity: 0, y: 16 }, { opacity: 1, y: 0, duration: IN_SECONDS, ease: "power3.out" }, 0);
ENTRIES.forEach((entry, index) => {
  const item = document.createElement("li");
  item.className = "mo-sc-item";
  const title = document.createElement("span");
  title.className = "mo-sc-title";
  title.dir = "auto";
  title.textContent = entry.title;
  item.append(title);
  if (entry.host) {
    const host = document.createElement("span");
    host.className = "mo-sc-host";
    host.textContent = entry.host;
    item.append(host);
  }
  list.append(item);
  const reveal = { opacity: 1, y: 0, duration: IN_SECONDS, ease: "power3.out" };
  ctx.timeline.fromTo(item, { opacity: 0, y: 20 }, reveal, at(index + 1));
});
if (MORE) {
  const more = document.createElement("p");
  more.className = "mo-sc-more";
  more.textContent = MORE;
  stage.append(more);
  ctx.timeline.fromTo(more, { opacity: 0 }, { opacity: 1, duration: IN_SECONDS, ease: "none" }, at(ENTRIES.length + 1));
}
"""

CARD_CSS = """.__ROOT__ {
  display: flex;
  align-items: center;
  justify-content: center;
}
.__ROOT__ .mo-sc-stage {
  display: flex;
  flex-direction: column;
  gap: calc(var(--mo-unit) * 2);
  width: 100%;
  max-height: 100%;
}
.__ROOT__ .mo-sc-heading {
  margin: 0;
  color: var(--mo-text);
  font-size: var(--mo-text-subtitle);
  font-weight: 700;
  line-height: 1.2;
}
.__ROOT__ .mo-sc-list {
  display: flex;
  flex-direction: column;
  gap: calc(var(--mo-unit) * 1.5);
  margin: 0;
  padding: 0;
  list-style: none;
}
.__ROOT__ .mo-sc-item {
  display: flex;
  flex-direction: column;
  gap: calc(var(--mo-unit) * 0.4);
  padding-inline-start: calc(var(--mo-unit) * 2);
  border-inline-start: 4px solid var(--mo-accent);
}
.__ROOT__ .mo-sc-title {
  color: var(--mo-text);
  font-size: var(--mo-text-body);
  font-weight: 600;
  line-height: 1.25;
  overflow-wrap: anywhere;
}
.__ROOT__ .mo-sc-host {
  color: var(--mo-text-secondary);
  font-family: "Geist Mono", monospace;
  font-size: var(--mo-text-small);
  line-height: 1.25;
}
.__ROOT__ .mo-sc-more {
  margin: 0;
  color: var(--mo-text-secondary);
  font-size: var(--mo-text-small);
  line-height: 1.25;
}
"""


def sources_card_module(language: str, sources: Sequence[CardSource]) -> SceneModule:
    entries, hidden = card_entries(sources)
    builder = (
        CARD_BUILDER.replace(ENTRIES_PLACEHOLDER, json_literal([{"title": e.title, "host": e.host} for e in entries]))
        .replace(HEADING_PLACEHOLDER, json_literal(card_text(language).heading))
        .replace(MORE_PLACEHOLDER, json_literal(f"+{hidden}" if hidden else ""))
    )
    css = CARD_CSS.replace(f".{ROOT_PLACEHOLDER}", f".{scene_root_class(SOURCES_SCENE_ID)}")
    return SceneModule(scene_id=SOURCES_SCENE_ID, builder=builder, css=css)
