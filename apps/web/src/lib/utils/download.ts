const REVOKE_DELAY_MS = 1000;

export const downloadBlob = (filename: string, blob: Blob): void => {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => {
    URL.revokeObjectURL(url);
  }, REVOKE_DELAY_MS);
};

export const downloadTextFile = (filename: string, content: string, mimeType: string): void => {
  downloadBlob(filename, new Blob([content], { type: mimeType }));
};
