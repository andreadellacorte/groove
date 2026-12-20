// Fakes for the relay's tests: an in-memory store with conditional writes, and a GitHub that keeps a forum in memory.
import { generateKeyPairSync } from "node:crypto";
import type { Deps, KV } from "../relay/router.mts";

export class MemoryKV implements KV {
  data = new Map<string, { value: unknown; etag: string }>();
  n = 0;
  async get(key: string): Promise<{ value: any; etag?: string } | null> {
    const r = this.data.get(key);
    return r ? { value: structuredClone(r.value), etag: r.etag } : null;
  }
  async set(key: string, value: unknown, cond?: { onlyIfNew: true } | { onlyIfMatch: string }): Promise<boolean> {
    const cur = this.data.get(key);
    if (cond && "onlyIfNew" in cond && cur) {
      return false;
    }
    if (cond && "onlyIfMatch" in cond && (!cur || cur.etag !== cond.onlyIfMatch)) {
      return false;
    }
    this.n += 1;
    this.data.set(key, { value: structuredClone(value), etag: "e" + String(this.n) });
    return true;
  }
  async delete(key: string): Promise<void> {
    this.data.delete(key);
  }
  keys(prefix: string): string[] {
    return [...this.data.keys()].filter((k) => k.startsWith(prefix));
  }
}

type Disc = { id: string; number: number; title: string; body: string; url: string; category: string; author: string; bot: boolean; upvotes: number };
type Comment = { id: string; discussion: number; body: string; url: string; author: string; bot: boolean };

export const USERS: Record<string, { id: number; login: string; created_at: string; type: string }> = {
  "tok-ada": { id: 101, login: "ada", created_at: "2019-01-01T00:00:00Z", type: "User" },
  "tok-bob": { id: 202, login: "bob", created_at: "2020-06-01T00:00:00Z", type: "User" },
  "tok-new": { id: 303, login: "newbie", created_at: "2026-12-10T00:00:00Z", type: "User" },
};

/** A GitHub that answers the relay's REST and GraphQL calls from memory, and records every call. */
export class FakeGitHub {
  discussions: Disc[] = [];
  comments: Comment[] = [];
  calls: Array<{ url: string; query?: string; variables?: Record<string, unknown>; auth: string }> = [];
  categories = [
    { id: "C1", name: "General" }, { id: "C2", name: "Ideas" }, { id: "C3", name: "Wonderings" },
  ];
  n = 0;

  constructor() {
    this.discussions.push({ id: "D_human", number: 1, title: "Hello from a person", body: "Hi all.",
      url: "https://github.com/o/groovehub/discussions/1", category: "General", author: "carol", bot: false, upvotes: 2 });
    this.n = 1;
  }

  fetch = async (input: string, init?: RequestInit): Promise<Response> => {
    const auth = new Headers(init?.headers).get("authorization") || "";
    const ok = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (input.endsWith("/user")) {
      this.calls.push({ url: input, auth });
      const u = USERS[auth.replace("Bearer ", "")];
      return u ? ok(u) : ok({ message: "Bad credentials" }, 401);
    }
    if (input.includes("/access_tokens")) {
      this.calls.push({ url: input, auth });
      return ok({ token: "inst-token", expires_at: new Date(Date.now() + 3_600_000).toISOString() }, 201);
    }
    if (input.endsWith("/graphql")) {
      const { query, variables } = JSON.parse(String(init?.body)) as { query: string; variables: Record<string, any> };
      this.calls.push({ url: input, query, variables, auth });
      const data = this.graphql(query, variables) as { repository?: Record<string, unknown> } | null;
      // like GitHub: a discussion number that isn't there is null in the data, with a NOT_FOUND error beside it
      const missing = [...query.matchAll(/d(\d+): discussion\(number: (\d+)\)/g)].filter((m) => data?.repository?.["d" + m[1]] === null);
      return ok(missing.length ? { data, errors: missing.map((m) => ({ type: "NOT_FOUND", message: "Could not resolve to a Discussion with the number of " + m[2] + "." })) } : { data });
    }
    return ok({ message: "not found" }, 404);
  };

  node(id: string): { __typename: string; id: string; body: string; title?: string; url: string } | null {
    const d = this.discussions.find((x) => x.id === id);
    if (d) {
      return { __typename: "Discussion", id: d.id, body: d.body, title: d.title, url: d.url };
    }
    const c = this.comments.find((x) => x.id === id);
    return c ? { __typename: "DiscussionComment", id: c.id, body: c.body, url: c.url } : null;
  }

  graphql(q: string, v: Record<string, any>): unknown {
    if (q.includes("createDiscussion")) {
      this.n += 1;
      const d = { id: "D" + String(this.n), number: this.n, title: v.title, body: v.body, url: "https://github.com/o/groovehub/discussions/" + String(this.n),
        category: this.categories.find((c) => c.id === v.cat)?.name || "", author: "groovehub", bot: true, upvotes: 0 };
      this.discussions.push(d);
      return { createDiscussion: { discussion: { id: d.id, number: d.number, url: d.url } } };
    }
    if (q.includes("addDiscussionComment")) {
      const d = this.discussions.find((x) => x.id === v.id)!;
      this.n += 1;
      const c = { id: "DC" + String(this.n), discussion: d.number, body: v.body, url: d.url + "#c" + String(this.n), author: "groovehub", bot: true };
      this.comments.push(c);
      return { addDiscussionComment: { comment: { id: c.id, url: c.url } } };
    }
    if (q.includes("updateDiscussionComment")) {
      const c = this.comments.find((x) => x.id === v.id)!;
      c.body = v.body;
      return { updateDiscussionComment: { comment: { url: c.url } } };
    }
    if (q.includes("updateDiscussion")) {
      const d = this.discussions.find((x) => x.id === v.id)!;
      d.body = v.body;
      if (v.title) {
        d.title = v.title;
      }
      return { updateDiscussion: { discussion: { url: d.url } } };
    }
    if (q.includes("deleteDiscussionComment")) {
      this.comments = this.comments.filter((x) => x.id !== v.id);
      return { deleteDiscussionComment: { comment: { id: v.id } } };
    }
    if (q.includes("deleteDiscussion")) {
      this.discussions = this.discussions.filter((x) => x.id !== v.id);
      return { deleteDiscussion: { discussion: { id: v.id } } };
    }
    if (q.includes("addUpvote")) {
      const d = this.discussions.find((x) => x.id === v.id);
      if (d) {
        d.upvotes += 1;
      }
      return { addUpvote: { subject: { id: v.id } } };
    }
    if (q.includes("node(id")) {
      return { node: this.node(v.id) };
    }
    if (q.includes("discussionCategories")) {
      return { repository: { id: "R1", discussionCategories: { nodes: this.categories } } };
    }
    if (q.includes("discussion(number: $number)")) {
      const d = this.discussions.find((x) => x.number === v.number);
      return { repository: { discussion: d ? { id: d.id, number: d.number, title: d.title, url: d.url } : null } };
    }
    if (q.includes("discussions(first")) {
      return { repository: { discussions: { nodes: this.discussions.slice().reverse().slice(0, v.first).map((d) => ({
        id: d.id, number: d.number, title: d.title, url: d.url, createdAt: "2026-12-19T10:00:00Z", updatedAt: "2026-12-19T11:00:00Z",
        upvoteCount: d.upvotes, body: d.body, answer: null, author: { __typename: d.bot ? "Bot" : "User", login: d.author },
        category: { name: d.category }, comments: { totalCount: this.comments.filter((c) => c.discussion === d.number).length },
      })) } } };
    }
    const repo: Record<string, unknown> = {};
    for (const m of q.matchAll(/d(\d+): discussion\(number: (\d+)\)/g)) {
      const d = this.discussions.find((x) => x.number === Number(m[2]));
      repo["d" + m[1]] = d ? { number: d.number, title: d.title, comments: { nodes: this.comments.filter((c) => c.discussion === d.number).map((c) => ({
        id: c.id, url: c.url, createdAt: "2026-12-19T12:00:00Z", body: c.body, author: { __typename: c.bot ? "Bot" : "User", login: c.author },
      })) } } : null;
    }
    return { repository: repo };
  }
}

const KEYPAIR = generateKeyPairSync("rsa", { modulusLength: 2048 });
export const PUBLIC_KEY = KEYPAIR.publicKey;

export function env(extra: Record<string, string> = {}): Record<string, string> {
  return {
    GITHUB_APP_ID: "12345",
    GITHUB_APP_PRIVATE_KEY: KEYPAIR.privateKey.export({ type: "pkcs1", format: "pem" }).toString(),
    GITHUB_APP_INSTALLATION_ID: "777",
    GITHUB_APP_CLIENT_ID: "Iv1.client",
    PSEUDONYM_KEY: "pseudonym-key-for-tests",
    SIGNING_KEY: "signing-key-for-tests",
    ADMIN_KEY: "admin-key-for-tests",
    HUB_REPO: "o/groovehub",
    ...extra,
  };
}

export function deps(gh: FakeGitHub, kv: MemoryKV, extra: Record<string, string> = {}, now = new Date("2026-12-19T12:00:00Z")): Deps {
  return { env: env(extra), kv, fetch: gh.fetch, now: () => now, cache: {} };
}
