import { http, HttpResponse } from "msw";

import {
  apiKey,
  CONFIRMATION_TOKEN,
  consentRequest,
  grant,
  publicSettings,
  REQUEST_ID,
} from "../../unit/phase12-fixtures";

export interface Phase12Recorder {
  requests: { method: string; path: string; body: unknown; headers: Headers }[];
}

const readBody = async (request: Request): Promise<unknown> => {
  const text = await request.text();
  return text === "" ? null : (JSON.parse(text) as unknown);
};

export const phase12Handlers = (origin: string, recorder: Phase12Recorder) => {
  const record = async (request: Request) => {
    recorder.requests.push({
      method: request.method,
      path: new URL(request.url).pathname,
      body: await readBody(request.clone()),
      headers: request.headers,
    });
  };
  return [
    http.get(`${origin}/v1/settings/public`, () => HttpResponse.json(publicSettings())),
    http.get(`${origin}/v1/integrations/grants`, () =>
      HttpResponse.json({ items: [grant()], nextCursor: null }),
    ),
    http.patch(`${origin}/v1/integrations/grants/:grantId`, async ({ request }) => {
      await record(request);
      const body = (await request.json()) as { dailyCreditLimit: number };
      return HttpResponse.json(grant({ dailyCreditLimit: body.dailyCreditLimit }));
    }),
    http.delete(`${origin}/v1/integrations/grants/:grantId`, async ({ request }) => {
      await record(request);
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${origin}/v1/integrations/api-keys`, () =>
      HttpResponse.json({ items: [], nextCursor: null }),
    ),
    http.post(`${origin}/v1/integrations/api-keys`, async ({ request }) => {
      await record(request);
      const body = (await request.json()) as { name: string; scopes: string[] };
      return HttpResponse.json(
        { apiKey: apiKey({ name: body.name, scopes: body.scopes }), key: "mtl_example_key" },
        { status: 201 },
      );
    }),
    http.delete(`${origin}/v1/integrations/api-keys/:keyId`, async ({ request }) => {
      await record(request);
      return new HttpResponse(null, { status: 204 });
    }),
    http.get(`${origin}/v1/oauth/requests/${REQUEST_ID}`, () =>
      HttpResponse.json(consentRequest()),
    ),
    http.post(`${origin}/v1/oauth/requests/${REQUEST_ID}/approve`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({
        redirectUrl: "http://127.0.0.1/callback?code=code-1&state=state-1&iss=https%3A%2F%2Fapi",
      });
    }),
    http.post(`${origin}/v1/oauth/requests/${REQUEST_ID}/deny`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({
        redirectUrl: "http://127.0.0.1/callback?error=access_denied&state=state-1",
      });
    }),
    http.get(`${origin}/v1/mcp-confirmations/${CONFIRMATION_TOKEN}`, () =>
      HttpResponse.json({
        tool: "add_memory",
        title: "Remember this",
        message: "Prefers short videos with worked examples.",
        clientName: "ChatGPT",
        expiresAt: "2026-11-05T10:30:00Z",
      }),
    ),
    http.post(`${origin}/v1/mcp-confirmations/${CONFIRMATION_TOKEN}`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({
        tool: "add_memory",
        status: "done",
        message: "Saved the memory.",
        result: { memoryId: "0199aabb-1111-7111-8111-0000000000ff" },
      });
    }),
    http.post(`${origin}/v1/reports`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({ status: "received" }, { status: 202 });
    }),
    http.post(`${origin}/v1/contact`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({ status: "received" }, { status: 202 });
    }),
  ];
};
