import { Buffer } from "node:buffer";
import { once } from "node:events";
import { type IncomingMessage, request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";

import { ALLOWED_ORIGIN } from "../security/api/support.js";
import type { AuthApi } from "./auth.js";

const CHUNK_BYTES = 64 * 1024;
const STATUS_UNKNOWN = 0;

export interface RawResponse {
  status: number;
  contentType: string;
  body: string;
}

export interface Multipart {
  contentType: string;
  head: Buffer;
  tail: Buffer;
}

export function multipartFrame(
  boundary: string,
  fieldName: string,
  fileName: string,
  mimeType: string,
): Multipart {
  const head = Buffer.from(
    `--${boundary}\r\nContent-Disposition: form-data; name="${fieldName}"; filename="${fileName}"\r\n` +
      `Content-Type: ${mimeType}\r\n\r\n`,
  );
  return {
    contentType: `multipart/form-data; boundary=${boundary}`,
    head,
    tail: Buffer.from(`\r\n--${boundary}--\r\n`),
  };
}

export function formBody(
  boundary: string,
  file: { name: string; mimeType: string; buffer: Buffer },
  fields: Record<string, string>,
): Buffer {
  const frame = multipartFrame(boundary, "file", file.name, file.mimeType);
  const textFields = Object.entries(fields).map(([name, value]) =>
    Buffer.from(
      `--${boundary}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`,
    ),
  );
  return Buffer.concat([...textFields, frame.head, file.buffer, frame.tail]);
}

function headersFor(auth: AuthApi, contentType: string): Record<string, string> {
  return {
    Origin: ALLOWED_ORIGIN,
    "X-Forwarded-For": auth.ip,
    "X-CSRF-Token": auth.cookies.get("__Secure-mo_csrf") ?? "",
    Cookie: [...auth.cookies].map(([name, value]) => `${name}=${value}`).join("; "),
    "Content-Type": contentType,
  };
}

function collect(incoming: IncomingMessage): Promise<RawResponse> {
  return new Promise((resolve) => {
    const parts: Buffer[] = [];
    incoming.on("data", (chunk: Buffer) => parts.push(chunk));
    const finish = (): void => {
      resolve({
        status: incoming.statusCode ?? STATUS_UNKNOWN,
        contentType: incoming.headers["content-type"] ?? "",
        body: Buffer.concat(parts).toString("utf8"),
      });
    };
    incoming.on("end", finish);
    incoming.on("close", finish);
  });
}

export async function postRaw(
  auth: AuthApi,
  path: string,
  contentType: string,
  body: Buffer,
): Promise<RawResponse> {
  const url = new URL(path, auth.baseUrl);
  const send = url.protocol === "https:" ? httpsRequest : httpRequest;
  return new Promise<RawResponse>((resolve, reject) => {
    const outgoing = send(
      url,
      {
        method: "POST",
        agent: false,
        headers: { ...headersFor(auth, contentType), "Content-Length": String(body.length) },
      },
      (incoming) => void collect(incoming).then(resolve),
    );
    outgoing.on("error", reject);
    outgoing.end(body);
  });
}

export async function postChunked(
  auth: AuthApi,
  path: string,
  frame: Multipart,
  payloadBytes: number,
): Promise<RawResponse | "connection_closed"> {
  const url = new URL(path, auth.baseUrl);
  const send = url.protocol === "https:" ? httpsRequest : httpRequest;
  return new Promise<RawResponse | "connection_closed">((resolve) => {
    let answered = false;
    const outgoing = send(
      url,
      {
        method: "POST",
        agent: false,
        headers: { ...headersFor(auth, frame.contentType), "Transfer-Encoding": "chunked" },
      },
      (incoming) => {
        answered = true;
        void collect(incoming).then(resolve);
      },
    );
    outgoing.on("error", () => {
      if (!answered) resolve("connection_closed");
    });
    void writeChunks(outgoing, frame, payloadBytes);
  });
}

async function writeChunks(
  outgoing: ReturnType<typeof httpRequest>,
  frame: Multipart,
  payloadBytes: number,
): Promise<void> {
  const chunk = Buffer.alloc(CHUNK_BYTES, 0x61);
  const pieces = [frame.head];
  for (let sent = 0; sent < payloadBytes; sent += CHUNK_BYTES) {
    pieces.push(chunk.subarray(0, Math.min(CHUNK_BYTES, payloadBytes - sent)));
  }
  pieces.push(frame.tail);
  for (const piece of pieces) {
    if (outgoing.destroyed) return;
    if (!outgoing.write(piece)) await once(outgoing, "drain").catch(() => undefined);
  }
  if (!outgoing.destroyed) outgoing.end();
}
