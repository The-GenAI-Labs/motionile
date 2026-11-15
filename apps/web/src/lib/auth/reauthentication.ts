export const REAUTHENTICATION_REQUIRED = "reauthentication_required";

type ReauthenticationHandler = () => Promise<boolean>;

let handler: ReauthenticationHandler | null = null;
let pending: Promise<boolean> | null = null;

export const registerReauthenticationHandler = (next: ReauthenticationHandler): (() => void) => {
  handler = next;
  return () => {
    if (handler === next) handler = null;
  };
};

export const requestReauthentication = (): Promise<boolean> => {
  if (pending) return pending;
  if (!handler) return Promise.resolve(false);
  const settled = handler()
    .catch(() => false)
    .finally(() => {
      pending = null;
    });
  pending = settled;
  return settled;
};
