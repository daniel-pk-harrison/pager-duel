# Review record: site-scaffold

Milestone 4, Task 3: the `site/` Vite + React + TypeScript scaffold.
Two fresh subagents ran the review loop: one reviewed the diff, one checked each finding against the tree.
The Response records what the controller fixed and why.

## Review


Reviewer: fresh review subagent, 2026-12-17.
Artifact: commit bdc49f7 on `feat/site-scaffold`, base 156fecd (`git diff main...bdc49f7`).
Spec: `.superpowers/sdd/m4/task-3-brief.md` (the plan header, rulings and Task 3 text).
Read-only review: no file in the repo was modified. `site/dist/` was produced by running the
build as part of verifying the CI commands; it is gitignored and was already present.

### What was verified, with evidence

All commands were run in `[redacted]/dev/pager-duel/site` unless noted.

### The CI contract (brief review-focus item 6) — passes

The exact CI command chain, run locally on node v24.22.2, pnpm 12.18.0:

```sh
pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck && pnpm test && pnpm build && pnpm audit --audit-level high
```

Run in six steps (same order as the protected job in `.github/workflows/ci.yml`, which I read:
`pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`,
`pnpm audit --audit-level high`, working-directory `site`, Node 24, pnpm read from
`site/package.json` via `package_json_file`). Actual output:

- `pnpm install --frozen-lockfile` → exit 0: "Lockfile passes supply-chain policies … Lockfile is up to date, resolution step is skipped. Done in 12ms using pnpm v12.18.0"
- `pnpm lint` → exit 0 (`$ eslint .`, no output)
- `pnpm typecheck` → exit 0 (`$ tsc -b`)
- `pnpm test` → exit 0: "Test Files 1 passed (1), Tests 1 passed (1)" (Vitest 5.1.2)
- `pnpm build` → exit 0: "vite v8.4.4 building client environment for production… ✓ 23 modules transformed… dist/index.html 0.46 kB, dist/assets/index-CaVqRUz9.css 0.49 kB, dist/assets/index-noGhwq72.js 257.48 kB"
- `pnpm audit --audit-level high` → exit 0: "No known vulnerabilities found"

The protected workflow file is unchanged by this commit (`git diff --stat main...bdc49f7`
touches only `docs/plans/m4.md` and `site/**`), and nothing in `gates/protected.txt` was touched.

### Gates

`uv run python gates/run.py` from the repo root → exit 0:
`no_home_paths`, `recording_schema`, `recording_validation`, `strict_types` all ran clean.
A grep for `/home/` and the owner's user name across `site/` (excluding `node_modules/` and
`dist/`) finds nothing, matching the `no_home_paths` gate result.

### Pins and config against the brief, item by item

- `site/package.json`: every top-level pin matches the header exactly, exact versions with no
  ranges: react 19.3.1, react-dom 19.3.1, react-router-dom 7.18.8, @vitejs/plugin-react 6.3.1,
  eslint 10.17.0, globals 17.15.0, jsdom 31.3.0, typescript-eslint 8.76.0, vitest 5.1.2,
  @testing-library/react 16.3.3, @types/react 19.3.4, @types/react-dom 19.3.0,
  @types/node 26.6.12. TypeScript 7.0.2 is present via the alias pair (finding 2 below).
- `packageManager: "pnpm@12.18.0"` — matches `pnpm --version` output `12.18.0` exactly. The
  protected job's `pnpm/action-setup` has no `version` input and is pointed at
  `site/package.json`, so this field is what CI reads. Contract satisfied.
- Scripts block is byte-identical to the brief's step-2 block (`dev`, `build`, `preview`,
  `lint`, `typecheck`, `test`).
- `vite.config.ts` is byte-identical to the brief's step-3 block: `base: "./"`, react plugin,
  `defineConfig` from `vitest/config`, `test: { environment: "jsdom" }`.
- `eslint.config.js`: flat config with `globals.browser`, `js.configs.recommended`,
  `typescript-eslint` recommended, `ignores: ["dist/"]`, no react-hooks plugin. The brief asked
  for the TS config applied to `**/*.{ts,tsx}`; I inspected the installed config objects —
  `tseslint.configs.recommended`'s rules entry carries `files: ["**/*.ts", "**/*.tsx",
  "**/*.mts", "**/*.cts"]` by default, so the brief's scoping requirement is met without an
  explicit `files` key. Verified eslint actually lints files rather than passing on zero files:
  `eslint . --format json` lists 6 files (`eslint.config.js`, `src/App.test.tsx`, `src/App.tsx`,
  `src/main.tsx`, `src/vite-env.d.ts`, `vite.config.ts`).
- `site/index.html`: title `pager-duel`, references `favicon.svg` and `/src/main.tsx`.
- `site/src/App.tsx`: `HashRouter` shell; `<h1>pager-duel</h1>` heading; nav `Link`s Matches →
  `/` and Results → `/results`; `<Routes>` with one placeholder `MatchList` carrying the
  ruling's pinned empty-state sentence "No matches exported yet — run `pager-duel site export`".
  Matches step 4 and the ruling.
- `site/src/App.test.tsx`: test body byte-identical to the brief ("renders the shell", the two
  `getByRole` calls, same comment). It adds `import { it } from "vitest"` because the brief's
  exact Vite config does not set `globals: true`; without that import the file cannot run.
  Verified the test passes (see CI chain above). No matcher library added, one smoke test only.
- Every file in the brief's "Files: Create" list exists; `site/pnpm-lock.yaml` is committed
  (2371 lines) and contains `react-router-dom@7.18.8` and `react-router@7.18.8`.
- `site/dist/index.html` after build references only relative paths (`./favicon.svg`,
  `./assets/index-*.js`, `./assets/index-*.css`) — `base: "./"` holds, the build works from any
  static path.
- Ignore coverage: `git check-ignore site/dist site/node_modules` matches; the root `.gitignore`
  already carries `site/dist/` and `site/public/data/` (task 2's requirement). `git status` is
  clean after the build; nothing generated is tracked.
- `docs/plans/m4.md`: the diff ticks exactly Task 3's six step boxes and nothing else.
- Commit: title `feat(site): scaffold the Vite React TypeScript app` (50 chars, conventional),
  body ends with the exact trailer `Assisted-by: Qwen4-35B-A3B`. Diff size: 256 lines of site
  source plus the plan ticks, lockfile excluded by the size policy — under 400.

### The TypeScript 7 alias decision (the report's flagged item) — verified correct

- `pnpm exec tsc --version` → `Version 7.0.2`: the compiler that `tsc -b` (typecheck) and
  `vite build` use is the pinned 7.0.2, so the brief's "do not downgrade TypeScript" holds.
- `require('typescript').version` → `6.0.3` (both CJS and ESM resolution): the API surface that
  typescript-eslint imports comes from `@typescript/typescript6@6.0.2`, whose wrapped compiler
  reports 6.0.3 — inside typescript-eslint's `<6.1.0` peer range visible in the lockfile. The
  lockfile records the alias pair consistently (`typescript: npm:@typescript/typescript6@6.0.2`,
  `@typescript/native: npm:typescript@7.0.2`).
- The alternative readings all violate the brief (downgrade TS, drop typescript-eslint, or keep
  the template's oxlint when the CI contract and brief both name `eslint .`), and `pnpm lint`
  passes with the alias pair. The one remaining peer note in the lockfile
  (`@typescript/native >=7.1.0-dev…` for typescript-estree) is an optional peer for future
  7.1 support; install and the whole CI chain exit 0 with it unsatisfied, so `--frozen-lockfile`
  in CI does not fail on it.

### Findings

### 1. Committed files lack trailing newlines — non-blocking

Place: `site/package.json`, `site/eslint.config.js`, `site/vite.config.ts`, `site/src/App.tsx`,
`site/src/App.test.tsx`, `site/src/main.tsx`, `site/src/vite-env.d.ts`, `site/src/App.css`,
`site/public/favicon.svg` (each shows "\ No newline at end of file" in the diff).
Problem: nine committed files end without a newline; the tooling that generated them did not add one and nothing in the repo formats `site/`.
What goes wrong: cosmetic only — POSIX text-file hygiene, slightly noisier future diffs, and some editors/tools warn. Every gate and CI command passes regardless (verified above).
Blocks: no. A `site` format script or prettier could sweep this in a later task if the operator wants it.

### 2. `pnpm-workspace.yaml` release-age exclusions only cover react-router — non-blocking

Place: `site/pnpm-workspace.yaml` (3 lines, `minimumReleaseAgeExclude` for
`react-router-dom@7.18.8` and `react-router@7.18.8`).
Problem: this file is not in the brief's file list (pnpm 12 auto-generated it, and the report
documents why: react-router 7.18.8 was published under 24 h before install). The exclusion list
covers only the two react-router packages. If any other locked package sat inside pnpm's
minimum-release-age window when the first CI run happens, the frozen install there could be
gated even though it passes locally.
What goes wrong: at worst the first CI site run fails on a supply-chain policy for a package
nobody excluded, and the fix is another exclusion line and re-run. The local frozen install
passes today ("Lockfile passes supply-chain policies"), and CI runs the identical command with
the identical lockfile, so this is the one thing local verification cannot fully settle — the
report flagged it too.
Blocks: no. CI is the arbiter; a failure here is visible, cheap to fix and does not indicate a
defect in this commit.

### 3. `globals.browser` applies to Node-context config files too — non-blocking

Place: `site/eslint.config.js`, the `languageOptions` block (lines 6–10).
Problem: browser globals are applied to every linted file, including `vite.config.ts`, which is
a Node-context file. The brief literally asked for "flat config with `globals` browser values",
so this matches the spec; a `globals.node` block for `vite.config.ts` would be more precise.
What goes wrong: nothing today — `vite.config.ts` uses no Node globals and lint passes. Later,
if `vite.config.ts` gains something like `process.env` or `path`, `pnpm lint` will fail on an
undefined global until the config is split.
Blocks: no. Matches the brief; note it for whoever touches the config next.

### Verdict

APPROVE

The scaffold satisfies the brief on every checkable point: exact pins, exact scripts, exact
`vite.config.ts`, the smoke test verbatim, the CI contract reproduced command-for-command with
exit 0 on all six steps, gates clean, nothing private committed, nothing generated tracked, the
plan ticked, and the one significant deviation (the TypeScript 7 / typescript-eslint alias pair)
is verified correct and is the only way to keep both pinned versions with a passing `pnpm lint`.
The three findings are cosmetic or future-risk notes, none blocking.

## Check


Checker: fresh check subagent, 2026-12-17.
Tree: `feat/site-scaffold`, HEAD `bdc49f76d7707f78739ae1ff22cd323b97c6ac2e`, base `156fecd`.
Read-only: no repository file was modified, created or deleted.
`site/pnpm install --frozen-lockfile` was run (allowed by the brief); `git status --short` is empty before and after, and after every command below.
One scratch file under `/tmp/pager-duel/` was used for a reproduction and deleted.

### Finding 1 — Committed files lack trailing newlines

Finding: nine committed files (`site/package.json`, `site/eslint.config.js`, `site/vite.config.ts`,
`site/src/App.tsx`, `site/src/App.test.tsx`, `site/src/main.tsx`, `site/src/vite-env.d.ts`,
`site/src/App.css`, `site/public/favicon.svg`) end without a newline. Cosmetic, non-blocking.

Commands and output:

```sh
for f in site/package.json site/eslint.config.js site/vite.config.ts site/src/App.tsx \
         site/src/App.test.tsx site/src/main.tsx site/src/vite-env.d.ts site/src/App.css \
         site/public/favicon.svg; do tail -c 1 "$f" | od -An -c; done
```

Every file's last byte is non-newline: `}`, `;`, `;`, `}`, `;`, `;`, `>`, `}`, `>` respectively.

```sh
git diff main...bdc49f7 | grep -c "^\\ No newline at end of file"
# 9
```

Exactly nine "\ No newline at end of file" markers in the diff, matching the nine named files
(all are tracked: `git ls-files site` lists all nine).

**CONFIRMED.** All nine files verifiably end without a trailing newline; the finding's own
severity (cosmetic, non-blocking) is accurate.

### Finding 2 — `pnpm-workspace.yaml` release-age exclusions only cover react-router

Finding: `site/pnpm-workspace.yaml` (3 lines) excludes only `react-router-dom@7.18.8` and
`react-router@7.18.8` from pnpm's minimum-release-age window; if any other locked package sat
inside the window when the first CI run happens, the frozen install there could be gated even
though it passes locally. Non-blocking, CI is the arbiter.

Commands and output:

- `cat site/pnpm-workspace.yaml` → the file exists, tracked (`git ls-files site`), and contains
  exactly the two `minimumReleaseAgeExclude` entries named. The file is indeed absent from the
  brief's "Files: Create" list; the implementer's report records that pnpm 12 auto-generated it
  and that react-router 7.18.8 was published under 24 h before install.
- `pnpm --version` → `12.18.0`; `packageManager` in `site/package.json` pins the same version,
  and the protected CI job reads it (no `version` input on `action-setup`), so CI runs this
  exact pnpm against this exact lockfile.
- `pnpm install --frozen-lockfile` in `site/` → exit 0:
  "✓ Lockfile passes supply-chain policies (verified 2m ago) … Done in 15ms using pnpm v12.18.0".
  Tree clean afterwards.

Judgement of the future risk: the risk as phrased is not real. A minimum-release-age policy
gates packages published within N hours of *now*; release age only grows. Every package in the
lockfile passed the policy check locally today (the install above proves the whole lockfile
passes, and the exclusions exist precisely because the check would have failed otherwise — so
everything except the two react-router entries was already outside the window when installed).
At CI time, "now" is later, so every package is at least as far outside the window as it was
locally; no package can newly enter the gated zone. The same pnpm version (pinned by
`packageManager`) and the same lockfile run in both places. For the finding to bite, one of
these would have to be true: CI would resolve a different pnpm (excluded — the field is read by
`action-setup`), CI would carry a different policy window from a config file (none exists — the
only such file is the committed three-line `pnpm-workspace.yaml`), or a locked package's
publish timestamp would have to move backwards (re-publish; no evidence, and `--frozen-lockfile`
skips resolution). None holds on this tree.

**REJECTED.** The factual observations are right (the file is auto-generated, not in the brief's
list, covers only react-router), but the stated failure mode cannot occur: a frozen install that
passes the release-age policy locally passes in CI by monotonicity — the only exclusions pnpm
could ever demand are ones already present.

### Finding 3 — `globals.browser` applies to Node-context config files too

Finding: `site/eslint.config.js` applies `globals.browser` to every linted file, including the
Node-context `vite.config.ts`. Nothing goes wrong today; later, if `vite.config.ts` gains
something like `process.env` or `path`, `pnpm lint` will fail on an undefined global until the
config is split. Non-blocking, matches the brief.

Commands and output:

- `cat site/eslint.config.js` → confirms the observation: one `languageOptions: { globals:
  globals.browser }` block applies to all files, no node-globals block for `vite.config.ts`.
  The brief's step 3 does literally ask for "flat config with `globals` browser values", so the
  shape matches the spec.
- Reproduction of the claimed failure, without touching the repo, by piping a Node-global probe
  into eslint under a virtual project filename:

```sh
cd site
printf 'const x = process.env.FOO;\nconsole.log(x);\n' | pnpm exec eslint --stdin --stdin-filename vite.config.ts
# no output, exit 0  — no lint error
printf 'const x = process.env.FOO;\nconsole.log(x);\n' | pnpm exec eslint --stdin --stdin-filename probe.js
# probe.js  1:11  error  'process' is not defined  no-undef   — exit 1
pnpm exec eslint --print-config vite.config.ts | (extract rules)
# no-undef: [0, {'typeof': False}]   — the rule is off for .ts files
```

The claimed failure mode does not occur. `vite.config.ts` is a `.ts` file, and
`typescript-eslint`'s recommended config turns `no-undef` off for TypeScript files (effective
config shows `no-undef: 0`), so `process.env` or `path` in it would never trip eslint regardless
of the globals block. The same probe as a `.js` file does fail with `no-undef`, which shows the
browser-only globals are real — the protection comes from the rule being off for TS, not from
the globals. Independently, `tsconfig.node.json` sets `"types": ["node"]`, so `@types/node`
(typecheck) accepts Node globals in `vite.config.ts` as well.

For the finding to bite, the Node-context file would have to be a linted `.js` file (or a `.ts`
file with `no-undef` re-enabled) — neither exists in this scaffold, and the only Node-context
file is `vite.config.ts`.

**REJECTED.** The config observation is accurate, but the stated risk ("`pnpm lint` will fail on
an undefined global" if `vite.config.ts` gains `process.env` or `path`) is disproved by direct
reproduction: eslint exits 0 on exactly that probe under that filename, because `no-undef` is
off for TypeScript files and the node tsconfig supplies `@types/node`.

### Tree state

`git status --short` is empty; scratch file removed; nothing committed, pushed or merged.

### Summary

1. CONFIRMED — nine "\ No newline at end of file" markers match the nine named files exactly; cosmetic.
2. REJECTED — release age only grows; the lockfile passes the policy locally, so the same frozen install cannot newly fail in CI.
3. REJECTED — reproduced the claimed failure and it does not occur: `no-undef` is off for `.ts` files (`--print-config` shows `no-undef: 0`), and `tsconfig.node.json` provides `types: ["node"]`.

## Response

The checker confirmed finding 1 and rejected findings 2 and 3, each with a reproduction.

- **Finding 1 (nine committed files lack trailing newlines):** fixed — a trailing newline was appended to each of the nine named files (appending only where the last byte was not already one; the diff shows 9 files, 9 insertions, 9 deletions). Cosmetic only, no behavior change, so the test-failed-first rule does not apply. The full CI contract was re-run after the fix: `pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck && pnpm test && pnpm build && pnpm audit --audit-level high` — every command exits 0 (1 test passed; "No known vulnerabilities found").
- **Finding 2 (release-age exclusions cover only react-router):** not fixed — rejected. The checker ran `pnpm install --frozen-lockfile` locally on pnpm 12.18.0 (the version CI reads from `packageManager`) with the same lockfile: "Lockfile passes supply-chain policies". Release age only grows, so no package that passes locally can newly enter the gated window at CI time; the two committed exclusions are the only ones pnpm could ever demand here.
- **Finding 3 (browser globals applied to `vite.config.ts`):** not fixed — rejected. The checker reproduced the claimed failure mode and it does not occur: `no-undef` is off for TypeScript files (`--print-config` on `vite.config.ts`; the same probe on a `.js` file does fail), and `tsconfig.node.json` sets `types: ["node"]`, so typecheck accepts Node globals too. The config also matches the brief's own wording ("flat config with `globals` browser values"), and the reviewer verified eslint covers all six source files rather than passing on zero.

Full chain after the fix: the site CI contract exits 0 at every step; `ruff format`/`ruff check` clean; `pyright` 0 errors; `uv run pytest --ignore=tests/cluster -q` → 512 passed, 9 skipped; `gates/run.py` exit 0.
