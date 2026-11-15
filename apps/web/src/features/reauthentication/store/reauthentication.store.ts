import { create } from "zustand";

type Settle = (confirmed: boolean) => void;

interface ReauthenticationState {
  open: boolean;
  settle: Settle | null;
  begin: () => Promise<boolean>;
  finish: (confirmed: boolean) => void;
}

export const useReauthenticationStore = create<ReauthenticationState>((set, get) => ({
  open: false,
  settle: null,
  begin: () =>
    new Promise<boolean>((resolve) => {
      get().settle?.(false);
      set({ open: true, settle: resolve });
    }),
  finish: (confirmed) => {
    const { settle } = get();
    set({ open: false, settle: null });
    settle?.(confirmed);
  },
}));
