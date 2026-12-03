import { describe, expect, it } from "vitest";
import fc from "fast-check";
import { loadPublicConfig } from "@/lib/config";

describe("loadPublicConfig", () => {
  it("falls back to the default API URL when unset or blank", () => {
    expect(loadPublicConfig({}).apiBaseUrl).toBe("http://localhost:8000");
    expect(loadPublicConfig({ NEXT_PUBLIC_API_BASE_URL: "  " }).apiBaseUrl).toBe(
      "http://localhost:8000",
    );
  });

  it("strips trailing slashes from any configured URL", () => {
    fc.assert(
      fc.property(fc.webUrl(), fc.integer({ min: 0, max: 3 }), (url, n) => {
        const base = url.replace(/\/+$/, "");
        const result = loadPublicConfig({
          NEXT_PUBLIC_API_BASE_URL: base + "/".repeat(n),
        }).apiBaseUrl;
        expect(result).toBe(base);
      }),
    );
  });
});
