const ENTRIES = [{"title":"Ocean tides explained","host":"noaa.example"},{"title":"Field notes","host":""}];
const HEADING = "Sources";
const MORE = "";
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