import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { ApiError, buildQuery, createApiClient, type FetchLike } from "@/lib/api";

function fakeFetch(status: number, body: unknown, calls: { url: string; init?: RequestInit }[] = []): FetchLike {
  return async (url, init) => {
    calls.push({ url, init });
    return new Response(body === undefined ? "" : JSON.stringify(body), { status });
  };
}

describe("api client", () => {
  it("builds paths, methods and JSON bodies", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    const c = createApiClient("http://x", fakeFetch(200, { enabled: true }, calls));
    await c.setDemoMode(true);
    await c.listApprovals("pending");
    expect(calls[0].url).toBe("http://x/settings/demo-mode");
    expect(calls[0].init?.method).toBe("PUT");
    expect(calls[0].init?.body).toBe('{"enabled":true}');
    expect(calls[1].url).toBe("http://x/approvals?decision=pending");
  });

  it("raises ApiError carrying FastAPI detail", async () => {
    const c = createApiClient("http://x", fakeFetch(422, { detail: "Objective text is required." }));
    const err = await c.createObjective("").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.message).toBe("Objective text is required.");
  });

  it("keeps the body of a 409 stale-decision response", async () => {
    const c = createApiClient("http://x", fakeFetch(409, { detail: "decided", current: { id: "a" } }));
    const err = (await c.decideApproval("a", "approved").catch((e) => e)) as ApiError;
    expect((err.body as { current: { id: string } }).current.id).toBe("a");
  });

  it("buildQuery omits undefined/null values", () => {
    fc.assert(
      fc.property(fc.string({ minLength: 1 }), (v) => {
        expect(buildQuery({ a: v, b: undefined, c: null })).toBe(`?a=${new URLSearchParams({ a: v }).get("a") === v ? new URLSearchParams({ a: v }).toString().slice(2) : ""}`);
      }),
    );
    expect(buildQuery({})).toBe("");
  });
});
