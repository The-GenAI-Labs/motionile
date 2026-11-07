export const TURNSTILE_ORIGIN = "https://challenges.cloudflare.com";
export const RAZORPAY_CHECKOUT_ORIGIN = "https://checkout.razorpay.com";
export const RAZORPAY_API_ORIGIN = "https://api.razorpay.com";
export const STOCK_PREVIEW_ORIGINS = [
  "https://cdn.pixabay.com",
  "https://images.pexels.com",
] as const;

export interface SecurityHeaderOptions {
  isDevelopment: boolean;
  siteUrl: string;
  apiUrl: string;
  cdnUrl?: string | undefined;
  mediaOrigin?: string | undefined;
  errorTrackingDsn?: string | undefined;
  analyticsScriptUrl?: string | undefined;
  noIndex?: boolean | undefined;
  scriptNonce?: string | undefined;
  stockPreviews?: boolean | undefined;
}

const SCRIPT_NONCE_PATTERN = /^[A-Za-z0-9+/]{22,}={0,2}$/;

export const inlineScriptSource = (scriptNonce: string | undefined): string => {
  if (scriptNonce === undefined) {
    return "'unsafe-inline'";
  }
  if (!SCRIPT_NONCE_PATTERN.test(scriptNonce)) {
    throw new Error("the script nonce must be base64 with at least 128 bits");
  }
  return `'nonce-${scriptNonce}'`;
};

export interface HeaderRule {
  source: string;
  headers: SecurityHeader[];
}

export interface SecurityHeader {
  key: string;
  value: string;
}

type CspDirectives = Record<string, readonly string[]>;

const originOf = (url: string): string => new URL(url).origin;

const unique = (values: readonly string[]): string[] => [...new Set(values)];

const optionalOrigin = (url: string | undefined): string[] => (url ? [originOf(url)] : []);

const shouldUpgradeInsecureRequests = (options: SecurityHeaderOptions): boolean =>
  !options.isDevelopment && new URL(options.siteUrl).protocol === "https:";

export const buildCspDirectives = (options: SecurityHeaderOptions): CspDirectives => {
  const mediaOrigins = unique([
    ...optionalOrigin(options.cdnUrl),
    ...optionalOrigin(options.mediaOrigin),
  ]);
  const developmentScriptSources = options.isDevelopment ? ["'unsafe-eval'"] : [];
  const analyticsOrigins = optionalOrigin(options.analyticsScriptUrl);
  const errorTrackingOrigins = optionalOrigin(options.errorTrackingDsn);
  const directives: CspDirectives = {
    "default-src": ["'self'"],
    "script-src": unique([
      "'self'",
      inlineScriptSource(options.scriptNonce),
      ...developmentScriptSources,
      TURNSTILE_ORIGIN,
      RAZORPAY_CHECKOUT_ORIGIN,
      ...analyticsOrigins,
    ]),
    "style-src": ["'self'", "'unsafe-inline'"],
    "img-src": [
      "'self'",
      "data:",
      ...mediaOrigins,
      ...(options.stockPreviews === true ? STOCK_PREVIEW_ORIGINS : []),
    ],
    "media-src": ["'self'", "blob:", ...mediaOrigins],
    "font-src": ["'self'"],
    "connect-src": unique([
      "'self'",
      originOf(options.apiUrl),
      RAZORPAY_API_ORIGIN,
      ...errorTrackingOrigins,
      ...analyticsOrigins,
    ]),
    "frame-src": [TURNSTILE_ORIGIN, RAZORPAY_API_ORIGIN, RAZORPAY_CHECKOUT_ORIGIN],
    "frame-ancestors": ["'none'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
  };
  if (shouldUpgradeInsecureRequests(options)) {
    return { ...directives, "upgrade-insecure-requests": [] };
  }
  return directives;
};

export const serializeCsp = (directives: CspDirectives): string =>
  Object.entries(directives)
    .map(([name, sources]) => [name, ...sources].join(" "))
    .join("; ");

export const buildContentSecurityPolicy = (options: SecurityHeaderOptions): string =>
  serializeCsp(buildCspDirectives(options));

export type MicrophoneScope = "none" | "self";

const MICROPHONE_DIRECTIVES = {
  none: "microphone=()",
  self: "microphone=(self)",
} as const satisfies Record<MicrophoneScope, string>;

export const buildPermissionsPolicy = (microphone: MicrophoneScope): string =>
  [
    "accelerometer=()",
    "camera=()",
    "geolocation=()",
    "gyroscope=()",
    "magnetometer=()",
    MICROPHONE_DIRECTIVES[microphone],
    `payment=(self "${RAZORPAY_CHECKOUT_ORIGIN}" "${RAZORPAY_API_ORIGIN}")`,
    "usb=()",
    "browsing-topics=()",
  ].join(", ");

export const PERMISSIONS_POLICY = buildPermissionsPolicy("none");

export const VOICES_PERMISSIONS_POLICY = buildPermissionsPolicy("self");

export const ALL_ROUTES_SOURCE = "/:path*";

export const VOICES_ROUTE_SOURCE = "/settings/voices/:path*";

export const STRICT_TRANSPORT_SECURITY = "max-age=63072000; includeSubDomains; preload";

export const NO_INDEX_ROBOTS_TAG = "noindex, nofollow";

export const buildSecurityHeaders = (options: SecurityHeaderOptions): SecurityHeader[] => {
  const headers: SecurityHeader[] = [
    { key: "Content-Security-Policy", value: buildContentSecurityPolicy(options) },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Permissions-Policy", value: PERMISSIONS_POLICY },
    ...(options.noIndex === true ? [{ key: "X-Robots-Tag", value: NO_INDEX_ROBOTS_TAG }] : []),
  ];
  if (options.isDevelopment) {
    return headers;
  }
  return [...headers, { key: "Strict-Transport-Security", value: STRICT_TRANSPORT_SECURITY }];
};

export const buildHeaderRules = (options: SecurityHeaderOptions): HeaderRule[] => [
  { source: ALL_ROUTES_SOURCE, headers: buildSecurityHeaders(options) },
  {
    source: VOICES_ROUTE_SOURCE,
    headers: [{ key: "Permissions-Policy", value: VOICES_PERMISSIONS_POLICY }],
  },
];
