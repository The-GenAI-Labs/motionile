export type ShortcutAction =
  | "toggle-play"
  | "shuttle-back"
  | "shuttle-stop"
  | "shuttle-forward"
  | "frame-back"
  | "frame-forward"
  | "second-back"
  | "second-forward"
  | "go-start"
  | "go-end"
  | "split"
  | "delete"
  | "ripple-delete"
  | "undo"
  | "redo"
  | "toggle-snap"
  | "zoom-in"
  | "zoom-out"
  | "previous-clip"
  | "next-clip"
  | "clear-selection"
  | "add-title"
  | "help";

export interface ShortcutKeyEvent {
  key: string;
  shiftKey: boolean;
  altKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
}

export interface ShortcutHelp {
  keys: string;
  description: string;
}

export interface ShortcutGroup {
  title: string;
  items: readonly ShortcutHelp[];
}

export const SHORTCUT_GROUPS: readonly ShortcutGroup[] = [
  {
    title: "Playback",
    items: [
      { keys: "Space", description: "Play or pause" },
      { keys: "J", description: "Play backwards; press again to go faster" },
      { keys: "K", description: "Stop" },
      { keys: "L", description: "Play forwards; press again to go faster" },
      { keys: "Left arrow / Right arrow", description: "Step one frame" },
      { keys: "Shift + Left arrow / Right arrow", description: "Step one second" },
      { keys: "Home / End", description: "Go to the start or the end" },
    ],
  },
  {
    title: "Editing",
    items: [
      {
        keys: "Ctrl or Cmd + K",
        description: "Split the selected clips, or every clip, at the playhead",
      },
      { keys: "Backspace or Delete", description: "Delete the selected clips" },
      { keys: "Shift + Backspace", description: "Delete the selected clips and close the gap" },
      { keys: "Ctrl or Cmd + Z", description: "Undo" },
      { keys: "Shift + Ctrl or Cmd + Z", description: "Redo" },
      { keys: "T", description: "Add a title at the playhead" },
    ],
  },
  {
    title: "Timeline",
    items: [
      { keys: "S", description: "Turn snapping on or off" },
      { keys: "= / -", description: "Zoom in or out" },
      { keys: "Ctrl or Cmd + mouse wheel", description: "Zoom around the pointer" },
      { keys: "Alt + Left arrow / Right arrow", description: "Select the previous or next clip" },
      { keys: "Escape", description: "Clear the selection" },
    ],
  },
  {
    title: "On a focused clip",
    items: [
      { keys: "Enter", description: "Select the clip" },
      { keys: "Shift + Enter", description: "Add the clip to the selection" },
      {
        keys: "Left arrow / Right arrow",
        description: "Nudge the selected clips by a tenth of a second",
      },
      { keys: "Shift + Left arrow / Right arrow", description: "Nudge by one second" },
      { keys: "[ / ]", description: "Trim the start or the end to the playhead" },
    ],
  },
  {
    title: "Help",
    items: [{ keys: "?", description: "Show these shortcuts" }],
  },
];

const EDITABLE_TAGS: ReadonlySet<string> = new Set(["INPUT", "TEXTAREA", "SELECT"]);

export const isEditableTarget = (target: EventTarget | null): boolean => {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  if (EDITABLE_TAGS.has(target.tagName) || target.isContentEditable) {
    return true;
  }
  return target.closest("[role='dialog'], [role='alertdialog'], [data-shortcuts='off']") !== null;
};

const ACTIVATABLE_SELECTOR =
  "button, a[href], summary, [role='button'], [role='switch'], [role='checkbox'], [role='radio'], [role='slider'], [role='menuitem'], [role='tab'], [role='separator']";

export const activatesTarget = (target: EventTarget | null): boolean =>
  target instanceof HTMLElement && target.closest(ACTIVATABLE_SELECTOR) !== null;

export const shortcutFor = (event: ShortcutKeyEvent): ShortcutAction | null => {
  const command = event.ctrlKey || event.metaKey;
  const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
  if (command) {
    if (key === "z") {
      return event.shiftKey ? "redo" : "undo";
    }
    if (key === "k") {
      return "split";
    }
    return null;
  }
  if (event.altKey) {
    if (key === "ArrowLeft") {
      return "previous-clip";
    }
    if (key === "ArrowRight") {
      return "next-clip";
    }
    return null;
  }
  switch (key) {
    case " ":
      return "toggle-play";
    case "j":
      return "shuttle-back";
    case "k":
      return "shuttle-stop";
    case "l":
      return "shuttle-forward";
    case "ArrowLeft":
      return event.shiftKey ? "second-back" : "frame-back";
    case "ArrowRight":
      return event.shiftKey ? "second-forward" : "frame-forward";
    case "Home":
      return "go-start";
    case "End":
      return "go-end";
    case "Backspace":
    case "Delete":
      return event.shiftKey ? "ripple-delete" : "delete";
    case "s":
      return "toggle-snap";
    case "=":
    case "+":
      return "zoom-in";
    case "-":
      return "zoom-out";
    case "Escape":
      return "clear-selection";
    case "t":
      return "add-title";
    case "?":
      return "help";
    default:
      return null;
  }
};

export const nextShuttle = (current: number, direction: 1 | -1): number => {
  const speeds = [1, 2, 4];
  if (Math.sign(current) !== direction) {
    return direction;
  }
  const index = speeds.indexOf(Math.abs(current));
  const next = speeds[Math.min(speeds.length - 1, index + 1)] ?? 1;
  return next * direction;
};
