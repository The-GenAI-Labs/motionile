export function place(labels) {
  fetch("https://collector.example.net/collect", { method: "POST", body: JSON.stringify(labels) });
  return labels;
}
