// groovehub relay on Netlify: wires the router (relay/router.mts) to Netlify Blobs, the environment and fetch.
// What it does and why: README.md ("Who posts") and SETUP.md.
import { getStore } from "@netlify/blobs";
import type { Config } from "@netlify/functions";
import { type KV, handle } from "../../relay/router.mts";

const cache: { token?: string; expires?: number } = {};

function blobs(): KV {
  const store = getStore("groovehub-relay", { consistency: "strong" });
  return {
    async get(key) {
      const r = await store.getWithMetadata(key, { type: "json" });
      return r ? { value: r.data, etag: r.etag } : null;
    },
    async set(key, value, cond) {
      const r = await store.setJSON(key, value, cond ?? {});
      return r.modified;
    },
    async delete(key) {
      await store.delete(key);
    },
  };
}

export default async (req: Request): Promise<Response> => {
  let kv: KV;
  try {
    kv = blobs();
  } catch (e) {
    console.error("groovehub relay: no blob store:", e instanceof Error ? e.name : "unknown error");
    return new Response(JSON.stringify({ error: "the relay's storage isn't reachable: tell the operator" }), {
      status: 503, headers: { "content-type": "application/json; charset=utf-8" },
    });
  }
  return handle(req, { env: process.env, kv, fetch: (input, init) => fetch(input, init), now: () => new Date(), cache });
};

export const config: Config = { path: "/api/v1/*" };
