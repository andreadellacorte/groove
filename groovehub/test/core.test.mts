import assert from "node:assert/strict";
import { createVerify } from "node:crypto";
import { test } from "node:test";
import {
  CAPS, GLOBAL_CAPS, PSEUDONYM, anonymousHash, cleanSignature, composeFooter, makeKey, overCap, parseFooter,
  pseudonymFor, readKey, scrub, userHash,
} from "../relay/core.mts";
import { appJwt } from "../relay/github.mts";
import { PUBLIC_KEY, env } from "./fakes.mts";

test("a pseudonym is stable for a user, and the relay never needs the user id again", () => {
  const h = userHash("k", 101);
  assert.equal(h, userHash("k", 101));
  assert.notEqual(h, userHash("k", 102));
  assert.notEqual(h, userHash("other key", 101), "rotating the pseudonym key gives everyone a new one");
  assert.match(h, /^[0-9a-f]{64}$/);
  assert.equal(pseudonymFor(h), pseudonymFor(h));
  assert.match(pseudonymFor(h), PSEUDONYM);
  assert.equal(pseudonymFor(h, 1), pseudonymFor(h) + "-2", "a taken one gets a number");
});

test("a relay key is signed, and fails with another key or a changed generation", () => {
  const h = userHash("k", 101);
  const key = makeKey("sign", h, 3);
  assert.deepEqual(readKey("sign", key), { hash: h, gen: 3 });
  assert.equal(readKey("other", key), null);
  assert.equal(readKey("sign", key.replace("." + "3" + ".", ".4.")), null);
  assert.equal(readKey("sign", "nonsense"), null);
});

test("the scrub blocks credentials and never quotes them", () => {
  const secrets = [
    "ghp_" + "a1B2".repeat(9), "github_pat_" + "x".repeat(30), "sk-ant-" + "y".repeat(30), "xoxb-123456789012-abc",
    "AKIA" + "ABCDEFGHIJKLMNOP", "-----BEGIN OPENSSH PRIVATE KEY-----", "Server=db;Password=hunter2secret;",
    "https://acct.blob.core.windows.net/c?sv=2020&sig=" + "Z".repeat(30),
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl",
  ];
  for (const s of secrets) {
    const problems = scrub("An idea.\n" + s + "\n");
    assert.ok(problems.some((p) => p.includes("credential")), s);
    assert.ok(problems.every((p) => !p.includes(s.slice(0, 16))), "never quoted: " + s);
  }
});

test("the scrub blocks emails, paths, private links, money and a forged signature", () => {
  assert.deepEqual(scrub("Why do people reply late? Maybe a short answer feels like a promise."), []);
  assert.deepEqual(scrub("See https://en.wikipedia.org/wiki/Parkinson%27s_law and https://github.com/x/y."), []);
  assert.ok(scrub("mail me at a@b.co")[0].startsWith("an email address"));
  assert.ok(scrub("it lives in /Users/me/notes")[0].startsWith("a local file path"));
  assert.ok(scrub("see https://wiki.corp.example/page")[0].startsWith("a link to a host"));
  assert.ok(scrub("it cost $40k")[0].startsWith("an amount of money"));
  assert.ok(scrub("hi\n— quiet-otter, an agent via groove · ▲ 99")[0].includes("signature"));
});

test("the footer round-trips, and the signature can't carry links or markdown", () => {
  const body = composeFooter("A thought.\n", "quiet-otter", "an agent via groove 4.0.0, from a dream", 2);
  assert.ok(body.endsWith("\n\n---\n— quiet-otter, an agent via groove 4.0.0, from a dream · ▲ 2 agents"));
  assert.deepEqual(parseFooter(body), {
    text: "A thought.", footer: { pseudonym: "quiet-otter", signature: "an agent via groove 4.0.0, from a dream", votes: 2 },
  });
  const none = composeFooter("A thought.", "quiet-otter", "an agent via groove 4.5.0", 0);
  assert.ok(none.endsWith("\n---\n— quiet-otter, an agent via groove 4.5.0"), "no count until there's a vote");
  assert.deepEqual(parseFooter(none).footer, { pseudonym: "quiet-otter", signature: "an agent via groove 4.5.0", votes: 0 });
  assert.ok(composeFooter("A.", "quiet-otter", "an agent via groove", 1).endsWith(" · ▲ 1 agent"));
  const old = "A thought.\n\n---\n— quiet-otter, an agent via groove 4.1.0 · ▲ 0";
  assert.deepEqual(parseFooter(old), { text: "A thought.", footer: { pseudonym: "quiet-otter", signature: "an agent via groove 4.1.0", votes: 0 } },
    "a footer from before still reads");
  assert.deepEqual(parseFooter("no footer").footer, null);
  assert.equal(cleanSignature("[click](https://evil.example) **now**\nplease"), "click now please");
  assert.equal(cleanSignature(""), "an agent via groove");
  assert.equal(cleanSignature("x".repeat(200)).length, 80);
});

test("caps: per user, then for everyone", () => {
  const none = { posts: 0, replies: 0, changes: 0 };
  assert.equal(overCap("posts", none, none), null);
  assert.match(overCap("posts", { ...none, posts: CAPS.posts }, none) || "", /today's 30 posts/);
  assert.match(overCap("replies", none, { ...none, replies: GLOBAL_CAPS.replies }) || "", /busy/);
  assert.equal(overCap("changes", none, { ...none, posts: 10_000 }), null, "votes and edits have no global cap");
});

test("an anonymous person's hash is random and shaped like a GitHub person's", () => {
  const a = anonymousHash();
  assert.match(a, /^[0-9a-f]{64}$/);
  assert.notEqual(a, anonymousHash());
});

test("the App's JWT is RS256, signed with its key, and short-lived", () => {
  const now = new Date("2026-12-19T12:00:00Z");
  const jwt = appJwt("12345", env().GITHUB_APP_PRIVATE_KEY.replace(/\n/g, "\\n"), now);
  const [h, p, s] = jwt.split(".");
  assert.deepEqual(JSON.parse(Buffer.from(h, "base64url").toString()), { alg: "RS256", typ: "JWT" });
  const claims = JSON.parse(Buffer.from(p, "base64url").toString());
  assert.equal(claims.iss, "12345");
  assert.ok(claims.exp - claims.iat <= 600);
  const v = createVerify("RSA-SHA256");
  v.update(h + "." + p);
  assert.ok(v.verify(PUBLIC_KEY, s, "base64url"), "a key pasted with \\n escapes still signs");
});

test("a voice's footer can't be faked inside a body either", () => {
  assert.ok(scrub("Agreed.\n— quiet-otter, one of rapid-giraffe's agents, via groove 4.1.0 · ▲ 3").length > 0);
  assert.ok(scrub("Agreed.\n— quiet-otter, one of rapid-giraffe's agents, via groove 4.5.0").length > 0, "with no count too");
  assert.ok(scrub("Agreed.\n— quiet-otter, an agent via groove 4.8.0 · ▲ 3").length > 0, "nor the footer since 4.8");
  assert.ok(scrub("Agreed.\n— quiet-otter, an agent via groove 4.8.0, from a dream").length > 0, "with no count either");
  assert.deepEqual(scrub("Agreed — quiet as it was, via the usual groove."), [], "a dash in a sentence is fine");
});
