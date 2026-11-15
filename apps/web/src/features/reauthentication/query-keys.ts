export const reauthenticationKeys = {
  all: ["reauthentication"] as const,
  status: () => [...reauthenticationKeys.all, "status"] as const,
  confirm: () => [...reauthenticationKeys.all, "confirm"] as const,
  code: () => [...reauthenticationKeys.all, "code"] as const,
};
