import { EditorView } from "@codemirror/view";
import { act, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import MarkdownEditor from "@/features/skills/components/markdown-editor";
import MarkdownPreview from "@/features/skills/components/markdown-preview";

beforeAll(() => {
  const emptyRects = Object.assign([], { item: () => null }) as unknown as DOMRectList;
  Range.prototype.getClientRects = () => emptyRects;
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});

function Harness({ initial, onChange }: { initial: string; onChange: (value: string) => void }) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <span id="label">Instructions</span>
      <button
        type="button"
        onClick={() => {
          setValue("Replaced from outside");
        }}
      >
        Replace
      </button>
      <MarkdownEditor
        id="editor"
        labelledBy="label"
        describedBy="hint"
        invalid
        value={value}
        onChange={(next) => {
          setValue(next);
          onChange(next);
        }}
      />
    </>
  );
}

describe("markdown editor", () => {
  it("exposes an accessible multiline textbox that shows the value", () => {
    render(<Harness initial={"# Title\n\nBody"} onChange={vi.fn()} />);

    const textbox = screen.getByRole("textbox", { name: "Instructions" });
    expect(textbox).toHaveAttribute("aria-multiline", "true");
    expect(textbox).toHaveAttribute("aria-invalid", "true");
    expect(textbox).toHaveAttribute("aria-describedby", "hint");
    expect(textbox).toHaveTextContent("# Title");
    expect(textbox).toHaveTextContent("Body");
  });

  it("reports edits made in the editor", () => {
    const onChange = vi.fn();
    render(<Harness initial="Start" onChange={onChange} />);
    const textbox = screen.getByRole("textbox", { name: "Instructions" });
    const editor = textbox.closest<HTMLElement>(".cm-editor");
    const view = editor === null ? null : EditorView.findFromDOM(editor);

    act(() => {
      view?.dispatch({ changes: { from: 5, insert: " more" } });
    });

    expect(onChange).toHaveBeenCalledWith("Start more");
  });

  it("shows a value that changes from outside without reporting it as an edit", async () => {
    const onChange = vi.fn();
    render(<Harness initial="Start" onChange={onChange} />);

    await act(async () => {
      screen.getByRole("button", { name: "Replace" }).click();
      await Promise.resolve();
    });

    expect(screen.getByRole("textbox", { name: "Instructions" })).toHaveTextContent(
      "Replaced from outside",
    );
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe("markdown preview", () => {
  it("renders markdown as semantic elements", () => {
    render(<MarkdownPreview source={"# Title\n\n- one\n- two"} label="Rendered instructions" />);

    const article = screen.getByRole("article", { name: "Rendered instructions" });
    expect(article).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Title", level: 1 })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("never renders raw html from the skill text", () => {
    const { container } = render(
      <MarkdownPreview
        source={'Text <script>window.hacked = true</script> <img src="x" onerror="alert(1)">'}
        label="Rendered instructions"
      />,
    );

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
  });

  it("says when there is nothing to preview", () => {
    render(<MarkdownPreview source="   " label="Rendered instructions" />);

    expect(screen.getByText("Nothing to preview yet.")).toBeInTheDocument();
  });
});
