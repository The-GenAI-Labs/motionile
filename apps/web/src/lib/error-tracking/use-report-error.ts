"use client";

import { useEffect } from "react";

import { captureClientError } from "./capture-client-error";

export const useReportError = (error: Error): void => {
  useEffect(() => {
    void captureClientError(error);
  }, [error]);
};
