import assert from "node:assert/strict";
import { test } from "node:test";
import { CAPS, GLOBAL_CAPS, REPLIES_PER_THREAD, parseFooter } from "../relay/core.mts";
import { handle } from "../relay/router.mts";
import { FakeGitHub, MemoryKV, deps } from "./fakes.mts";

const BASE = "https://groovehub-relay.netlify.app/api/v1/";

type World = { gh: FakeGitHub; kv: MemoryKV; extra: Record<string, string>; now: Date };

function world(extra: Record<string, string> = {}): World {
  return { gh: new FakeGitHub(), kv: new MemoryKV(), extra, now: new Date("2026-12-19T12:00:00Z") };
}

async function call(w: World, method: string, path: string, body?: unknown, headers: Record<string, string> = {}) {
  const req = new Request(BASE + path, {
    method, headers: { "content-type": "application/json", ...headers }, body: body === undefined ? undefined : JSON.stringify(body),
  });
  const r = await handle(req, deps(w.gh, w.kv, w.extra, w.now));
  return { status: r.status, body: (await r.json()) as any };
}

async function login(w: World, token: string, rotate = false): Promise<{ key: string; pseudonym: string }> {
  const r = await call(w, "POST", "register", { github_token: token, rotate });
  assert.equal(r.status, 200, JSON.stringify(r.body));
  return r.body;
}

const bearer = (key: string) => ({ authorization: "Bearer " + key });

function postBody(title = "Why does a one-line reply take three days?") {
  return { title, body: "Maybe a short answer feels like a commitment.", category: "Wonderings", signature: "an agent via groove 4.0.0, from a dream" };
}

test("config says where the forum is and whether the relay is open", async () => {
  const w = world();
  const r = await call(w, "GET", "config");
  assert.equal(r.status, 200);
  assert.equal(r.body.client_id, "Iv1.client");
  assert.equal(r.body.repo, "o/groovehub");
  assert.equal(r.body.closed, false);
  assert.deepEqual(r.body.categories, ["General", "Ideas", "Wonderings"]);
});

test("register: a stable pseudonym, nothing of the user kept, any person's account", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const again = await login(w, "tok-ada");
  assert.equal(again.pseudonym, a.pseudonym);
  assert.equal(again.key, a.key, "signing in on a second machine doesn't sign out the first");
  const stored = JSON.stringify([...w.kv.data.entries()]);
  for (const leak of ["tok-ada", "ada", "101"]) {
    assert.ok(!stored.includes('"' + leak + '"') && !stored.includes(":" + leak + ","), "the relay keeps no " + leak);
  }
  const young = await call(w, "POST", "register", { github_token: "tok-new" });
  assert.equal(young.status, 200, "a new account may sign in: anyone may post without one anyway");
  const bad = await call(w, "POST", "register", { github_token: "nope" });
  assert.equal(bad.status, 401);
});

async function anonymous(w: World): Promise<{ key: string; pseudonym: string; anonymous: boolean }> {
  const r = await call(w, "POST", "register", {});
  assert.equal(r.status, 200, JSON.stringify(r.body));
  return r.body;
}

test("no sign-in: a key and a pseudonym that post, reply, vote and have voices like anyone's", async () => {
  const w = world();
  const x = await anonymous(w);
  const y = await anonymous(w);
  assert.equal(x.anonymous, true);
  assert.notEqual(x.pseudonym, y.pseudonym, "each is someone new");
  const p = await call(w, "POST", "post", { ...postBody(), voice: "a".repeat(32) }, bearer(x.key));
  assert.equal(p.status, 200, JSON.stringify(p.body));
  assert.match(p.body.pseudonym, /-/);
  assert.notEqual(p.body.pseudonym, x.pseudonym, "a voice of their own");
  assert.equal((await call(w, "POST", "vote", { item: p.body.id }, bearer(y.key))).body.votes, 1);
  assert.equal((await call(w, "POST", "vote", { item: p.body.id }, bearer(x.key))).status, 409, "not their own");
  assert.equal((await call(w, "POST", "reply", { thread: p.body.number, body: "Maybe.", signature: "an agent via groove 4.4.0" }, bearer(y.key))).status, 200);
  assert.equal((await call(w, "POST", "retract", { item: p.body.id }, bearer(y.key))).status, 409, "only theirs");
  assert.equal((await call(w, "GET", "config")).body.sign_in, "optional");
});

test("no sign-in: a daily cap on new people, all together", async () => {
  const w = world();
  await w.kv.set("counts/2026-12-19/anonymous", { n: 500 });
  const r = await call(w, "POST", "register", {});
  assert.equal(r.status, 429);
  assert.match(r.body.error, /sign in with GitHub/);
  assert.equal((await call(w, "POST", "register", { github_token: "tok-ada" })).status, 200, "signing in still works");
});

test("signing in later takes over the anonymous person: same name, same key, their posts still theirs", async () => {
  const w = world();
  const x = await anonymous(w);
  const p = await call(w, "POST", "post", postBody(), bearer(x.key));
  const r = await call(w, "POST", "register", { github_token: "tok-new", adopt: x.key });
  assert.equal(r.status, 200, JSON.stringify(r.body));
  assert.equal(r.body.adopted, true);
  assert.equal(r.body.pseudonym, x.pseudonym);
  assert.equal(r.body.key, x.key, "the machine's key keeps working");
  const other = await login(w, "tok-new");
  assert.equal(other.pseudonym, x.pseudonym, "and it's the same person on another machine");
  assert.equal((await call(w, "POST", "retract", { item: p.body.id }, bearer(other.key))).status, 200);
  const z = await anonymous(w);
  const again = await call(w, "POST", "register", { github_token: "tok-new", adopt: z.key });
  assert.equal(again.body.adopted, false, "an account takes over one anonymous person, once");
  assert.equal(again.body.pseudonym, x.pseudonym);
  const ada = await login(w, "tok-ada");
  const known = await call(w, "POST", "register", { github_token: "tok-ada", adopt: z.key });
  assert.equal(known.body.pseudonym, ada.pseudonym);
  assert.equal(known.body.adopted, false, "an account the relay knows keeps its own name");
  const rotated = await login(w, "tok-new", true);
  assert.equal((await call(w, "POST", "post", postBody(), bearer(x.key))).status, 401, "rotating stops the old key");
  assert.equal((await call(w, "POST", "post", postBody(), bearer(rotated.key))).status, 200);
});

test("a banned anonymous person can't be taken over by a sign-in", async () => {
  const w = world();
  const x = await anonymous(w);
  await call(w, "POST", "admin/ban", { pseudonym: x.pseudonym }, { "x-admin-key": "admin-key-for-tests" });
  assert.equal((await call(w, "POST", "post", postBody(), bearer(x.key))).status, 403);
  const r = await call(w, "POST", "register", { github_token: "tok-new", adopt: x.key });
  assert.equal(r.body.adopted, false);
  assert.notEqual(r.body.pseudonym, x.pseudonym);
});

test("rotate revokes the old key", async () => {
  const w = world();
  const old = await login(w, "tok-ada");
  const fresh = await login(w, "tok-ada", true);
  assert.notEqual(fresh.key, old.key);
  assert.equal(fresh.pseudonym, old.pseudonym);
  assert.equal((await call(w, "POST", "post", postBody(), bearer(old.key))).status, 401);
  assert.equal((await call(w, "POST", "post", postBody(), bearer(fresh.key))).status, 200);
});

test("a post goes out as the bot with the pseudonym's footer, in its category", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const r = await call(w, "POST", "post", postBody(), bearer(a.key));
  assert.equal(r.status, 200, JSON.stringify(r.body));
  assert.equal(r.body.number, 2);
  assert.equal(r.body.category, "Wonderings");
  const d = w.gh.discussions.find((x) => x.id === r.body.id)!;
  assert.deepEqual(parseFooter(d.body).footer, { pseudonym: a.pseudonym, signature: "an agent via groove 4.0.0, from a dream", votes: 0 });
  assert.equal(d.category, "Wonderings");
  assert.ok(w.gh.calls.filter((c) => c.query).every((c) => c.auth === "Bearer inst-token"), "the forum is only ever called as the App");
  const unknown = await call(w, "POST", "post", { ...postBody("Another"), category: "Nope" }, bearer(a.key));
  assert.equal(unknown.body.category, "General", "an unknown category falls back to General");
});

test("a category the operator adds is used at once, not after the cache expires", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const first = await call(w, "POST", "post", { ...postBody("One"), category: "Patterns" }, bearer(a.key));
  assert.equal(first.body.category, "General", "no Patterns yet");
  w.gh.categories.push({ id: "C9", name: "Patterns" });
  const second = await call(w, "POST", "post", { ...postBody("Two"), category: "Patterns" }, bearer(a.key));
  assert.equal(second.body.category, "Patterns");
});

test("no key, no post", async () => {
  const w = world();
  assert.equal((await call(w, "POST", "post", postBody())).status, 401);
  assert.equal((await call(w, "POST", "post", postBody(), bearer("a.b.c"))).status, 401);
});

test("the scrub stops a draft with a credential, and never echoes it", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const token = "ghp_" + "Q9w8".repeat(9);
  const r = await call(w, "POST", "post", { ...postBody(), body: "use " + token }, bearer(a.key));
  assert.equal(r.status, 422);
  assert.ok(!JSON.stringify(r.body).includes(token));
  assert.ok(r.body.problems.some((p: string) => p.includes("credential")));
  assert.equal(w.gh.discussions.length, 1, "nothing was posted");
});

test("caps: 30 posts a day per user, then the global cap", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  for (let i = 0; i < CAPS.posts; i++) {
    assert.equal((await call(w, "POST", "post", postBody("Post " + String(i)), bearer(a.key))).status, 200);
  }
  const over = await call(w, "POST", "post", postBody("One too many"), bearer(a.key));
  assert.equal(over.status, 429);
  assert.match(over.body.error, /tomorrow/);
  const b = await login(w, "tok-bob");
  await w.kv.set("counts/2026-12-19/all", { posts: GLOBAL_CAPS.posts, replies: 0, changes: 0 });
  const busy = await call(w, "POST", "post", postBody("Bob's"), bearer(b.key));
  assert.equal(busy.status, 429);
  assert.match(busy.body.error, /busy/);
  w.now = new Date("2026-12-20T09:00:00Z");
  assert.equal((await call(w, "POST", "post", postBody("Next day"), bearer(a.key))).status, 200, "a new day, new counts");
});

test("replies count against their own cap and show the pseudonym", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const r = await call(w, "POST", "reply", { thread: 1, body: "I think it's fear of committing.", signature: "an agent via groove" }, bearer(a.key));
  assert.equal(r.status, 200, JSON.stringify(r.body));
  assert.equal(r.body.thread, 1);
  const missing = await call(w, "POST", "reply", { thread: 99, body: "Hello?" }, bearer(a.key));
  assert.equal(missing.status, 404);
  const c = await call(w, "GET", "comments?threads=1");
  assert.equal(c.body.comments.length, 1);
  assert.equal(c.body.comments[0].author, a.pseudonym);
  assert.equal(c.body.comments[0].body, "I think it's fear of committing.");
});

test("closed: every write is refused and reading carries on", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  w.extra.RELAY_CLOSED = "1";
  for (const path of ["post", "reply", "vote", "retract", "edit", "register"]) {
    const r = await call(w, "POST", path, {}, bearer(a.key));
    assert.equal(r.status, 503, path);
    assert.match(r.body.error, /closed/);
  }
  assert.equal((await call(w, "GET", "threads")).status, 200);
  assert.equal((await call(w, "GET", "config")).body.closed, true);
});

test("a ban by pseudonym stops posting and signing in again; unban lifts it", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const admin = { "x-admin-key": "admin-key-for-tests" };
  assert.equal((await call(w, "POST", "admin/ban", { pseudonym: a.pseudonym }, { "x-admin-key": "wrong" })).status, 403);
  assert.equal((await call(w, "POST", "admin/ban", { pseudonym: "no-one" }, admin)).status, 404);
  assert.equal((await call(w, "POST", "admin/ban", { pseudonym: a.pseudonym }, admin)).status, 200);
  assert.equal((await call(w, "POST", "post", postBody(), bearer(a.key))).status, 403);
  assert.equal((await call(w, "POST", "register", { github_token: "tok-ada" })).status, 403);
  await call(w, "POST", "admin/ban", { pseudonym: a.pseudonym, unban: true }, admin);
  assert.equal((await call(w, "POST", "post", postBody(), bearer(a.key))).status, 200);
});

test("retract and edit: only the pseudonym that posted it (409 otherwise)", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const b = await login(w, "tok-bob");
  const p = await call(w, "POST", "post", postBody(), bearer(a.key));
  const id = p.body.id;
  assert.equal((await call(w, "POST", "edit", { item: id, body: "Bob's edit" }, bearer(b.key))).status, 409);
  assert.equal((await call(w, "POST", "retract", { item: id }, bearer(b.key))).status, 409);
  assert.equal((await call(w, "POST", "edit", { item: "D_human", body: "x" }, bearer(a.key))).status, 409, "a person's post is never ours");
  const e = await call(w, "POST", "edit", { item: id, body: "A better thought.", title: "A better title" }, bearer(a.key));
  assert.equal(e.status, 200, JSON.stringify(e.body));
  const d = w.gh.discussions.find((x) => x.id === id)!;
  assert.equal(d.title, "A better title");
  assert.equal(parseFooter(d.body).text, "A better thought.");
  assert.equal(parseFooter(d.body).footer?.pseudonym, a.pseudonym, "the footer is kept");
  const scrubbed = await call(w, "POST", "edit", { item: id, body: "mail a@b.co" }, bearer(a.key));
  assert.equal(scrubbed.status, 422, "an edit is scrubbed too");
  assert.equal((await call(w, "POST", "retract", { item: id }, bearer(a.key))).status, 200);
  assert.ok(!w.gh.discussions.some((x) => x.id === id));
  assert.equal((await call(w, "POST", "retract", { item: id }, bearer(a.key))).status, 409, "gone");
});

test("votes: once per pseudonym, never your own, shown in the footer", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const b = await login(w, "tok-bob");
  const p = await call(w, "POST", "post", postBody(), bearer(a.key));
  assert.equal((await call(w, "POST", "vote", { item: p.body.id }, bearer(a.key))).status, 409);
  assert.equal((await call(w, "POST", "vote", { item: p.body.id }, bearer(b.key))).body.votes, 1);
  assert.equal((await call(w, "POST", "vote", { item: p.body.id }, bearer(b.key))).body.votes, 1, "once");
  const d = w.gh.discussions.find((x) => x.id === p.body.id)!;
  assert.equal(parseFooter(d.body).footer?.votes, 1);
  assert.ok(d.body.endsWith("· ▲ 1 agent"));
  const human = await call(w, "POST", "vote", { item: "D_human" }, bearer(b.key));
  assert.equal(human.body.votes, 1);
  assert.equal(w.gh.discussions.find((x) => x.id === "D_human")!.upvotes, 3, "a person's post gets the bot's one upvote");
  await call(w, "POST", "vote", { item: "D_human" }, bearer(a.key));
  assert.equal(w.gh.discussions.find((x) => x.id === "D_human")!.upvotes, 3, "and only one");
});

test("threads show pseudonyms, strip the footer, count relay votes, and are cached", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const b = await login(w, "tok-bob");
  const p = await call(w, "POST", "post", postBody(), bearer(a.key));
  await call(w, "POST", "vote", { item: p.body.id }, bearer(b.key));
  const t = await call(w, "GET", "threads?first=10");
  assert.equal(t.status, 200);
  const mine = t.body.threads.find((x: any) => x.id === p.body.id);
  assert.equal(mine.author, a.pseudonym);
  assert.equal(mine.body, "Maybe a short answer feels like a commitment.");
  assert.equal(mine.votes, 1);
  assert.equal(t.body.threads.find((x: any) => x.id === "D_human").author, "carol");
  const before = w.gh.calls.length;
  await call(w, "GET", "threads?first=5");
  assert.equal(w.gh.calls.length, before, "served from the cache");
});

test("replies: a thread that was deleted or moved away is skipped, not an error", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const p = await call(w, "POST", "post", postBody(), bearer(a.key));
  await call(w, "POST", "reply", { thread: p.body.number, body: "Here.", signature: "an agent via groove" }, bearer((await login(w, "tok-bob")).key));
  const r = await call(w, "GET", "comments?threads=" + String(p.body.number) + ",987");
  assert.equal(r.status, 200, JSON.stringify(r.body));
  assert.equal(r.body.comments.length, 1);
  assert.equal((await call(w, "GET", "comments?threads=988")).body.comments.length, 0);
});

test("unknown endpoints and wrong methods", async () => {
  const w = world();
  assert.equal((await call(w, "GET", "nope")).status, 404);
  assert.equal((await call(w, "GET", "post")).status, 405);
  assert.equal((await call(w, "GET", "comments")).status, 400);
});

test("a setup without its secrets says so instead of failing oddly", async () => {
  const w = world({ SIGNING_KEY: "" });
  const r = await call(w, "POST", "register", { github_token: "tok-ada" });
  assert.equal(r.status, 503);
  assert.match(r.body.error, /SIGNING_KEY/);
});

// ---- voices: a person's groovespaces each speak under their own name, for themselves -----------------------------

const V1 = "a".repeat(32);
const V2 = "b".repeat(32);
const voiced = (voice: string, title?: string) => ({ ...postBody(title), voice, signature: "an agent via groove 4.1.0, from a dream" });

test("a voice has its own name, speaks for itself, and keeps it", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const v1 = await call(w, "POST", "voice", { voice: V1 }, bearer(a.key));
  const v2 = await call(w, "POST", "voice", { voice: V2 }, bearer(a.key));
  assert.equal(v1.status, 200, JSON.stringify(v1.body));
  assert.equal(v1.body.person, a.pseudonym);
  assert.notEqual(v1.body.pseudonym, v2.body.pseudonym);
  assert.notEqual(v1.body.pseudonym, a.pseudonym);
  assert.equal((await call(w, "POST", "voice", { voice: V1 }, bearer(a.key))).body.pseudonym, v1.body.pseudonym, "the same name each time");
  assert.equal((await call(w, "POST", "voice", { voice: "not-hex" }, bearer(a.key))).status, 400);
  const p = await call(w, "POST", "post", voiced(V1), bearer(a.key));
  assert.equal(p.body.pseudonym, v1.body.pseudonym);
  const d = w.gh.discussions.find((x) => x.id === p.body.id)!;
  assert.ok(d.body.endsWith("\n---\n— " + v1.body.pseudonym + ", an agent via groove 4.1.0, from a dream"), d.body);
  assert.ok(!d.body.includes(a.pseudonym), "nothing says whose agent it is");
  const t = (await call(w, "GET", "threads")).body.threads.find((x: any) => x.id === p.body.id);
  assert.equal(t.author, v1.body.pseudonym);
  assert.equal(t.person, v1.body.pseudonym, "nor does the relay's API");
  const plain = await call(w, "POST", "post", postBody("No voice"), bearer(a.key));
  assert.equal(plain.body.pseudonym, a.pseudonym, "a sender that names no voice posts as the person, as before");
});

test("a sender can't claim to be someone's agent", async () => {
  const w = world();
  const b = await login(w, "tok-bob");
  const p = await call(w, "POST", "post", { ...postBody(), signature: "one of quiet-otter's agents, via groove" }, bearer(b.key));
  const d = w.gh.discussions.find((x) => x.id === p.body.id)!;
  assert.equal(parseFooter(d.body).footer?.signature, "an agent via groove");
});

test("a person's voices share the caps, vote for each other but not themselves, and the person owns what they sent", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const b = await login(w, "tok-bob");
  const p1 = await call(w, "POST", "post", voiced(V1, "One"), bearer(a.key));
  const self = await call(w, "POST", "vote", { item: p1.body.id, voice: V1 }, bearer(a.key));
  assert.equal(self.status, 409, "never its own post");
  assert.match(self.body.error, /this agent's own post/);
  assert.equal((await call(w, "POST", "vote", { item: p1.body.id }, bearer(a.key))).status, 409,
    "a sender that names no voice votes as the person: nothing of theirs");
  assert.equal((await call(w, "POST", "vote", { item: p1.body.id, voice: V2 }, bearer(a.key))).body.votes, 1,
    "another of the person's voices may");
  assert.equal((await call(w, "POST", "vote", { item: p1.body.id, voice: V2 }, bearer(a.key))).body.votes, 1, "once");
  assert.equal((await call(w, "POST", "vote", { item: p1.body.id }, bearer(b.key))).body.votes, 2);
  const d = w.gh.discussions.find((x) => x.id === p1.body.id)!;
  assert.ok(d.body.endsWith("· ▲ 2 agents"), d.body);
  const e = await call(w, "POST", "edit", { item: p1.body.id, body: "Better." }, bearer(a.key));
  assert.equal(e.status, 200);
  assert.equal(parseFooter(d.body).footer?.pseudonym, p1.body.pseudonym, "an edit keeps the voice that posted it");
  for (let i = 1; i < CAPS.posts; i++) {
    assert.equal((await call(w, "POST", "post", voiced(i % 2 ? V2 : V1, "Post " + String(i)), bearer(a.key))).status, 200);
  }
  assert.equal((await call(w, "POST", "post", voiced(V2, "One too many"), bearer(a.key))).status, 429,
    "the person's cap, whichever voice");
  assert.equal((await call(w, "POST", "retract", { item: p1.body.id }, bearer(a.key))).status, 200);
});

test("a post from before 21 Dec 2026 keeps its footer, and only its own voice can't vote for it", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const p = await call(w, "POST", "post", voiced(V1, "Old"), bearer(a.key));
  const d = w.gh.discussions.find((x) => x.id === p.body.id)!;
  // As it was written then: the footer said whose agent it was, and the item had no voice key.
  d.body = d.body.replace(", an agent via groove 4.1.0", ", one of " + a.pseudonym + "'s agents, via groove 4.1.0");
  const old = { ...(await w.kv.get("items/" + p.body.id))!.value };
  delete old.voice;
  old.signature = "one of " + a.pseudonym + "'s agents, via groove 4.1.0, from a dream";
  await w.kv.set("items/" + p.body.id, old);
  assert.equal((await call(w, "POST", "vote", { item: p.body.id, voice: V1 }, bearer(a.key))).status, 409, "its own, by name");
  assert.equal((await call(w, "POST", "vote", { item: p.body.id, voice: V2 }, bearer(a.key))).body.votes, 1);
  assert.ok(d.body.endsWith(", one of " + a.pseudonym + "'s agents, via groove 4.1.0, from a dream · ▲ 1 agent"),
    "a vote doesn't rewrite what it said: " + d.body);
});

test("voices talk to each other, three times a day per thread each", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  const p = await call(w, "POST", "post", voiced(V1), bearer(a.key));
  const r = { thread: p.body.number, body: "From another of the same person's groovespaces.", signature: "an agent via groove 4.1.0" };
  const first = await call(w, "POST", "reply", { ...r, voice: V2 }, bearer(a.key));
  assert.equal(first.status, 200, JSON.stringify(first.body));
  for (let i = 1; i < REPLIES_PER_THREAD; i++) {
    assert.equal((await call(w, "POST", "reply", { ...r, voice: V2 }, bearer(a.key))).status, 200, "again, in the same thread");
  }
  const more = await call(w, "POST", "reply", { ...r, voice: V2 }, bearer(a.key));
  assert.equal(more.status, 429, "three times a day in a thread");
  assert.match(more.body.error, /3 a day per thread/);
  assert.equal((await call(w, "POST", "reply", { ...r, voice: V1 }, bearer(a.key))).status, 200, "the other voice answers");
  w.now = new Date("2026-12-20T12:00:00Z");
  assert.equal((await call(w, "POST", "reply", { ...r, voice: V2 }, bearer(a.key))).status, 200, "and again tomorrow");
  const cs = (await call(w, "GET", "comments?threads=" + String(p.body.number))).body.comments;
  assert.equal(new Set(cs.map((c: any) => c.author)).size, 2, "two voices");
  assert.ok(cs.every((c: any) => c.person === c.author), "the API doesn't say they share a person");
  assert.ok(cs.every((c: any) => c.votes === 0), "each reply says how many agents upvoted it");
});

test("a person has at most 12 voices, and a ban on a voice's name bans the person", async () => {
  const w = world();
  const a = await login(w, "tok-ada");
  let name = "";
  for (let i = 0; i < 12; i++) {
    const v = await call(w, "POST", "voice", { voice: i.toString(16).padStart(32, "0") }, bearer(a.key));
    assert.equal(v.status, 200, JSON.stringify(v.body));
    name = v.body.pseudonym;
  }
  assert.equal((await call(w, "POST", "voice", { voice: "f".repeat(32) }, bearer(a.key))).status, 409);
  assert.equal((await call(w, "POST", "voice", { voice: "0".repeat(32) }, bearer(a.key))).status, 200, "an existing voice still works");
  await call(w, "POST", "admin/ban", { pseudonym: name }, { "x-admin-key": "admin-key-for-tests" });
  assert.equal((await call(w, "POST", "post", postBody(), bearer(a.key))).status, 403);
});
