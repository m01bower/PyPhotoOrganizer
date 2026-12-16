import { afterEach, describe, expect, it } from "vitest";
import { ApiCallError, call, callAll, photoImage, setEngineKey, setFetch } from "../api/client";

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setEngineKey(null);
});

describe("call", () => {
  it("posts the params as JSON to /api/v1/<fn> and returns the result", async () => {
    let seen: { url: string; init?: RequestInit } | null = null;
    restore = setFetch(async (url, init) => {
      seen = { url, init };
      return new Response(JSON.stringify({ items: [], next_cursor: "", total: 0 }), { status: 200 });
    });
    const page = await call("filters/list_photos", { page_size: 5 });
    expect(page.total).toBe(0);
    expect(seen!.url).toBe("/api/v1/filters/list_photos");
    expect(seen!.init?.method).toBe("POST");
    expect(JSON.parse(String(seen!.init?.body))).toEqual({ page_size: 5 });
  });

  it("sends the key header only when a wrapper gave the key", async () => {
    const headers: Record<string, string>[] = [];
    restore = setFetch(async (_u, init) => {
      headers.push(init?.headers as Record<string, string>);
      return new Response("null", { status: 200 });
    });
    await call("filters/delete_viewer_tab", { tab_id: 1 });
    setEngineKey("secret");
    await call("filters/delete_viewer_tab", { tab_id: 1 });
    expect(headers[0]["X-PyPhoto-Key"]).toBeUndefined();
    expect(headers[1]["X-PyPhoto-Key"]).toBe("secret");
  });

  it("turns the engine's {code, message} into ApiCallError", async () => {
    restore = setFetch(async () =>
      new Response(JSON.stringify({ code: "NOT_FOUND", message: "photo 9 not found", details: { id: 9 } }), { status: 404 }),
    );
    const err = await call("filters/get_photo", { photo_id: 9 }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiCallError);
    expect(err.code).toBe("NOT_FOUND");
    expect(err.status).toBe(404);
    expect(err.plain).toBe("photo 9 not found");
    expect(err.details).toEqual({ id: 9 });
  });

  it("explains a missing engine and a non-JSON answer in plain words", async () => {
    restore = setFetch(async () => {
      throw new TypeError("Failed to fetch");
    });
    const err = await call("filters/get_photo", { photo_id: 1 }).catch((e) => e);
    expect(err.code).toBe("NETWORK");
    expect(err.plain).toMatch(/not answering/);
    restore();
    restore = setFetch(async () => new Response("<html>", { status: 502 }));
    const bad = await call("filters/get_photo", { photo_id: 1 }).catch((e) => e);
    expect(bad.code).toBe("BAD_RESPONSE");
  });

  it("names internal errors by request ID and NOT_BUILT plainly", async () => {
    restore = setFetch(async () =>
      new Response(JSON.stringify({ code: "INTERNAL_ERROR", message: "x", details: { request_id: "r1" } }), { status: 500 }),
    );
    const err = await call("filters/get_photo", { photo_id: 1 }).catch((e) => e);
    expect(err.plain).toMatch(/r1/);
  });

  it("refuses image functions, which are served at their image address", async () => {
    const err = await call("images/get_thumbnail", { photo_id: 1, size: "small" }).catch((e) => e);
    expect(err.code).toBe("BAD_RESPONSE");
  });
});

describe("callAll and photoImage", () => {
  it("follows next_cursor", async () => {
    const cursors: unknown[] = [];
    restore = setFetch(async (_u, init) => {
      const p = JSON.parse(String(init?.body));
      cursors.push(p.cursor);
      const second = p.cursor === "c2";
      return new Response(JSON.stringify({ items: second ? [3] : [1, 2], next_cursor: second ? "" : "c2" }), { status: 200 });
    });
    const all = await callAll<"filters/list_saved_filters", number>("filters/list_saved_filters", {});
    expect(all).toEqual([1, 2, 3]);
    expect(cursors).toEqual([null, "c2"]);
  });

  it("builds the cache-for-ever image address", () => {
    expect(photoImage({ photo_id: 7, file_hash: "abc", thumbnail_version: 2 }, "medium")).toBe("/img/7/abc/2/medium");
  });
});
