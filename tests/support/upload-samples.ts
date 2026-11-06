import { Buffer } from "node:buffer";
import { crc32, deflateSync, gzipSync } from "node:zlib";

import type { UploadPart } from "./auth.js";

export const PNG_TYPE = "image/png";
export const JPEG_TYPE = "image/jpeg";
export const SVG_TYPE = "image/svg+xml";
export const GIF_TYPE = "image/gif";
export const HTML_TYPE = "text/html";
export const OCTET_TYPE = "application/octet-stream";

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const JPEG_START = Buffer.from([0xff, 0xd8, 0xff, 0xe0]);
const GIF_HEADER = Buffer.from("GIF89a", "latin1");
const BIT_DEPTH = 8;
const RGBA_COLOUR_TYPE = 6;
const BYTES_PER_PIXEL = 4;
const NO_FILTER = 0;
const EICAR_FRAGMENTS = [
  "X5O!P%@AP[4\\PZX54",
  "(P^)7CC)7}$",
  "EICAR-STANDARD-",
  "ANTIVIRUS-",
  "TEST-FILE!$H+H*",
];

export type Rgba = readonly [number, number, number, number];

export interface PngOptions {
  width: number;
  height: number;
  stripes?: readonly Rgba[];
  comment?: string;
  animated?: boolean;
}

export const NAVY: Rgba = [0x0b, 0x1d, 0x3a, 0xff];
export const AMBER: Rgba = [0xff, 0xb0, 0x00, 0xff];
export const SKY: Rgba = [0x7f, 0xa7, 0xe0, 0xff];

export function eicarBytes(): Buffer {
  return Buffer.from(EICAR_FRAGMENTS.join(""), "latin1");
}

function pngChunk(type: string, data: Buffer): Buffer {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length, 0);
  const body = Buffer.concat([Buffer.from(type, "latin1"), data]);
  const checksum = Buffer.alloc(4);
  checksum.writeUInt32BE(crc32(body), 0);
  return Buffer.concat([length, body, checksum]);
}

function headerChunk(width: number, height: number): Buffer {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.writeUInt8(BIT_DEPTH, 8);
  header.writeUInt8(RGBA_COLOUR_TYPE, 9);
  return pngChunk("IHDR", header);
}

function animationChunk(): Buffer {
  const control = Buffer.alloc(8);
  control.writeUInt32BE(1, 0);
  return pngChunk("acTL", control);
}

function pixelRows(width: number, height: number, stripes: readonly Rgba[]): Buffer {
  const rows: Buffer[] = [];
  for (let y = 0; y < height; y += 1) {
    const colour = stripes[Math.floor((y * stripes.length) / height)] ?? NAVY;
    const row = Buffer.alloc(1 + width * BYTES_PER_PIXEL);
    row.writeUInt8(NO_FILTER, 0);
    for (let x = 0; x < width; x += 1) row.set(colour, 1 + x * BYTES_PER_PIXEL);
    rows.push(row);
  }
  return Buffer.concat(rows);
}

export function pngBytes(options: PngOptions): Buffer {
  const chunks = [headerChunk(options.width, options.height)];
  if (options.animated === true) chunks.push(animationChunk());
  if (options.comment !== undefined) {
    chunks.push(pngChunk("tEXt", Buffer.from(`Comment\0${options.comment}`, "latin1")));
  }
  chunks.push(
    pngChunk(
      "IDAT",
      deflateSync(pixelRows(options.width, options.height, options.stripes ?? [NAVY])),
    ),
  );
  chunks.push(pngChunk("IEND", Buffer.alloc(0)));
  return Buffer.concat([PNG_SIGNATURE, ...chunks]);
}

export function logoPng(): Buffer {
  return pngBytes({ width: 256, height: 128, stripes: [NAVY, AMBER, SKY] });
}

export function scenePng(comment?: string): Buffer {
  return pngBytes({
    width: 320,
    height: 180,
    stripes: [SKY, NAVY],
    ...(comment === undefined ? {} : { comment }),
  });
}

export function pngWithTrailer(trailer: Buffer): Buffer {
  return Buffer.concat([logoPng(), trailer]);
}

export function pngSignatureThen(body: Buffer): Buffer {
  return Buffer.concat([PNG_SIGNATURE, body]);
}

export function jpegHeaderThen(body: Buffer): Buffer {
  return Buffer.concat([JPEG_START, body]);
}

export function gifBytes(): Buffer {
  return Buffer.concat([GIF_HEADER, Buffer.alloc(32)]);
}

export function gzipped(data: Buffer): Buffer {
  return gzipSync(data);
}

export function svgDocument(inner: string, attributes = 'viewBox="0 0 64 64"'): string {
  return `<svg xmlns="http://www.w3.org/2000/svg" ${attributes}>${inner}</svg>`;
}

export const SAFE_SVG_SHAPES =
  '<rect x="4" y="4" width="56" height="56" rx="8" fill="#0B1D3A"/><circle cx="32" cy="32" r="14" fill="#FFB000"/>';

export function part(name: string, mimeType: string, buffer: Buffer): UploadPart {
  return { name, mimeType, buffer };
}

export function textBytes(text: string): Buffer {
  return Buffer.from(text, "utf8");
}
