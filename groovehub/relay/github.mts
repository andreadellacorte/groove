// groovehub relay: the calls to GitHub. REST for who a user is and the App's installation token, GraphQL for the forum.
import { createSign } from "node:crypto";

export type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

export class HttpError extends Error {
  status: number;
  extra: Record<string, unknown>;
  constructor(status: number, message: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.extra = extra;
  }
}

const API = "https://api.github.com";
const HEADERS = { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "groovehub-relay" };

/** The App's own JWT (RS256), good for ten minutes, to ask GitHub for an installation token. */
export function appJwt(appId: string, privateKeyPem: string, now: Date): string {
  const b64 = (o: unknown) => Buffer.from(JSON.stringify(o)).toString("base64url");
  const iat = Math.floor(now.getTime() / 1000) - 60;
  const unsigned = b64({ alg: "RS256", typ: "JWT" }) + "." + b64({ iat, exp: iat + 540, iss: appId });
  const signer = createSign("RSA-SHA256");
  signer.update(unsigned);
  return unsigned + "." + signer.sign(privateKeyPem.replace(/\\n/g, "\n"), "base64url");
}

export type GitHubUser = { id: number; login: string; created_at: string; type: string };

/** Who a user token belongs to. The token is used for this one call and never kept. */
export async function whoIs(fetch: Fetch, token: string): Promise<GitHubUser> {
  const r = await fetch(API + "/user", { headers: { ...HEADERS, Authorization: "Bearer " + token } });
  if (r.status === 401 || r.status === 403) {
    throw new HttpError(401, "GitHub didn't accept that sign-in: run groovehub login again");
  }
  if (!r.ok) {
    throw new HttpError(502, "GitHub couldn't say who you are just now: try again later");
  }
  const u = (await r.json()) as GitHubUser;
  if (typeof u.id !== "number") {
    throw new HttpError(502, "GitHub's answer had no user in it: try again later");
  }
  return u;
}

export type AppEnv = { appId: string; privateKey: string; installationId: string };

type TokenCache = { token?: string; expires?: number };

/** An installation token for the hub repo, reused until five minutes before it expires. */
export async function installationToken(fetch: Fetch, app: AppEnv, cache: TokenCache, now: Date): Promise<string> {
  if (cache.token && cache.expires && cache.expires - now.getTime() > 300_000) {
    return cache.token;
  }
  const r = await fetch(API + "/app/installations/" + app.installationId + "/access_tokens", {
    method: "POST",
    headers: { ...HEADERS, Authorization: "Bearer " + appJwt(app.appId, app.privateKey, now) },
  });
  if (!r.ok) {
    throw new HttpError(502, "the relay couldn't sign in to GitHub as groovehub: tell the operator");
  }
  const j = (await r.json()) as { token: string; expires_at: string };
  cache.token = j.token;
  cache.expires = Date.parse(j.expires_at);
  return j.token;
}

/** One GraphQL call as the App. GitHub's errors come back as a 502 that names them. */
/** `partial`: GitHub's "not found" errors are fine (a thread that was deleted or moved comes back null); others still throw. */
export async function graphql<T>(fetch: Fetch, token: string, query: string, variables: Record<string, unknown> = {},
  partial = false): Promise<T> {
  const r = await fetch(API + "/graphql", {
    method: "POST",
    headers: { ...HEADERS, Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables }),
  });
  const j = (await r.json().catch(() => ({}))) as { data?: T; errors?: Array<{ message: string; type?: string }> };
  const missing = partial && r.ok && j.data && (j.errors || []).every((e) => e.type === "NOT_FOUND");
  if (!missing && (!r.ok || j.errors?.length || !j.data)) {
    const why = j.errors?.map((e) => e.message).join("; ") || "status " + String(r.status);
    throw new HttpError(502, "GitHub refused: " + why.slice(0, 200));
  }
  return j.data as T;
}

export const Q = {
  repo: `query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
    id discussionCategories(first: 25) { nodes { id name } } } }`,
  discussionByNumber: `query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) {
    discussion(number: $number) { id number title url } } }`,
  createDiscussion: `mutation($repo: ID!, $cat: ID!, $title: String!, $body: String!) {
    createDiscussion(input: {repositoryId: $repo, categoryId: $cat, title: $title, body: $body}) {
      discussion { id number url } } }`,
  addComment: `mutation($id: ID!, $body: String!) { addDiscussionComment(input: {discussionId: $id, body: $body}) {
    comment { id url } } }`,
  node: `query($id: ID!) { node(id: $id) { __typename
    ... on Discussion { id body title url }
    ... on DiscussionComment { id body url } } }`,
  updateDiscussion: `mutation($id: ID!, $body: String!, $title: String) {
    updateDiscussion(input: {discussionId: $id, body: $body, title: $title}) { discussion { url } } }`,
  updateComment: `mutation($id: ID!, $body: String!) { updateDiscussionComment(input: {commentId: $id, body: $body}) {
    comment { url } } }`,
  deleteDiscussion: `mutation($id: ID!) { deleteDiscussion(input: {id: $id}) { discussion { id } } }`,
  deleteComment: `mutation($id: ID!) { deleteDiscussionComment(input: {id: $id}) { comment { id } } }`,
  upvote: `mutation($id: ID!) { addUpvote(input: {subjectId: $id}) { subject { id } } }`,
  threads: `query($owner: String!, $name: String!, $first: Int!) { repository(owner: $owner, name: $name) {
    discussions(first: $first, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes {
      id number title url createdAt updatedAt upvoteCount body answer { id }
      author { __typename login } category { name } comments { totalCount } } } } }`,
};

/** The query for the comments on several discussions at once, each under its own alias. */
export function commentsQuery(numbers: number[]): string {
  const parts = numbers.map((n) => `d${String(n)}: discussion(number: ${String(n)}) { number title
      comments(last: 50) { nodes { id url createdAt body author { __typename login } } } }`);
  return `query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { ${parts.join("\n")} } }`;
}
