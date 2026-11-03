export const copyText = async (value: string): Promise<boolean> => {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    return false;
  }
};

const PROBE_NAME = "video.mp4";
const PROBE_TYPE = "video/mp4";

export const canShareVideoFiles = (): boolean => {
  if (typeof navigator === "undefined" || typeof navigator.canShare !== "function") {
    return false;
  }
  try {
    return navigator.canShare({ files: [new File([], PROBE_NAME, { type: PROBE_TYPE })] });
  } catch {
    return false;
  }
};

export type ShareOutcome = "shared" | "cancelled" | "unavailable";

export const shareVideoFile = async (
  file: File,
  data: { title: string; text: string },
): Promise<ShareOutcome> => {
  if (!navigator.canShare({ files: [file] })) {
    return "unavailable";
  }
  try {
    await navigator.share({ files: [file], title: data.title, text: data.text });
    return "shared";
  } catch (error) {
    return error instanceof DOMException && error.name === "AbortError"
      ? "cancelled"
      : "unavailable";
  }
};
