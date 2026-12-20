/**
 * The typed client over the engine's web layer (v2/api): POST /api/v1/<module>/<function>.
 *
 * Every call is typed from the generated types.ts (never hand-edit that file; regenerate it with
 * `python -m api.typescript`). A failed call throws ApiCallError holding the engine's
 * {code, message, details}; a network failure becomes code "NETWORK" so screens can explain it
 * in plain words instead of breaking.
 *
 * The key: in a browser the engine's launch address set it as a cookie, sent with every same-origin
 * request. A wrapper (Electron, tests) can give it with setEngineKey and it goes in the key header.
 */
import {
  API_BASE,
  BINARY_RESULTS,
  KEY_HEADER,
  imagePath,
  type ApiError,
  type ApiKey,
  type ApiParams,
  type ApiResult,
  type ImageSize,
  type PhotoSummary,
} from "./types";
import { changedBy, noteCall } from "../state/changes";
import { startChange } from "../state/pending";

export type ClientErrorCode = ApiError["code"] | "NETWORK" | "BAD_RESPONSE";

export class ApiCallError extends Error {
  readonly code: ClientErrorCode;
  readonly status: number;
  readonly details: Record<string, unknown>;
  readonly fn: string;

  constructor(fn: string, status: number, code: ClientErrorCode, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiCallError";
    this.fn = fn;
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** The words to show the operator: the engine's message, or a plain explanation. */
  get plain(): string {
    switch (this.code) {
      case "NETWORK":
        return "The photo engine is not answering. Is it still running?";
      case "NOT_BUILT":
        return "This part of the app is not built yet.";
      case "INTERNAL_ERROR":
        return `The engine hit a problem; the details are in its log (request ${String(this.details.request_id ?? "?")}).`;
      case "PERMISSION_DENIED":
        return this.message || "The engine refused the request.";
      default:
        return this.message || "That did not work.";
    }
  }
}

let engineKey: string | null = null;
/** Give the engine's key directly (a wrapper that read the engine's ready line). */
export function setEngineKey(key: string | null): void {
  engineKey = key;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;
let fetchImpl: FetchLike = (input, init) => fetch(input, init);
/** For tests: replace fetch. Returns a function that puts the old one back. */
export function setFetch(fn: FetchLike): () => void {
  const old = fetchImpl;
  fetchImpl = fn;
  return () => {
    fetchImpl = old;
  };
}

function isApiError(body: unknown): body is ApiError {
  return typeof body === "object" && body !== null && "code" in body && "message" in body;
}

/** Call one contract function. Params are the function's arguments as one JSON object. */
export async function call<K extends ApiKey>(fn: K, params: ApiParams<K>, signal?: AbortSignal): Promise<ApiResult<K>> {
  if ((BINARY_RESULTS as readonly string[]).includes(fn)) {
    throw new ApiCallError(fn, 0, "BAD_RESPONSE", `${fn} answers with image bytes; use its image address`);
  }
  const headers: Record<string, string> = { "Content-Type": "application/json", Accept: "application/json" };
  if (engineKey) headers[KEY_HEADER] = engineKey;
  const ended = changedBy(fn).length ? startChange() : () => undefined;
  try {
    return await send(fn, params, headers, signal);
  } finally {
    ended(); // Undo waits for a change being saved (state/pending.ts)
  }
}

async function send<K extends ApiKey>(fn: K, params: ApiParams<K>, headers: Record<string, string>, signal?: AbortSignal): Promise<ApiResult<K>> {
  let response: Response;
  try {
    response = await fetchImpl(`${API_BASE}/${fn}`, {
      method: "POST",
      headers,
      body: JSON.stringify(params ?? {}),
      credentials: "same-origin",
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiCallError(fn, 0, "NETWORK", e instanceof Error ? e.message : String(e));
  }
  let body: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      throw new ApiCallError(fn, response.status, "BAD_RESPONSE", `the engine answered ${response.status} with something that is not JSON`);
    }
  }
  if (!response.ok) {
    if (isApiError(body)) {
      throw new ApiCallError(fn, response.status, body.code, body.message, body.details ?? {});
    }
    throw new ApiCallError(fn, response.status, "BAD_RESPONSE", `the engine answered ${response.status}`);
  }
  noteCall(fn, body); // every screen that shows what this call changed reads it again (state/changes.ts)
  return body as ApiResult<K>;
}

/** Every item of a paged list, following next_cursor (stops at `limit` items). */
export async function callAll<K extends ApiKey, T>(
  fn: K,
  params: ApiParams<K>,
  limit = 5000,
): Promise<T[]> {
  const out: T[] = [];
  let cursor: string | null = null;
  for (;;) {
    const page = (await call(fn, { ...(params as object), cursor } as ApiParams<K>)) as unknown as {
      items: T[];
      next_cursor: string;
    };
    out.push(...page.items);
    if (!page.next_cursor || out.length >= limit) return out;
    cursor = page.next_cursor;
  }
}

/** The cache-for-ever address of a photo's thumbnail or image. */
export function photoImage(photo: Pick<PhotoSummary, "photo_id" | "file_hash" | "thumbnail_version">, size: ImageSize): string {
  return imagePath(photo.photo_id, photo.file_hash, photo.thumbnail_version, size);
}
