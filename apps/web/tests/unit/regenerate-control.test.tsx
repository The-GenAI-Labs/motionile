import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { RegenerateControl } from "@/features/publish-composer/components/regenerate-control";

function deferred() {
  let resolve: (value: boolean) => void = () => undefined;
  const promise = new Promise<boolean>((settle) => {
    resolve = settle;
  });
  return { promise, resolve };
}

const pendingFocusMoves = () =>
  new Promise<void>((settle) => {
    setTimeout(settle, 50);
  });

function renderControl(onGenerate: () => Promise<boolean>) {
  render(
    <>
      <RegenerateControl
        triggerLabel="Write the article"
        actionLabel="Write article"
        isPending={false}
        error={null}
        onGenerate={onGenerate}
      />
      <button type="button">Next account</button>
    </>,
  );
}

describe("RegenerateControl", () => {
  it("closes after a successful generation and returns focus to its trigger", async () => {
    const user = userEvent.setup();
    const pending = deferred();
    renderControl(() => pending.promise);

    await user.click(screen.getByRole("button", { name: "Write the article" }));
    await user.click(screen.getByRole("button", { name: "Write article" }));
    await act(async () => {
      pending.resolve(true);
      await Promise.resolve();
    });

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Write the article" })).toHaveFocus();
    });
  });

  it("leaves focus where the user moved it while the popover was closing", async () => {
    const user = userEvent.setup();
    const pending = deferred();
    renderControl(() => pending.promise);

    await user.click(screen.getByRole("button", { name: "Write the article" }));
    await user.click(screen.getByRole("button", { name: "Write article" }));
    await act(async () => {
      pending.resolve(true);
      await Promise.resolve();
    });
    screen.getByRole("button", { name: "Next account" }).focus();
    await act(pendingFocusMoves);

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next account" })).toHaveFocus();
  });

  it("stays open when the generation fails", async () => {
    const user = userEvent.setup();
    renderControl(() => Promise.resolve(false));

    await user.click(screen.getByRole("button", { name: "Write the article" }));
    await user.click(screen.getByRole("button", { name: "Write article" }));

    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
