// auto-review: every report of the worker (agents/fast-grunt-worker.md) is checked by a fresh reviewer session before the lead sees it.
// The end of the worker's last message is held back, the reviewer runs, and its verdict is added below the report.
// The trial: when the lead ends its turn, no job is running and something was found out or written since the user's last message, it has
// answered. The answer goes out at once, with a line that says so, and a fresh worker makes the change it recommends, unless somebody
// already did. Its report wakes the lead up. AUTO_TRIAL=hold keeps the end of the answer back instead, for runs that end with the answer.
import { spawn } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const env = process.env;
const LEAD = "orchestrator", WORKER = "fast-grunt-worker", REVIEWER = "reviewer", MODEL = env.AUTO_REVIEW_MODEL || "desktop/muse-glimmer-1.5-30b#xhigh";
const BIN = env.AUTO_REVIEW_BIN || join(homedir(), ".local/lib64/node_modules/@opencode/cli/bin/opencode.exe");
const CAP = Number(env.AUTO_REVIEW_CAP_MS || 25 * 60e3), TRIAL_CAP = Number(env.AUTO_TRIAL_CAP_MS || 45 * 60e3), TRIALS = 3, HOLD = env.AUTO_TRIAL === "hold", BEAT = Number(env.AUTO_REVIEW_BEAT_MS || 10e3);
const HEAD = "\n\nREVIEW (a second agent checked this report before it was sent to you):\n";
// a worker that sees reviews in its history starts to write its own ("VERDICT: HOLDS") below its next report
const noReview = (t) => { const i = t.indexOf("REVIEW (a second agent"); return i < 0 ? t : t.slice(0, i).trimEnd(); };
// the user has to know that the answer is still being tried; the lead does not see this line in its history, or it would write it itself
const TRYING = "\n\n*(A worker checks now whether this was tried. If not, it tries it in a copy, and the result follows here.)*";
const noTrying = (t) => t.replaceAll(TRYING, "");
const NONE = "none, the reviewer did not finish. Nobody has checked this report.";

const text = (c) => typeof c === "string" ? c : (c ?? []).map((p) => p?.text ?? "").join("\n");
const clean = (t) => t.replace(/<system-update>[\s\S]*?<\/system-update>/g, "").replace(/^\s*((§\d+§|<!--[^>]*-->)\s*)+/, "").replace(/^You are a subagent spawned by another session\.\s*/, "").trim();
// what the lead wrote, not what the harness adds to the same session
const isOrder = (t) => t && !/^(<|Note from the serving layer|Instructions from: \/|\[dropped |Go on\.$|A worker tried the change that your answer recommends)/.test(t);
const isReport = (t) => /\bANSWER\b/.test(t) || t.trim().length > 600;
const prompt = (orders, report) => "Review this report before it goes to the lead model that ordered the job.\n\n<order>\n" +
  orders.join("\n\n--- later, in the same session ---\n\n") + "\n</order>\n\n<report>\n" + report + "\n</report>\n";

const trialPrompt = (answer, files, earlier) => `Another agent is about to hand over the answer below. If it recommends a change, somebody has to make that change and see what comes of it before anyone relies on it. That is your job.

- Read the answer${files.length ? " and the files it wrote" : ""}: what exactly does it recommend to change?
- Nothing: begin ANSWER with NO CHANGE, and you are done.
- It names a run with exactly this change: look at that run yourself, at its files, its log and its picture. If they show what the answer says, begin ANSWER with ALREADY TRIED, and you are done.
- Otherwise make the change in a copy of your own, run it and look where the answer looked. If the answer says that this cannot be done, find a way yourself. Begin ANSWER with TRIED, or with NOT MANAGED if you never got to see the result. Then report everything that is there with the change, also what looks wrong or unfinished, and the same without the change.

Leave the answer and its files as they are.

<answer>
${answer}
</answer>
${files.length ? "\nFiles it wrote:\n" + files.map((f) => "- " + f).join("\n") + "\n" : ""}${earlier.length ? "\nEarlier trials for this answer:\n\n" + earlier.join("\n\n---\n\n") + "\n" : ""}`;
const trialNote = (report) => "A worker tried the change that your answer recommends, in a copy of its own. Its report:\n\n" + report +
  "\n\nCorrect your answer where this contradicts it, in the file too. If nothing has to be corrected, end your turn.";
// quirk-guard's id: sorts after the messages that are already there
let lastTs = 0, seq = 0;
const ascendingId = () => { const t = Date.now(); if (t !== lastTs) { lastTs = t; seq = 0; } seq++;
  const b = BigInt.asUintN(48, BigInt(t) * 0x1000n + BigInt(seq)).toString(16).padStart(12, "0"); return "msg_" + b + Array.from({ length: 14 }, () => "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"[Math.floor(Math.random() * 62)]).join(""); };

// a session of its own; done = the part of its last message that pick() returns, or null
const running = new Set();
process.on("exit", () => { for (const s of running) s(); });
function launch(agent, title, prompt, cwd, cap, extra, pick) {
  const e = Object.fromEntries(Object.entries(env).filter(([k]) => !k.startsWith("OPENCODE")));
  const p = spawn(BIN, ["run", "--standalone", "--auto", "--format", "json", "--title", title, "--agent", agent, "-m", MODEL, prompt],
    { cwd, env: { ...e, XDG_DATA_HOME: join(homedir(), ".local", "share", "auto-review", "data"), ...extra }, stdio: ["ignore", "pipe", "ignore"], detached: true });
  const stop = () => { try { process.kill(-p.pid, "SIGTERM"); } catch {} };
  running.add(stop);
  const done = new Promise((res0) => {
    const res = (v) => { running.delete(stop); res0(v); };
    let buf = "", last = "", timer = setTimeout(() => { stop(); res(null); }, cap);
    p.stdout.on("data", (b) => {
      buf += b; let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        try { const j = JSON.parse(buf.slice(0, i)); if (j.type === "text") last = j.part?.text ?? last; } catch {}
        buf = buf.slice(i + 1);
      }
    });
    p.on("error", () => { clearTimeout(timer); res(null); });
    p.on("close", () => { clearTimeout(timer); res(pick(clean(last))); });
  });
  return { done, stop };
}
const review = (orders, report, cwd) => launch(REVIEWER, "review", prompt(orders, report), cwd, CAP, { AUTO_REVIEW: "off" }, (t) => { const i = t.lastIndexOf("VERDICT:"); return i >= 0 ? t.slice(i).trim() : null; });
// the trial's report is reviewed like every other one: the child runs with this plugin on
const trial = (answer, files, earlier, cwd) => launch(WORKER, "trial", trialPrompt(answer, files, earlier), cwd, TRIAL_CAP, {}, (t) => t || null);

export default {
  id: "auto-review",
  setup: async (context) => {
    const session = context?.session;
    if (env.AUTO_REVIEW === "off" || typeof session?.hook !== "function") return async () => {};
    const dir = join(homedir(), ".local", "share", "auto-review");
    const log = (r) => { try { mkdirSync(dir, { recursive: true }); appendFileSync(join(dir, "reviews.jsonl"), JSON.stringify({ ts: new Date().toISOString(), ...r }) + "\n"); } catch {} };
    const agent = new Map(), orders = new Map(), leads = new Map();
    const lead = (id) => leads.get(id) ?? leads.set(id, { closed: new Set(), files: new Set(), running: 0, trials: [], asked: null, news: false, trying: false }).get(id);
    // which jobs still run, and which files the lead wrote; both are remembered, because old messages are dropped from the history later
    const readLead = (sid, M) => {
      const L = lead(sid), open = new Map(), names = new Map();
      // a new message of the user starts a new answer: earlier files and trials belong to the one before
      const asks = M.map((m, i) => m.role === "user" && isOrder(clean(text(m.content))) ? i : -1).filter((i) => i >= 0), at = asks.at(-1) ?? -1, asked = at < 0 ? L.asked : clean(text(M[at].content));
      if (asked !== L.asked) { L.asked = asked; L.files.clear(); L.trials = []; L.news = false; }
      for (const [i, m] of M.entries()) {
        for (const c of m.tool_calls ?? []) { const n = c.function?.name, a = c.function?.arguments ?? ""; names.set(c.id, n);
          if (i < at) continue;
          if (n === "write" || n === "edit") try { const p = JSON.parse(a); L.files.add(p.path ?? p.filePath); } catch {}
          if (n === "execute") for (const f of a.replaceAll('\\"', '"').matchAll(/tools\.(?:write|edit)\(\{\s*path:\s*"([^"$]+)"/g)) L.files.add(f[1]); }
        const t = text(m.content);
        if (m.role === "tool") { const id = t.match(/^\W*(?:§\d+§\s*)?The subagent is working in the background \(sessionID: (\w+)\)/)?.[1]; if (id) open.set(m.tool_call_id, id); }
        if (m.role === "user") for (const f of t.matchAll(/<background-result kind="subagent" sessionID="(\w+)"([^>]*)>/g)) for (const [c, id] of open) if (id === f[1]) { L.closed.add(c); open.delete(c); if (i > at && !/"cancelled"/.test(f[2])) L.news = true; }
      }
      L.running = [...open.keys()].filter((c) => !L.closed.has(c)).length;
      if (L.files.size) L.news = true;
    };
    // the change is made and the lead hears of it, unless there was nothing to try
    const tryIt = async (sid, L, answer, files) => {
      const t0 = Date.now(); L.trying = true;
      L.job = trial(answer, files, L.trials, context?.location?.directory ?? process.cwd());
      const rep = await L.job.done; L.trying = false;
      const word = rep?.match(/ANSWER[^A-Za-z]*(NO CHANGE|ALREADY TRIED|NOT MANAGED|TRIED)/)?.[1] ?? null, tell = rep && !["NO CHANGE", "ALREADY TRIED"].includes(word);
      if (rep) L.trials.push(rep);
      log({ type: "trial", session: sid, minutes: +((Date.now() - t0) / 6e4).toFixed(1), word, told: !!tell, files, answer, report: rep });
      if (tell) await session.synthetic({ sessionID: sid, id: ascendingId(), text: trialNote(rep), delivery: "steer" });
    };
    await session.hook("context", async (d) => { if (d.agent) agent.set(d.sessionID, d.agent); });
    await session.hook("http.request", async (d) => {
      try {
        const send = (body) => { const headers = new Headers(d.request.headers); headers.delete("content-length"); d.request = new Request(d.request.url, { method: d.request.method, headers, body: JSON.stringify(body), signal: d.request.signal }); };
        if (d.kind === "primary" && agent.get(d.sessionID) === LEAD) {
          const raw = await d.request.clone().text(), body = JSON.parse(raw);
          if (raw.includes(JSON.stringify(TRYING).slice(1, -1))) { for (const m of body.messages ?? []) if (m.role === "assistant") { if (typeof m.content === "string") m.content = noTrying(m.content); else for (const p of m.content ?? []) if (typeof p?.text === "string") p.text = noTrying(p.text); } send(body); }
          return readLead(d.sessionID, body.messages ?? []);
        }
        if (d.kind !== "primary" || agent.get(d.sessionID) !== WORKER) return;
        const O = orders.get(d.sessionID) ?? orders.set(d.sessionID, new Set()).get(d.sessionID);
        const body = JSON.parse(await d.request.clone().text()); let cut = false;
        const strip = (o, k) => { if (typeof o[k] !== "string") return; const t = noReview(o[k]); if (t !== o[k]) { o[k] = t; cut = true; } };
        for (const m of body.messages ?? []) if (m.role === "assistant") { strip(m, "content"); if (Array.isArray(m.content)) for (const p of m.content) if (p) strip(p, "text"); }
        if (cut) send(body);
        for (const m of body.messages ?? []) if (m.role === "user" && !(O.size && Array.isArray(m.content) && m.content.some((p) => p?.type === "image_url"))) { const t = clean(text(m.content)); if (isOrder(t)) O.add(t); }
      } catch (e) { log({ type: "error", where: "request", error: String(e?.stack ?? e).slice(0, 500) }); }
    });
    await session.hook("http.response", async (d) => {
      const isLead = agent.get(d.sessionID) === LEAD;
      if (d.kind !== "primary" || !(isLead || agent.get(d.sessionID) === WORKER) || !d.response?.ok || !d.response.body) return;
      const reader = d.response.body.getReader(), dec = new TextDecoder(), enc = new TextEncoder(), sid = d.sessionID;
      let buf = "", said = "", calls = 0, held = "", hold = false, fin = null, job = null, first = null, gone = false;
      const stream = new ReadableStream({
        async start(ctrl) {
          const put = (s) => { if (s) ctrl.enqueue(enc.encode(s)); };
          const line = (l) => {  // one line of the stream, with its line end
            let j = null; if (l.startsWith("data: {")) try { j = JSON.parse(l.slice(6)); } catch {}
            const c = j?.choices?.[0]; first ??= j;
            if (c?.delta?.tool_calls?.length) calls++;
            if (c?.finish_reason && !hold) {
              hold = true; fin = c.finish_reason;
              if (c.delta?.content) { said += c.delta.content; put("data: " + JSON.stringify({ ...j, usage: undefined, choices: [{ ...c, finish_reason: null }] }) + "\n\n"); c.delta.content = ""; l = "data: " + JSON.stringify(j) + "\n"; }
            } else if (c?.delta?.content) said += c.delta.content;
            if (hold) held += l; else put(l);
          };
          try {
            for (;;) {
              const r = await reader.read(); if (r.done) break;
              buf += dec.decode(r.value, { stream: true }); let i;
              while ((i = buf.indexOf("\n")) >= 0) { const l = buf.slice(0, i + 1); buf = buf.slice(i + 1); line(l); }
            }
            if (buf) line(buf);
            const L = isLead && lead(sid);
            if (isLead && fin === "stop" && !calls && clean(said) && !L.running && !L.trying && L.trials.length < TRIALS && (HOLD || L.news)) {
              const files = [...L.files].filter((f) => f && existsSync(f)), answer = clean(noTrying(said));
              if (HOLD) {
                const beat = setInterval(() => { try { put(": trial running\n\n"); } catch {} }, BEAT);
                job = { stop: () => L.job?.stop() };
                await tryIt(sid, L, answer, files); clearInterval(beat); if (gone) return;
              } else {
                put("data: " + JSON.stringify({ id: first?.id, object: first?.object, created: first?.created, model: first?.model, choices: [{ index: 0, delta: { content: TRYING }, finish_reason: null }] }) + "\n\n");
                tryIt(sid, L, answer, files).catch((e) => log({ type: "error", where: "trial", error: String(e?.stack ?? e).slice(0, 500) }));
              }
            } else if (!isLead && fin === "stop" && !calls && isReport(said)) {  // "length" = cut off, the worker goes on
              const O = [...(orders.get(sid) ?? [])], t0 = Date.now(), beat = setInterval(() => { try { put(": review running\n\n"); } catch {} }, BEAT);
              const rep = noReview(clean(said));
              job = review(O, rep, context?.location?.directory ?? process.cwd());
              const v = await job.done; clearInterval(beat); if (gone) return;
              log({ type: "review", session: sid, minutes: +((Date.now() - t0) / 6e4).toFixed(1), verdict: v?.match(/VERDICT:\W*([A-Z]+)/)?.[1] ?? null, orders: O, report: rep, review: v });
              put("data: " + JSON.stringify({ id: first?.id, object: first?.object, created: first?.created, model: first?.model, choices: [{ index: 0, delta: { content: HEAD + (v ?? NONE) }, finish_reason: null }] }) + "\n\n");
            }
            put(held); ctrl.close();
          } catch (e) { if (gone) return; log({ type: "error", where: "response", error: String(e?.stack ?? e).slice(0, 500) }); try { ctrl.error(e); } catch {} }
        },
        cancel(reason) { gone = true; job?.stop(); try { reader.cancel(reason); } catch {} },
      });
      d.response = new Response(stream, { status: d.response.status, statusText: d.response.statusText, headers: d.response.headers });
    });
    return async () => { for (const s of running) s(); };
  },
};
