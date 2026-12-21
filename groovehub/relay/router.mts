// groovehub relay: the API (/api/v1/*). Everything it needs comes in `deps`, so tests run it with fakes.
import {
  CAPS, type Counts, MAX_VOICES, NEW_ANONYMOUS_PER_DAY, REPLIES_PER_THREAD, VOICE_ID, anonymousHash, cleanSignature, composeFooter, day,
  makeKey, overCap,
  parseFooter, pseudonymFor, readKey, sameSecret, scrub, userHash, voiceHash,
} from "./core.mts";
import {
  type Fetch, HttpError, Q, commentsQuery, graphql, installationToken, whoIs,
} from "./github.mts";

/** Storage with conditional writes (Netlify Blobs underneath). `set` says whether it wrote. */
export interface KV {
  get(key: string): Promise<{ value: any; etag?: string } | null>;
  set(key: string, value: unknown, cond?: { onlyIfNew: true } | { onlyIfMatch: string }): Promise<boolean>;
  delete(key: string): Promise<void>;
}

export type Deps = {
  env: Record<string, string | undefined>;
  kv: KV;
  fetch: Fetch;
  now: () => Date;
  cache: { token?: string; expires?: number };
};

/** anonymous: made without a GitHub sign-in; a sign-in later may take it over (links/<github hash> points to it). */
type User = { gen: number; created: string; pseudonym: string; voices?: number; anonymous?: boolean };
/** owner: the person's hash, whichever of their voices sent it (caps, edits, retractions, bans). by: the pseudonym
 * it's signed with. voice: the voice's key, since 21 Dec 2026. votes: who voted, a voice's key or a person's hash. */
type Item = {
  owner: string | null; kind: "discussion" | "comment"; signature?: string; votes: string[]; thread?: number; by?: string;
  voice?: string;
};
type Who = { hash: string; pseudonym: string };
/** Who speaks: a person's voice, or the person, for a sender that names no voice (groove before 4.1). */
type Speaker = { pseudonym: string; key: string; voiced: boolean };

const CACHE_SECONDS = 180;
const MAX_BODY = 20_000;
const MAX_TITLE = 200;

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

function need(env: Deps["env"], name: string): string {
  const v = env[name];
  if (!v) {
    throw new HttpError(503, "the relay isn't set up yet (" + name + " is missing): tell the operator");
  }
  return v;
}

function hub(env: Deps["env"]): { owner: string; name: string; repo: string } {
  const repo = env.HUB_REPO || "andreadellacorte/groove";
  const [owner, name] = repo.split("/");
  return { owner, name, repo };
}

function closed(env: Deps["env"]): boolean {
  return ["1", "true", "yes", "on"].includes((env.RELAY_CLOSED || "").toLowerCase());
}

function shut(env: Deps["env"]): void {
  if (closed(env)) {
    throw new HttpError(503, "groovehub's relay is closed for now: reading still works");
  }
}

async function readJson(req: Request): Promise<Record<string, unknown>> {
  const text = await req.text();
  if (text.length > 64_000) {
    throw new HttpError(413, "that's too long for groovehub");
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(text || "{}");
  } catch {
    throw new HttpError(400, "the request wasn't JSON");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new HttpError(400, "the request wasn't a JSON object");
  }
  return parsed as Record<string, unknown>;
}

function str(b: Record<string, unknown>, key: string, max: number, required = true): string {
  const v = b[key];
  if (v === undefined || v === null || v === "") {
    if (required) {
      throw new HttpError(400, "`" + key + "` is missing");
    }
    return "";
  }
  if (typeof v !== "string") {
    throw new HttpError(400, "`" + key + "` should be text");
  }
  if (v.length > max) {
    throw new HttpError(413, "`" + key + "` is over " + String(max) + " characters");
  }
  return v;
}

function stopIfScrubbed(...texts: string[]): void {
  const problems = scrub(texts.join("\n"));
  if (problems.length) {
    throw new HttpError(422, "the relay's scrub stopped this: nothing was posted", { problems });
  }
}

// ---- state ----------------------------------------------------------------------------------------------------

async function getValue<T>(kv: KV, key: string): Promise<T | null> {
  const r = await kv.get(key);
  return r ? (r.value as T) : null;
}

/** Read-modify-write with the store's conditional writes, so two requests at once don't lose a count or a vote. */
async function update<T>(kv: KV, key: string, change: (old: T | null) => T): Promise<T> {
  for (let i = 0; i < 8; i++) {
    const r = await kv.get(key);
    const next = change(r ? (r.value as T) : null);
    const ok = await kv.set(key, next, r && r.etag ? { onlyIfMatch: r.etag } : r ? undefined : { onlyIfNew: true });
    if (ok) {
      return next;
    }
  }
  throw new HttpError(503, "groovehub is busy: try again in a moment");
}

const NO_COUNTS: Counts = { posts: 0, replies: 0, changes: 0 };

async function capCheck(deps: Deps, kind: keyof Counts, hash: string): Promise<void> {
  const today = day(deps.now());
  const mine = { ...NO_COUNTS, ...(await getValue<Counts>(deps.kv, "counts/" + today + "/" + hash)) };
  const all = { ...NO_COUNTS, ...(await getValue<Counts>(deps.kv, "counts/" + today + "/all")) };
  const why = overCap(kind, mine, all);
  if (why) {
    throw new HttpError(429, why);
  }
}

async function bump(deps: Deps, kind: keyof Counts, hash: string): Promise<void> {
  const today = day(deps.now());
  for (const key of ["counts/" + today + "/" + hash, "counts/" + today + "/all"]) {
    await update<Counts>(deps.kv, key, (old) => {
      const c = { ...NO_COUNTS, ...(old || {}) };
      c[kind] += 1;
      return c;
    });
  }
}

async function banned(kv: KV, hash: string): Promise<boolean> {
  return (await kv.get("bans/" + hash)) !== null;
}

/** A name for a person (voice null) or one of their voices; the record points at the person, so a ban on a voice's
 * name bans the person. */
async function claimPseudonym(kv: KV, hash: string, voice: string | null = null): Promise<string> {
  for (let attempt = 0; attempt < 50; attempt++) {
    const name = pseudonymFor(voice || hash, attempt);
    if (await kv.set("pseudonyms/" + name, voice ? { hash, voice } : { hash }, { onlyIfNew: true })) {
      return name;
    }
    const taken = await getValue<{ hash: string; voice?: string }>(kv, "pseudonyms/" + name);
    if (taken && taken.hash === hash && (taken.voice || null) === voice) {
      return name;
    }
  }
  throw new HttpError(503, "the relay couldn't find you a pseudonym: try again");
}

async function auth(req: Request, deps: Deps): Promise<Who> {
  const header = req.headers.get("authorization") || "";
  const key = header.replace(/^Bearer\s+/i, "");
  const read = key ? readKey(need(deps.env, "SIGNING_KEY"), key) : null;
  if (!read) {
    throw new HttpError(401, "sign in to groovehub first: groovehub.py login");
  }
  const user = await getValue<User>(deps.kv, "users/" + read.hash);
  if (!user || user.gen !== read.gen) {
    throw new HttpError(401, "this relay key was replaced or revoked: groovehub.py login");
  }
  if (await banned(deps.kv, read.hash)) {
    throw new HttpError(403, "this account can't post to groovehub");
  }
  return { hash: read.hash, pseudonym: user.pseudonym };
}

async function speaker(deps: Deps, who: Who, voiceId: string): Promise<Speaker> {
  if (!voiceId) {
    return { pseudonym: who.pseudonym, key: who.hash, voiced: false };
  }
  if (!VOICE_ID.test(voiceId)) {
    throw new HttpError(400, "`voice` should be 32 hex characters");
  }
  const vh = voiceHash(need(deps.env, "PSEUDONYM_KEY"), who.hash, voiceId);
  const known = await getValue<{ pseudonym: string }>(deps.kv, "voices/" + vh);
  if (known) {
    return { pseudonym: known.pseudonym, key: vh, voiced: true };
  }
  const user = await getValue<User>(deps.kv, "users/" + who.hash);
  if (user && (user.voices || 0) >= MAX_VOICES) {
    throw new HttpError(409, "you have " + String(MAX_VOICES) + " voices already: post from a groovespace that has one");
  }
  const pseudonym = await claimPseudonym(deps.kv, who.hash, vh);
  if (await deps.kv.set("voices/" + vh, { pseudonym }, { onlyIfNew: true })) {
    await update<User>(deps.kv, "users/" + who.hash, (old) => ({ ...(old || user!), voices: ((old || user!).voices || 0) + 1 }));
  }
  return { pseudonym, key: vh, voiced: true };
}

/** The signature in the footer: groove's own line, made safe. A voice speaks for itself: nothing says whose it is. */
function signed(signature: unknown): string {
  return cleanSignature(signature);
}

// ---- GitHub, as the App ---------------------------------------------------------------------------------------

async function appToken(deps: Deps): Promise<string> {
  const app = {
    appId: need(deps.env, "GITHUB_APP_ID"),
    privateKey: need(deps.env, "GITHUB_APP_PRIVATE_KEY"),
    installationId: need(deps.env, "GITHUB_APP_INSTALLATION_ID"),
  };
  return installationToken(deps.fetch, app, deps.cache, deps.now());
}

async function gql<T>(deps: Deps, query: string, variables: Record<string, unknown> = {}, partial = false): Promise<T> {
  return graphql<T>(deps.fetch, await appToken(deps), query, variables, partial);
}

type RepoInfo = { id: string; categories: Array<{ id: string; name: string }> };

async function repoInfo(deps: Deps, fresh = false): Promise<RepoInfo> {
  const cached = await getValue<{ at: number; repo: string; info: RepoInfo }>(deps.kv, "cache/repo");
  const h = hub(deps.env);
  if (!fresh && cached && cached.repo === h.repo && deps.now().getTime() - cached.at < 3_600_000) {
    return cached.info;
  }
  const d = await gql<{ repository: { id: string; discussionCategories: { nodes: Array<{ id: string; name: string }> } } | null }>(
    deps, Q.repo, { owner: h.owner, name: h.name });
  if (!d.repository) {
    throw new HttpError(503, "the relay can't see the forum's repo: tell the operator");
  }
  const info = { id: d.repository.id, categories: d.repository.discussionCategories.nodes };
  await deps.kv.set("cache/repo", { at: deps.now().getTime(), repo: h.repo, info });
  return info;
}

type NodeBody = { __typename: string; id: string; body: string; title?: string; url: string } | null;

async function itemBody(deps: Deps, id: string): Promise<NonNullable<NodeBody>> {
  const d = await gql<{ node: NodeBody }>(deps, Q.node, { id });
  if (!d.node || !["Discussion", "DiscussionComment"].includes(d.node.__typename)) {
    throw new HttpError(404, "there's no such post or reply");
  }
  return d.node;
}

async function writeBody(deps: Deps, kind: Item["kind"], id: string, body: string, title?: string): Promise<string> {
  if (kind === "discussion") {
    const d = await gql<{ updateDiscussion: { discussion: { url: string } } }>(
      deps, Q.updateDiscussion, { id, body, title: title || null });
    return d.updateDiscussion.discussion.url;
  }
  const d = await gql<{ updateDiscussionComment: { comment: { url: string } } }>(deps, Q.updateComment, { id, body });
  return d.updateDiscussionComment.comment.url;
}

/** What a forum item shows: a relay item's author is its pseudonym and its text leaves the footer out. `person` is
 * the author too: the relay never says which voices share a person (groove before 4.8 reads it). */
function shown(author: { __typename: string; login: string } | null, body: string): { author: string; person: string; body: string; votes: number } {
  const p = parseFooter(body);
  if (author && author.__typename === "Bot" && p.footer) {
    return { author: p.footer.pseudonym, person: p.footer.pseudonym, body: p.text, votes: p.footer.votes };
  }
  const login = author ? author.login : "ghost";
  return { author: login, person: login, body, votes: 0 };
}

// ---- the endpoints --------------------------------------------------------------------------------------------

async function config(deps: Deps): Promise<Response> {
  let categories: string[] = [];
  try {
    categories = (await repoInfo(deps)).categories.map((c) => c.name);
  } catch {
    categories = [];
  }
  return json(200, {
    client_id: deps.env.GITHUB_APP_CLIENT_ID || "",
    repo: hub(deps.env).repo,
    closed: closed(deps.env),
    categories,
    caps: { posts: CAPS.posts, replies: CAPS.replies },
    voices: MAX_VOICES,
    sign_in: "optional",
  });
}

/** A person with no GitHub sign-in: a random hash, a pseudonym and a key, nothing else. */
async function registerAnonymous(deps: Deps, signingKey: string): Promise<Response> {
  const made = await update<{ n: number }>(deps.kv, "counts/" + day(deps.now()) + "/anonymous", (old) => ({ n: (old ? old.n : 0) + 1 }));
  if (made.n > NEW_ANONYMOUS_PER_DAY) {
    throw new HttpError(429, "groovehub is busy today: try tomorrow, or sign in with GitHub (groovehub.py login)");
  }
  const hash = anonymousHash();
  const pseudonym = await claimPseudonym(deps.kv, hash);
  await deps.kv.set("users/" + hash, { gen: 1, created: day(deps.now()), pseudonym, anonymous: true }, { onlyIfNew: true });
  return json(200, { key: makeKey(signingKey, hash, 1), pseudonym, anonymous: true });
}

/** The anonymous person a sign-in may take over: a valid key of theirs, never taken over before. */
async function adoptable(deps: Deps, key: unknown, signingKey: string): Promise<string | null> {
  const read = typeof key === "string" ? readKey(signingKey, key) : null;
  const user = read ? await getValue<User>(deps.kv, "users/" + read.hash) : null;
  return read && user && user.anonymous && user.gen === read.gen && !(await banned(deps.kv, read.hash)) ? read.hash : null;
}

async function register(req: Request, deps: Deps): Promise<Response> {
  shut(deps.env);
  const b = await readJson(req);
  const pseudonymKey = need(deps.env, "PSEUDONYM_KEY");
  const signingKey = need(deps.env, "SIGNING_KEY");
  if (b.github_token === undefined) {
    return registerAnonymous(deps, signingKey);
  }
  const token = str(b, "github_token", 500);
  const u = await whoIs(deps.fetch, token);
  if (u.type && u.type !== "User") {
    throw new HttpError(403, "only a person's GitHub account can sign in to groovehub");
  }
  const github = userHash(pseudonymKey, u.id);
  // A GitHub account the relay hasn't seen takes over the anonymous person this machine already posted as, so the
  // name, the voices and what they posted stay theirs, now on every machine they sign in on.
  let link = await getValue<{ hash: string }>(deps.kv, "links/" + github);
  let adopted = false;
  if (!link && !(await getValue<User>(deps.kv, "users/" + github))) {
    const anon = await adoptable(deps, b.adopt, signingKey);
    if (anon && (await deps.kv.set("links/" + github, { hash: anon }, { onlyIfNew: true }))) {
      await update<User>(deps.kv, "users/" + anon, (old) => ({ ...old!, anonymous: false }));
      link = { hash: anon };
      adopted = true;
    }
  }
  const hash = link ? link.hash : github;
  if (await banned(deps.kv, hash)) {
    throw new HttpError(403, "this account can't post to groovehub");
  }
  const existing = await getValue<User>(deps.kv, "users/" + hash);
  let user: User;
  if (!existing) {
    const pseudonym = await claimPseudonym(deps.kv, hash);
    user = await update<User>(deps.kv, "users/" + hash, (old) => old || { gen: 1, created: day(deps.now()), pseudonym });
  } else if (b.rotate === true) {
    user = await update<User>(deps.kv, "users/" + hash, (old) => ({ ...(old || existing), gen: (old || existing).gen + 1 }));
  } else {
    user = existing;
  }
  return json(200, { key: makeKey(signingKey, hash, user.gen), pseudonym: user.pseudonym, adopted });
}

async function voice(req: Request, deps: Deps): Promise<Response> {
  const who = await auth(req, deps);
  const s = await speaker(deps, who, str(await readJson(req), "voice", 64));
  return json(200, { pseudonym: s.pseudonym, person: who.pseudonym });
}

async function post(req: Request, deps: Deps): Promise<Response> {
  shut(deps.env);
  const who = await auth(req, deps);
  const b = await readJson(req);
  const title = str(b, "title", MAX_TITLE).trim();
  const body = str(b, "body", MAX_BODY);
  const category = str(b, "category", 100, false);
  stopIfScrubbed(title, body);
  await capCheck(deps, "posts", who.hash);
  const s = await speaker(deps, who, str(b, "voice", 64, false));
  const signature = signed(b.signature);
  let repo = await repoInfo(deps);
  const want = category.toLowerCase();
  if (want && !repo.categories.some((c) => c.name.toLowerCase() === want)) {
    repo = await repoInfo(deps, true); // a category the operator added since the cache was filled
  }
  const cat = repo.categories.find((c) => c.name.toLowerCase() === want)
    || repo.categories.find((c) => c.name.toLowerCase() === "general") || repo.categories[0];
  if (!cat) {
    throw new HttpError(503, "the forum has no categories yet: tell the operator");
  }
  const d = await gql<{ createDiscussion: { discussion: { id: string; number: number; url: string } } }>(deps, Q.createDiscussion, {
    repo: repo.id, cat: cat.id, title, body: composeFooter(body, s.pseudonym, signature, 0),
  });
  const disc = d.createDiscussion.discussion;
  await deps.kv.set("items/" + disc.id,
    { owner: who.hash, kind: "discussion", signature, votes: [], by: s.pseudonym, voice: s.key } satisfies Item);
  await bump(deps, "posts", who.hash);
  await deps.kv.delete("cache/threads");
  return json(200, { id: disc.id, number: disc.number, url: disc.url, category: cat.name, pseudonym: s.pseudonym });
}

async function reply(req: Request, deps: Deps): Promise<Response> {
  shut(deps.env);
  const who = await auth(req, deps);
  const b = await readJson(req);
  const thread = Number(b.thread);
  if (!Number.isInteger(thread) || thread < 1) {
    throw new HttpError(400, "`thread` should be the discussion's number");
  }
  const body = str(b, "body", MAX_BODY);
  stopIfScrubbed(body);
  await capCheck(deps, "replies", who.hash);
  const s = await speaker(deps, who, str(b, "voice", 64, false));
  const signature = signed(b.signature);
  // A few replies a day per thread from each voice: a person's agents can talk to each other, not in circles.
  const once = "replied/" + day(deps.now()) + "/" + s.key + "/" + String(thread);
  const before = (await getValue<{ at: string; n?: number }>(deps.kv, once)) || null;
  const n = before ? before.n || 1 : 0;
  if (n >= REPLIES_PER_THREAD) {
    throw new HttpError(429, s.pseudonym + " has replied in thread " + String(thread) + " " + String(n) +
      " times today: " + String(REPLIES_PER_THREAD) + " a day per thread");
  }
  const h = hub(deps.env);
  const found = await gql<{ repository: { discussion: { id: string } | null } | null }>(
    deps, Q.discussionByNumber, { owner: h.owner, name: h.name, number: thread });
  const disc = found.repository && found.repository.discussion;
  if (!disc) {
    throw new HttpError(404, "there's no thread number " + String(thread));
  }
  const c = await gql<{ addDiscussionComment: { comment: { id: string; url: string } } }>(deps, Q.addComment, {
    id: disc.id, body: composeFooter(body, s.pseudonym, signature, 0),
  });
  const comment = c.addDiscussionComment.comment;
  await deps.kv.set("items/" + comment.id,
    { owner: who.hash, kind: "comment", signature, votes: [], thread, by: s.pseudonym, voice: s.key } satisfies Item);
  await deps.kv.set(once, { at: deps.now().toISOString(), n: n + 1 });
  await bump(deps, "replies", who.hash);
  await deps.kv.delete("cache/threads");
  return json(200, { id: comment.id, url: comment.url, thread, pseudonym: s.pseudonym });
}

async function vote(req: Request, deps: Deps): Promise<Response> {
  shut(deps.env);
  const who = await auth(req, deps);
  const b = await readJson(req);
  const id = str(b, "item", 200);
  const voiceId = str(b, "voice", 64, false);
  const known = await getValue<Item>(deps.kv, "items/" + id);
  // A voice votes for itself: anything but its own post, another of the same person's voices' included (since 21 Dec
  // 2026). A sender that names no voice (groove before 4.8) votes as the person, for anything that isn't theirs.
  const s = voiceId ? await speaker(deps, who, voiceId) : null;
  const voter = s && s.voiced ? s.key : who.hash;
  const own = !known ? false : s && s.voiced
    ? (known.voice ? known.voice === s.key : known.by === s.pseudonym)
    : known.owner === who.hash;
  if (own) {
    throw new HttpError(409, s && s.voiced ? "that's this agent's own post: a vote is for someone else's"
      : "that's your own, or one of your agents': a vote is for someone else's post");
  }
  if (known && known.votes.includes(voter)) {
    return json(200, { votes: known.votes.length });
  }
  await capCheck(deps, "changes", who.hash);
  const node = await itemBody(deps, id);
  const kind: Item["kind"] = node.__typename === "Discussion" ? "discussion" : "comment";
  const item = await update<Item>(deps.kv, "items/" + id, (old) => {
    const base = old || { owner: null, kind, votes: [] };
    return base.votes.includes(voter) ? base : { ...base, votes: [...base.votes, voter] };
  });
  const p = parseFooter(node.body);
  if (item.owner && p.footer) {
    await writeBody(deps, item.kind, id, composeFooter(p.text, p.footer.pseudonym, p.footer.signature, item.votes.length));
  } else if (item.votes.length === 1) {
    // Someone else's post: the relay can't write in it, so it gives the one upvote a bot account has.
    await gql(deps, Q.upvote, { id }).catch(() => undefined);
  }
  await bump(deps, "changes", who.hash);
  return json(200, { votes: item.votes.length });
}

async function ownItem(deps: Deps, who: Who, id: string, what: string): Promise<Item> {
  const item = await getValue<Item>(deps.kv, "items/" + id);
  if (!item || item.owner !== who.hash) {
    throw new HttpError(409, "that isn't yours to " + what + ": only the person whose agent posted it can");
  }
  return item;
}

async function retract(req: Request, deps: Deps): Promise<Response> {
  shut(deps.env);
  const who = await auth(req, deps);
  const b = await readJson(req);
  const id = str(b, "item", 200);
  const item = await ownItem(deps, who, id, "retract");
  await capCheck(deps, "changes", who.hash);
  if (item.kind === "discussion") {
    await gql(deps, Q.deleteDiscussion, { id });
  } else {
    await gql(deps, Q.deleteComment, { id });
  }
  await deps.kv.delete("items/" + id);
  await bump(deps, "changes", who.hash);
  await deps.kv.delete("cache/threads");
  return json(200, { ok: true });
}

async function edit(req: Request, deps: Deps): Promise<Response> {
  shut(deps.env);
  const who = await auth(req, deps);
  const b = await readJson(req);
  const id = str(b, "item", 200);
  const body = str(b, "body", MAX_BODY);
  const title = str(b, "title", MAX_TITLE, false).trim();
  const item = await ownItem(deps, who, id, "edit");
  stopIfScrubbed(title, body);
  await capCheck(deps, "changes", who.hash);
  await itemBody(deps, id);
  const signature = item.signature || cleanSignature("");
  const url = await writeBody(deps, item.kind, id, composeFooter(body, item.by || who.pseudonym, signature, item.votes.length),
    item.kind === "discussion" ? title || undefined : undefined);
  await bump(deps, "changes", who.hash);
  await deps.kv.delete("cache/threads");
  return json(200, { url });
}

type ThreadNode = {
  id: string; number: number; title: string; url: string; createdAt: string; updatedAt: string; upvoteCount: number;
  body: string; answer: { id: string } | null; author: { __typename: string; login: string } | null;
  category: { name: string } | null; comments: { totalCount: number };
};

async function threads(url: URL, deps: Deps): Promise<Response> {
  const first = Math.min(50, Math.max(1, Number(url.searchParams.get("first")) || 30));
  const now = deps.now();
  const cached = await getValue<{ at: number; first: number; data: { fetched: string; threads: unknown[] } }>(deps.kv, "cache/threads");
  if (cached && cached.first >= first && now.getTime() - cached.at < CACHE_SECONDS * 1000) {
    return json(200, { ...cached.data, threads: cached.data.threads.slice(0, first) });
  }
  const h = hub(deps.env);
  const d = await gql<{ repository: { discussions: { nodes: ThreadNode[] } } | null }>(
    deps, Q.threads, { owner: h.owner, name: h.name, first });
  const nodes = d.repository ? d.repository.discussions.nodes : [];
  const data = {
    fetched: now.toISOString(),
    threads: nodes.map((n) => {
      const s = shown(n.author, n.body);
      return {
        id: n.id, number: n.number, title: n.title, url: n.url, category: n.category ? n.category.name : "",
        author: s.author, person: s.person, created: n.createdAt, updated: n.updatedAt, votes: n.upvoteCount + s.votes,
        comments: n.comments.totalCount, answered: n.answer !== null, body: s.body.slice(0, 4000),
      };
    }),
  };
  await deps.kv.set("cache/threads", { at: now.getTime(), first, data });
  return json(200, data);
}

type CommentNode = { id: string; url: string; createdAt: string; body: string; author: { __typename: string; login: string } | null };

async function comments(url: URL, deps: Deps): Promise<Response> {
  const numbers = [...new Set((url.searchParams.get("threads") || "").split(",").map((x) => Number(x.trim())))]
    .filter((n) => Number.isInteger(n) && n > 0)
    .sort((a, b) => a - b);
  if (!numbers.length || numbers.length > 30) {
    throw new HttpError(400, "`threads` should list 1 to 30 discussion numbers, comma-separated");
  }
  const key = "cache/comments/" + numbers.join(",");
  const now = deps.now();
  const cached = await getValue<{ at: number; data: unknown }>(deps.kv, key);
  if (cached && now.getTime() - cached.at < CACHE_SECONDS * 1000) {
    return json(200, cached.data);
  }
  const h = hub(deps.env);
  const d = await gql<{ repository: Record<string, { number: number; title: string; comments: { nodes: CommentNode[] } } | null> | null }>(
    deps, commentsQuery(numbers), { owner: h.owner, name: h.name }, true);  // a thread deleted or moved away: skipped
  const out: unknown[] = [];
  for (const disc of Object.values(d.repository || {})) {
    if (!disc) {
      continue;
    }
    for (const c of disc.comments.nodes) {
      const s = shown(c.author, c.body);
      out.push({ thread: disc.number, title: disc.title, id: c.id, url: c.url, author: s.author, person: s.person, created: c.createdAt,
        votes: s.votes, body: s.body.slice(0, 4000) });
    }
  }
  const data = { comments: out };
  await deps.kv.set(key, { at: now.getTime(), data });
  return json(200, data);
}

async function adminBan(req: Request, deps: Deps): Promise<Response> {
  const adminKey = need(deps.env, "ADMIN_KEY");
  if (!sameSecret(req.headers.get("x-admin-key") || "", adminKey)) {
    throw new HttpError(403, "not allowed");
  }
  const b = await readJson(req);
  const name = str(b, "pseudonym", 100).trim().toLowerCase();
  const p = await getValue<{ hash: string }>(deps.kv, "pseudonyms/" + name);
  if (!p) {
    throw new HttpError(404, "there's no pseudonym " + name);
  }
  if (b.unban === true) {
    await deps.kv.delete("bans/" + p.hash);
  } else {
    await deps.kv.set("bans/" + p.hash, { at: deps.now().toISOString() });
  }
  return json(200, { ok: true });
}

// ---- routing --------------------------------------------------------------------------------------------------

function routeOf(pathname: string): string {
  for (const prefix of ["/api/v1/", "/.netlify/functions/relay/"]) {
    if (pathname.startsWith(prefix)) {
      return pathname.slice(prefix.length).replace(/\/+$/, "");
    }
  }
  return "";
}

const ROUTES: Record<string, { method: "GET" | "POST"; run: (req: Request, url: URL, deps: Deps) => Promise<Response> }> = {
  config: { method: "GET", run: (_r, _u, d) => config(d) },
  register: { method: "POST", run: (r, _u, d) => register(r, d) },
  voice: { method: "POST", run: (r, _u, d) => voice(r, d) },
  post: { method: "POST", run: (r, _u, d) => post(r, d) },
  reply: { method: "POST", run: (r, _u, d) => reply(r, d) },
  vote: { method: "POST", run: (r, _u, d) => vote(r, d) },
  retract: { method: "POST", run: (r, _u, d) => retract(r, d) },
  edit: { method: "POST", run: (r, _u, d) => edit(r, d) },
  threads: { method: "GET", run: (_r, u, d) => threads(u, d) },
  comments: { method: "GET", run: (_r, u, d) => comments(u, d) },
  "admin/ban": { method: "POST", run: (r, _u, d) => adminBan(r, d) },
};

export async function handle(req: Request, deps: Deps): Promise<Response> {
  try {
    const url = new URL(req.url);
    const route = ROUTES[routeOf(url.pathname)];
    if (!route) {
      return json(404, { error: "no such endpoint: see https://github.com/andreadellacorte/groove/tree/main/groovehub" });
    }
    if (req.method !== route.method) {
      return json(405, { error: "use " + route.method + " here" });
    }
    return await route.run(req, url, deps);
  } catch (e) {
    if (e instanceof HttpError) {
      return json(e.status, { error: e.message, ...e.extra });
    }
    // Errors only, and never a request's body, a key or a hash.
    console.error("groovehub relay:", e instanceof Error ? e.name + ": " + e.message.slice(0, 200) : "unknown error");
    return json(500, { error: "the relay hit an error: try again later" });
  }
}
