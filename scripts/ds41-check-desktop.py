#!/usr/bin/env python3
"""Runs the DS41 engine's own tests with a memory checker and with a thread checker, before a new engine version goes live.

Only on the desktop's processor and at the lowest priority, so DS41 can stay in use. Prints PASS or FAIL.
See "Checks before a new version" in docs/local-ai/ds41.md.

  scripts/ds41-check-desktop.py [ENGINE_TREE]    default: the clone next to this repository, with its uncommitted changes
  KEEP=1 scripts/ds41-check-desktop.py           keeps the two builds in ~/.cache/ds41-check also after a PASS
"""
import concurrent.futures, os, pathlib, re, shutil, subprocess, sys, time
import xml.etree.ElementTree as xml

HERE = pathlib.Path(__file__).resolve().parent
TREE = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent.parent / "strix-halo-engine-lab").resolve()
NEEDED = HERE.parent / "ansible/roles/strix_ds41/files/ds41-needed-files.txt"   # the files that end up in our server
WORK = pathlib.Path.home() / ".cache/ds41-check"
JOBS = max(2, os.cpu_count() // 2 - 2)   # for each of the two kinds: they run at the same time
QUIET = ["nice", "-n", "19", "ionice", "-c3"]

FLAGS = {
    # accesses outside of memory blocks, use after free, undefined behaviour; a copy of zero bytes from an empty address is allowed
    "memory": "-fsanitize=address,undefined -fno-sanitize=nonnull-attribute -fno-omit-frame-pointer -D_GLIBCXX_ASSERTIONS",
    # two threads that use the same data without a rule
    "threads": "-fsanitize=thread",
}
OPTIONS = {
    "memory": {"ASAN_OPTIONS": "detect_leaks=0:detect_stack_use_after_return=1:strict_string_checks=1",
               "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1"},
    "threads": {"TSAN_OPTIONS": "second_deadlock_stack=1:history_size=4"},
}
LINK = {
    "memory": [],
    # without the checker's own C++ memory functions: some tests bring theirs, and a program cannot have both
    "threads": ["-DCMAKE_CXX_LINK_EXECUTABLE=clang <FLAGS> <CMAKE_CXX_LINK_FLAGS> <LINK_FLAGS> <OBJECTS> -o <TARGET> <LINK_LIBRARIES> -lstdc++ -lm"],
}
# Tests that fail with the checker, but not because of an error in the engine.
SKIP = {
    "memory": {
        "strix-weight-load-queue-tests": "brings some memory functions of its own, which do not fit the checker's; runs in the other part",
    },
    "threads": {
        "strix-dist-exchange-contract-tests": "always built with the memory checker; runs in the other part",
        "strix-ds41-driver-state-tests": "always built with the memory checker; runs in the other part",
        "strix-serve-json-constraint-tests": "time limits too short for the checker; threads share an exception, which the C++ library "
                                             "counts where the checker cannot see it",
        "strix-rot-lut-pack-build-cone-cache-test": "lgamma() of the C library writes a global sign that nobody reads",
        "minimax-paired-state": "races in the test's own helpers, another model",
        "minimax-continuation": "races in the test's own helpers, another model",
    },
}


def run(command, log=None, **more):
    command = [str(c) for c in command]
    if log is None:
        return subprocess.run(command, text=True, capture_output=True, **more)
    with open(log, "w") as out:
        return subprocess.run(command, text=True, stdout=out, stderr=subprocess.STDOUT, **more)


def pick(kind):
    """{test: [its programs]} for the tests that use code of our server: a test program compiles or directly includes one of the
    needed files, or a name says that it tests the cable, the loading or the web server."""
    plan = (WORK / kind / "build.ninja").read_text().replace("$\n", "")
    rule, inputs = {}, {}
    for m in re.finditer(r"^build ([^:\n]+): (\S+) ?([^\n]*)", plan, re.M):
        for out in m[1].split(" | ")[0].split():
            rule[out], inputs[out] = m[2], re.split(r" \|\|? ", m[3])[0].split()
    needed = {line.split()[1] for line in open(NEEDED)}
    stems = {pathlib.PurePath(f).name.split(".")[0] for f in needed}
    by_name = re.compile(r"dist|xport|transport|usb4|stream_link|stream_socket|communicator|handshake|lockstep|pair_|http|thread|race|queue|"
                         r"prefetch|loader|power|sampler")
    others = re.compile(r"cuda|qwen|glm|gemma|minimax|hy4|h3|ernie|inkling|nemo|muse|mimo")

    def ours(program):
        for obj in (o for o in inputs[program] if o.endswith(".o") and inputs.get(o)):
            source = pathlib.Path(inputs[obj][0])
            if source.is_relative_to(WORK / "src") and str(source.relative_to(WORK / "src")) in needed:
                return True
            for header in re.findall(r'#include "([^"]+)"', source.read_text(errors="replace") if source.exists() else ""):
                if pathlib.PurePath(header).name.split(".")[0] in stems:
                    return True
        return False

    tests = {}   # from the files of ctest: its own list leaves out programs that are not built yet
    for listing in (WORK / kind).rglob("CTestTestfile.cmake"):
        for m in re.finditer(r'^add_test\((?:\[=+\[(.*?)\]=+\]|"([^"]*)"|(\S+)) (.*)\)$', listing.read_text(), re.M):
            words = [os.path.relpath(w, WORK / kind) if w.startswith("/") else w for w in re.findall(r'"([^"]*)"', m[4])]
            tests[m[1] or m[2] or m[3]] = [w for w in words if "EXECUTABLE" in rule.get(w, "")]
    direct = {p: ours(p) for p in {p for programs in tests.values() for p in programs}}

    def wanted(test, programs):
        names = " ".join([test, *programs])
        return any(direct[p] for p in programs) or (programs and by_name.search(names) and not others.search(names))
    return {t: programs for t, programs in tests.items() if wanted(t, programs)}


def failures(kind, tests, jobs, part):
    """Runs the tests and returns those that do not pass. A test that skips itself is no failure."""
    listing, result = WORK / f"{kind}-{part}.txt", WORK / f"{kind}-{part}.xml"
    listing.write_text("\n".join(tests) + "\n")
    options = {name: f"{value}:log_path={WORK}/{kind}-reports/r:log_exe_name=1" for name, value in OPTIONS[kind].items()}
    run([*QUIET, "ctest", "--test-dir", WORK / kind, "--tests-from-file", listing, "-j", jobs, "--timeout", "240", "--output-on-failure",
         "--output-junit", result], WORK / f"{kind}-{part}.log", env={**os.environ, **options, "TMPDIR": str(WORK / f"{kind}-tmp")})
    good = set()
    for case in xml.parse(result).getroot().iter("testcase"):
        skipped = case.find("skipped")
        if case.get("status") == "run" or (skipped is not None and skipped.get("message", "").startswith("SKIP_")):
            good.add(case.get("name"))
    return [t for t in tests if t not in good]


def reports(kind):
    """{program: first lines} of everything the checker reported, also in tests that pass nevertheless"""
    return {r.name[2:].rsplit(".", 1)[0]: r.read_text(errors="replace") for r in sorted((WORK / f"{kind}-reports").iterdir())}


def check(kind):
    """Builds the test programs and runs the tests. Returns ({test: [its programs]}, tests that do not pass)."""
    start = time.time()
    for folder in ("tmp", "reports"):   # the two kinds must not share temporary files
        (WORK / f"{kind}-{folder}").mkdir()
    flags = f"-O1 -gline-tables-only -DNDEBUG -w {FLAGS[kind]}"
    if run([*QUIET, "cmake", "-S", WORK / "src", "-B", WORK / kind, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=None", "-DBUILD_TESTING=ON",
            "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++", f"-DCMAKE_C_FLAGS={flags}", f"-DCMAKE_CXX_FLAGS={flags}",
            *LINK[kind], "-DSTRIX_ENABLE_HIP_RUNTIME=OFF", "-DSTRIX_USE_RDMA_TRANSPORT=OFF"], WORK / f"{kind}-configure.log").returncode:
        sys.exit(f"FAIL: cmake, see {WORK}/{kind}-configure.log")
    wanted = {t: programs for t, programs in sorted(pick(kind).items()) if t not in SKIP[kind]}
    programs = sorted({p for programs in wanted.values() for p in programs})
    print(f"{kind}: {len(wanted)} tests in {len(programs)} programs", flush=True)
    run([*QUIET, "ninja", "-C", WORK / kind, "-k", "0", "-j", JOBS, *programs], WORK / f"{kind}-build.log")
    built = time.time()
    bad = failures(kind, list(wanted), JOBS, "tests")
    print(f"{kind}: built in {built - start:.0f} s, tested in {time.time() - built:.0f} s", flush=True)
    return wanted, bad


if not (TREE / "CMakeLists.txt").exists():
    sys.exit(f"no engine tree in {TREE}")
shutil.rmtree(WORK, ignore_errors=True)
(WORK / "src").mkdir(parents=True)
files = subprocess.run(["git", "-C", TREE, "ls-files", "-z"], capture_output=True, check=True).stdout
subprocess.run(["rsync", "-a", "--from0", "--files-from=-", f"{TREE}/", f"{WORK}/src/"], input=files, check=True)
print(f"engine tree {TREE}: {run(['git', '-C', TREE, 'describe', '--tags', '--always', '--dirty']).stdout.strip()}", flush=True)

with concurrent.futures.ThreadPoolExecutor() as pool:
    results = dict(zip(FLAGS, pool.map(check, FLAGS)))
failed = False
for kind, (wanted, bad) in results.items():
    # While many tests run, a port can be in use or a time limit too short: once more, one at a time. Not after a report.
    again = [t for t in bad if not {pathlib.PurePath(p).name for p in wanted[t]} & set(reports(kind))]
    if again:
        bad = sorted(set(bad) - set(again) | set(failures(kind, again, 1, "again")))
    found = reports(kind)
    print(f"{kind}: {len(wanted) - len(bad)} of {len(wanted)} tests pass, {len(found)} reports of the checker, {len(SKIP[kind])} known tests left out")
    for test in bad:
        print(f"  fails: {test}")
    for program, text in found.items():
        print(f"  report: {program}: {(re.search('SUMMARY: .*', text) or [text.strip().splitlines()[0]])[0]}")
    failed = failed or bool(bad or found)
if failed:
    sys.exit(f"FAIL: see {WORK}/*-tests.log, *-again.log, *-build.log and *-reports")
if not os.environ.get("KEEP"):
    shutil.rmtree(WORK)
print("PASS: no memory error and no thread error in the engine's own tests")
