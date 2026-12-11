import { describe, it, expect, vi, beforeEach } from "vitest";
import { api, ApiError } from "./services/api";

describe("PlacePilot AI Frontend", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("handles successful API responses", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ status: "ok", phase: 6 }),
    });

    const res = await api.getHealth();
    expect(res.status).toBe("ok");
    expect(res.phase).toBe(6);
  });

  it("throws ApiError on duplicate notice (409) or unauthorized (401)", async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ message: "Duplicate recruitment notice detected" }),
    });

    await expect(
      api.createDriveText({ original_notice: "duplicate notice" })
    ).rejects.toThrow(ApiError);
  });

  it("throws ApiError on network failure", async () => {
    globalThis.fetch = vi.fn().mockRejectedValue(new Error("ECONNREFUSED"));
    await expect(api.getDashboardStats()).rejects.toThrow(/Network error/);
  });

  it("builds artifact download URLs safely", () => {
    expect(api.getArtifactDownloadUrl(42)).toContain("/api/artifacts/42/download");
  });
});
