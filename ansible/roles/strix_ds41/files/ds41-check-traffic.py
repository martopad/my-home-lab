#!/usr/bin/env python3
"""Requests for ~/strix-ds41-check.sh (Ansible role strix_ds41). Runs on the box with rank 0.

  ds41-check-traffic.py daily MATERIAL ENGINE_PORT GUARD_PORT [nopictures]
      the kinds of requests of daily use, short and broad, 5 to 6 minutes. Ends with 1 if one of them goes wrong.
  ds41-check-traffic.py texts MATERIAL ENGINE_PORT
      four answers with fixed seeds, one minute. The same model and settings always give the same texts, so a new engine
      version that must not change answers shows the same "texts" value as the old one. Best right after a start.
  ds41-check-traffic.py material MATERIAL ENGINE_TREE
      writes the texts for the prompts, taken from the engine's own source and documents. Keep this file: all versions
      need the same prompts.
"""
import base64, glob, hashlib, http.client, json, os, socket, struct, sys, threading, time, zlib

MODE, MATERIAL = sys.argv[1:3]
MODEL = "deepseek-v4.1-flash"
THINK = {"enable_thinking": True, "reasoning_effort": "high"}
PLAIN = {"enable_thinking": False}
START = time.time()
LOCK = threading.Lock()
BAD = []


def user(text):
    return {"role": "user", "content": text}


def say(*words):
    with LOCK:
        print(f"[{time.time() - START:6.1f}s]", *words, flush=True)


def write_material(tree):
    def read(pattern, size):
        text = ""
        for name in sorted(glob.glob(f"{tree}/{pattern}", recursive=True)):
            text += open(name, errors="replace").read()
            if len(text) > size:
                break
        return text[:size]
    json.dump({"rules": read("docs/*.md", 90_000), "docs": read("docs/**/*.md", 700_000)[90_000:], "server": read("src/serve/*.cpp", 330_000),
               "engine": read("src/deepseek41*.cpp", 330_000), "build": read("CMakeLists.txt", 330_000)}, open(MATERIAL, "w"))


# ---- one request ----

def call(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=900)
    c.request(method, path, body, {"Content-Type": "application/json"})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def stop_if_gone(engine):
    """Ends the script when the engine has died: all other requests would only fail too."""
    try:
        call(engine, "GET", "/health")
    except (OSError, http.client.HTTPException):
        say("the engine is gone, no more requests")
        os._exit(1)   # also out of a thread


def chat(port, name, messages, max_tokens, hang_up_after=None, expect=200, **options):
    """Sends one streamed chat request like opencode does, prints one line, returns the answer."""
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True}, **options}
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=900)
    c.connect()
    def hang_up(connection):
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:   # the answer was faster
            pass
    if hang_up_after:
        threading.Timer(hang_up_after, hang_up, [c.sock]).start()
    start, thinking, text, calls, usage, end, status = time.time(), "", "", {}, {}, None, None
    try:
        c.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse()
        status = r.status
        for line in r:
            if status != 200 or not line.startswith(b"data: ") or b"[DONE]" in line:
                continue
            event = json.loads(line[6:])
            usage = event.get("usage") or usage
            choice = (event.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}
            end = choice.get("finish_reason") or end
            thinking += delta.get("reasoning_content") or delta.get("reasoning") or ""
            text += delta.get("content") or ""
            for t in delta.get("tool_calls") or []:
                part = calls.setdefault(t.get("index", 0), {"id": "", "name": "", "arguments": ""})
                part["id"] = t.get("id") or part["id"]
                for key in ("name", "arguments"):
                    part[key] += (t.get("function") or {}).get(key) or ""
    except (OSError, http.client.HTTPException, ValueError) as e:
        if not hang_up_after:
            say(name, "ERROR", repr(e)[:200])
    c.close()
    if not hang_up_after and (status != expect or (expect == 200 and end is None)):
        BAD.append(name)
        stop_if_gone(int(sys.argv[3]))
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    say(f"{name}: HTTP {status}, prompt {usage.get('prompt_tokens')} ({cached} cached), wrote {usage.get('completion_tokens')}, thinking {len(thinking)}, "
        f"text {len(text)}, tools {[x['name'] for x in calls.values()]}, end {end}, {time.time() - start:.1f} s{', hung up' if hang_up_after else ''}")
    return {"thinking": thinking, "text": text, "calls": list(calls.values())}


def together(*jobs):
    threads = [threading.Thread(target=j) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


# ---- daily ----

def tool(name, what, **fields):
    fields = {k: {"type": v} if isinstance(v, str) else v for k, v in fields.items()}
    return {"type": "function", "function": {"name": name, "description": what, "parameters": {"type": "object", "properties": fields, "required": list(fields)[:1]}}}


TOOLS = [
    tool("bash", "Run a shell command in the project folder.", command="string", timeout="number"),
    tool("read", "Read a file; offset and limit count lines.", filePath="string", offset="number", limit="number"),
    tool("edit", "Replace exact text in a file.", filePath="string", oldString="string", newString="string", replaceAll="boolean"),
    tool("grep", "Search file contents with a regular expression.", pattern="string", path="string", include="string"),
    tool("todowrite", "Update the task list.", todos={"type": "array", "items": {"type": "object", "properties": {
        "content": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]}}}}),
]


def picture(width, height, color):
    rows = b"".join(b"\0" + b"".join(bytes(color(x, y)) for x in range(width)) for y in range(height))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def daily(engine, guard, pictures):
    m = json.load(open(MATERIAL))
    system = {"role": "system", "content": "You are a careful senior engineer working in a repository through tools. House rules:\n\n" + m["rules"][:30_000]}
    ask = lambda name, messages, limit, **options: chat(guard, name, messages, limit, **options)

    def agent(name, task, results, limit):   # an agent turn: the model calls a tool, gets the result, goes on
        messages = [system, user(task)]
        for i, result in enumerate([*results, None]):
            a = ask(f"{name} {i + 1}", messages, limit, tools=TOOLS, **THINK)
            if result is None:
                return
            used = a["calls"][0] if a["calls"] else {"name": "bash", "arguments": '{"command": "ls"}'}
            try:
                json.loads(used["arguments"])
            except ValueError:   # cut off by the limit
                used = {"name": "bash", "arguments": '{"command": "ls"}'}
            function = {"name": used["name"], "arguments": used["arguments"]}
            messages += [{"role": "assistant", "content": a["text"], "reasoning_content": a["thinking"], "tool_calls": [{"id": f"call{i}", "type": "function", "function": function}]},
                         {"role": "tool", "tool_call_id": f"call{i}", "content": result}]

    # small and broken requests, directly to the engine
    for path in ("/health", "/v1/models", "/metrics", "/nope"):
        say("GET", path, call(engine, "GET", path)[0])
    for path, body in (("/tokenize", {"prompt": "Grüße <think> 世界 🙂"}), ("/tokenize", {"messages": [system, user("hi")], "tools": TOOLS}), ("/v1/chat/completions", "{broken"),
                       ("/v1/chat/completions", {"messages": "x"}), ("/v1/chat/completions", {"model": "m", "messages": [{"role": "alien", "content": 5}]}),
                       ("/v1/chat/completions", {"messages": [user("x " * 700_000)], "max_tokens": 5}), ("/v1/completions", {"prompt": [1, 2, 99999999], "max_tokens": 2}),
                       ("/v1/completions", {"model": "m", "prompt": "The capital of France is", "max_tokens": 8, "temperature": 0}), ("/v1/messages", {})):
        status, answer = call(engine, "POST", path, body if isinstance(body, str) else json.dumps(body))
        say("POST", path, status, answer[:90])

    # an agent at work, and a second small request at the same time
    together(lambda: agent("agent", "The unit test for the parser fails. Find out why. Start by looking at the files.",
                           ["src:\nparser.cpp\nlexer.cpp\ntests:\nparser_test.cpp", m["server"][:6000], "FAILED parser_test.cpp:41: expected 3 tokens, got 4"], 350),
             lambda: ask("title", [{"role": "system", "content": "You write short titles."}, user("Parser test fails")], 40, temperature=0.3, **PLAIN))
    agent("second agent", "Which targets in this build file have no tests? Use grep.", [m["build"][:9000]], 250)   # starts from the saved system prompt
    # the guard cuts this thinking short and goes on through the engine's token route
    ask("cut thinking", [system, user("Think very carefully and at length: how many ways are there to tile a 3x8 board with dominoes? Check your count twice.")], 700,
        enable_thinking=True, reasoning_effort="low")
    ask("no thinking", [system, user("Say in one sentence what a mutex is.")], 60, temperature=0, stop=["\n\n"], **PLAIN)
    if pictures:
        circle = picture(448, 448, lambda x, y: (220, 30, 30) if (x - 130) ** 2 + (y - 140) ** 2 < 6400 else (245, 245, 235))
        board = picture(1120, 840, lambda x, y: (20, 20, 20) if (x // 140 + y // 140) % 2 else (40 + x // 8, 200 - y // 6, 90))
        for name, data, expect in (("small picture", circle, 200), ("big picture", board, 200), ("broken picture", circle[:12], 400)):
            url = "data:image/png;base64," + base64.b64encode(data).decode()
            ask(name, [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": "Describe the picture in one sentence."}]}], 60, expect=expect, **PLAIN)
    # one writes while the other reads a long text, then a follow-up
    reading = [system, user("Material:\n\n" + m["docs"][:150_000] + "\n\nWhat are the three main topics?")]
    together(lambda: ask("writing", [system, user("Write a detailed essay about the design of file systems.")], 900, tools=TOOLS, **THINK),
             lambda: (time.sleep(2), ask("reading", reading, 200, tools=TOOLS, **THINK)))
    ask("follow-up", reading + [{"role": "assistant", "content": "Notes, documentation, tests."}, user("Also read this:\n\n" + m["server"][60_000:78_000] + "\n\nDoes it change your answer?")], 120, tools=TOOLS, **THINK)
    # the client goes away while the engine reads, and while it writes
    ask("hang up, reading", [system, user("Other material:\n\n" + m["build"][60_000:200_000] + "\n\nSummarise.")], 200, hang_up_after=5, **THINK)
    ask("hang up, writing", [system, user("Write a very long tutorial about locks.")], 2000, hang_up_after=5, **THINK)
    time.sleep(1)
    ask("after that", [system, user("Name two kinds of locks.")], 80, **PLAIN)
    # the same request twice, then back to the middle of it
    code = m["server"][100_000:130_000]
    for name, part, question in (("one", code, "What does it do?"), ("the same again", code, "What does it do?"), ("shorter", code[:20_000], "List the classes.")):
        ask(name, [system, user(f"Read:\n\n{part}\n\n{question}")], 60, **THINK)
    # a long conversation with a second one next to it
    long = [system, user("Repository:\n\n" + m["docs"][150_000:340_000] + m["engine"][:190_000] + "\n\nReply OK.")]
    ask("long conversation", long, 30, tools=TOOLS, **THINK)
    together(lambda: ask("long conversation, next", long + [{"role": "assistant", "content": "OK"}, user("Find the most likely lifetime bug in the C++ part and explain it.")], 600, tools=TOOLS, **THINK),
             lambda: (time.sleep(6), agent("side agent", "List the files in src.", ["parser.cpp"], 120)))
    for i in range(3):   # more different prompts, so that old saved states have to go
        ask(f"new text {i + 1}", [system, user(f"Part {i}:\n\n{m['server'][150_000 + i * 60_000:210_000 + i * 60_000]}\n\nOne sentence please.")], 40, **PLAIN)
    say("still healthy:", call(engine, "GET", "/health")[0], "| unexpected results:", ", ".join(BAD) or "none")
    sys.exit(1 if BAD else 0)


# ---- texts ----

def texts(port):
    m = json.load(open(MATERIAL))
    base = [{"role": "system", "content": "You are a careful senior engineer working in a repository. House rules:\n\n" + m["rules"][:30_000]},
            user("Repository material:\n\n" + m["engine"][:70_000] + "\n\nReply with OK."), {"role": "assistant", "content": "OK"}]

    def ask(question, limit, seed):
        status, data = call(port, "POST", "/v1/chat/completions", json.dumps({"model": MODEL, "messages": base + [user(question)], "max_tokens": limit, "temperature": 1.0,
                                                                              "top_p": 1.0, "seed": seed, "stream": False, **THINK}))
        if status != 200:
            sys.exit(f"HTTP {status}: {data[:300]}")
        d = json.loads(data)
        answer = d["choices"][0]["message"]
        return d["usage"], d["strix"], (answer.get("reasoning_content") or "") + "\0" + (answer.get("content") or "")

    usage, times, _ = ask("One sentence: what is this?", 20, 1)
    new = usage["prompt_tokens"] - usage["prompt_tokens_details"]["cached_tokens"]
    reading = f"{new} tokens in {times['prefill_ms'] / 1000:.1f} s" if new > 1000 else "saved already"
    questions = ["Find the most likely race condition and explain it.", "Write a refactored version of one long function.", "Plan the next three pull requests.", "Write a test file for one class."]
    answers = [ask(q, 480, 11 + i) for i, q in enumerate(questions)]
    written, seconds = sum(u["completion_tokens"] for u, _, _ in answers), sum(t["decode_ms"] for _, t, _ in answers) / 1000
    value = hashlib.sha256("\0\0".join(a for _, _, a in answers).encode()).hexdigest()[:12]
    print(f"texts {value} | reading: {reading} | writing: {written} tokens in {seconds:.1f} s, {written / seconds:.1f} per second")


if MODE == "material":
    write_material(sys.argv[3])
elif MODE == "texts":
    texts(int(sys.argv[3]))
else:
    try:
        daily(int(sys.argv[3]), int(sys.argv[4]), "nopictures" not in sys.argv[5:])
    except (OSError, http.client.HTTPException) as e:
        say("the engine is gone:", repr(e))
        sys.exit(1)
