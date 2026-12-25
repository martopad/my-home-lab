# Global rules

## When something fails

- Read the exact error and change something before you try again.
- After two failures with the same approach, stop and choose a different one.

## Claims need evidence

- Never say that something worked unless a result shows it.
- If the evidence does not answer the question, say so and name what would. Do not present a guess as the cause.

## After a change

- If you changed a file through the shell (sed, echo, heredoc, script, especially over SSH), read back the changed lines before anything that depends on them: a build, a restart, a deployment. For exact content use the edit or write tool and copy the file over.
- Exit code 0 and "it compiled" do not prove that the change took effect. Show that the program you ran really contains it, for example with output that only the new version can produce.
- Print a success message only if every step before it worked (`&&`, not `;`).
- If a change has no effect, first suspect that it never reached the running program (old build, wrong file, wrong code path). Check that before you look for a deeper bug or build again.

## Uncommitted work

- Do not throw away uncommitted changes that you did not make yourself (`git reset --hard`, `git checkout -- <file>`, `git clean`, `git stash drop`) unless you were asked to.

## Web search discipline

- Applies to existence/coverage questions ("has anyone built/published/ported X?"). Trivial factual lookups ("what is X?") may be answered from 1–2 queries; report what you found, not absence.
- Never answer an existence question, or conclude "nothing exists," from a single search attempt: no results from one query is not evidence of absence.
- Before searching the web, enumerate adjacent projects from context: the session's working directory, the user's other local repos (list the coding home), project memory, and the user's described infra (pools, machines, running services). If you cannot enumerate the set, ask the user which projects or machines might already cover this.
- Check adjacent projects locally first: local clones, running instances, git log, local model tables/READMEs, and the upstream remote (local clones go stale). Local evidence beats the web.
- Then run ≥3 distinct query families: (a) subject + target platform/hardware, (b) subject + the likely supporting engine/tool names, including the user's own stack, (c) subject + community/wiki/issue-tracker terms. Vary names and abbreviations (M3.1 / M3 / MiniMax).
- Fetch and read ≥2 top hits in full (README, model table, docs) — not titles or snippets.
- When a family returns nothing, restructure it (add/drop qualifiers, site: filters, synonyms like solution/implementation/port/support) and retry, at most 2 rounds per family. Never repeat the same query, never stop early.
- Report negatives as "not found via these queries: [list] + adjacent projects checked: [list]." Never "nothing exists" unless the families, the local check, and the deep reads were all exhausted.
- If the user re-asks a request that came up empty: the previous search was under-scoped. Widen (more families, more adjacent projects, deeper fetches) and say so explicitly. Never rerun the same query.
