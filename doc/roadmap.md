# Terse Roadmap

Living plan for the next work items.  
**Reference compiler:** `tersec.py` (host) · **Grammar/spec:** `BNF.md`, `SPEC.md` (0.3) · **Native:** `tc.te` (subset)

Status legend: **Done** · **In progress** · **Partial** · **Next** · **Later** · **Parked**

---

## 0. Current baseline (Done)

The repo is at a meaningful working baseline: the host compiler is active, the unit and Terse test suite are green, and the near-term work is mostly semantic clarity and documentation discipline rather than missing tooling fundamentals.

- Host compile to C (`gcc`/`clang -O0 -std=c11`)
- Core syntax: `val`/`var`/`fix`, `fn`, `go`, `if`/`else`, ternary `? :`, `lp` (C-style + for-in), `brk`/`skip`
- Types: `long`, `int`, `short`, `char`, `byte`, `flt`, `dbl`, `bool`, `str`
- Width-accurate lists: `[int]`, `[dbl]`, `[str]`, … + concat/push/`len`
- Records, enums (`en`, public by default), traits (`tr`, limited)
- Pattern-based `if` arms, modules (`use`/`pub`), parallel `tst/` ↔ `src/`
- `std.str`, `std.io`, `std.tst` (`eq` / `ne`)
- Hard diagnostics: unknown name/function, type mismatch (abort before gcc)
- Bootstrap path for `tc.te` (stage0 → stage1)
- Docs: `SPEC.md`, `BNF.md`, compiler tests in `compiler/test_compiler.py`

### Semantic freeze and Result/Option review (resolved)

The semantic freeze is now documented in `SPEC.md`:

- Containers are value-like across bindings and assignments.
- Integer overflow and division-by-zero are checked runtime errors.
- `go` is the only executable entrypoint; `ret` belongs to the enclosing function.
- Closures copy outer values when created.
- Missing map keys, list bounds, string coercion, and pattern catch-all behavior are specified.

Standard recoverable values now have a host std slice:

- `std.option`: `Option { Some(long), None }` with `some`, `none`, and `unwrap_or`.
- `std.result`: `Result { Ok(long), Err(str) }` with `ok`, `err`, and `unwrap_or`.
- `err(message)` / `trap` remain separate exceptional control flow.

Remaining platform and compiler-work items:

- `env()` persistence and return semantics remain documented only as process environment behavior.
- Trait dispatch remains implementation-defined until the typed-IR/backend milestone.
- Generic pattern names remain implementation detail pending demangled stable names.
- Error recovery remains fail-fast for hard compiler errors.
- Backend abstraction remains a planned architectural milestone.

---

## 1. Usable language polish (Done:host)

Host usability-polish items are complete. Native compiler updates remain conditional
on the triggers listed under §3.


### 1.0 Output directory & library cache  **(Done:host)**
- Default binaries: `~/.terse/out/<name>` (override with absolute `-o` or `TERSE_OUT`)
- Shared runtime object: `~/.terse/out/lib/terse_rt.o` (built once)
- Library objects: `tersec.py lib module.te` → `~/.terse/out/lib/<name>.o` (+ `.meta` mtimes)
- Incremental: skip rebuild when binary newer than sources (`-f` / `--force` to rebuild)
- App build links `lib/*.o` when present; use `--no-libs` to disable
- Env: `TERSE_HOME` (default `~/.terse`), `TERSE_OUT`, `TERSE_LIB`, `CC`

**`tc.te`:** lift default out path + argv later (T1); lib linker after host stable (new T9)

### 1.1 Environment API  **(Done:host)**
```terse
env("KEY") = "value"   // set → env_set
ret env("KEY")         // get → getenv; missing → ""
```
- Tests: `src/env.te`, `tst/t_env.te`
- **`tc.te`:** T2 done — `terse_env` / `terse_env_set` + emit for `env(k)=v`

### 1.2 Richer type diagnostics  **(Done:host)**
- `ret` vs declared return type
- Function body yield vs return type
- Annotated `val`/`var` vs value
- Assignment / list concat-push / mixed list elements
- Clearer `use` module-not-found (search paths + hint)

- Return-type vs `ret` value mismatches (with line:col when available)
- List element type mismatches (`[int]` vs `[dbl]`)
- Clear messages for bad `use` paths / missing modules
- Prefer hard errors over silent `long` defaults where practical
- **`tc.te`:** **do not** mirror full diagnostics yet; host remains the conformance checker. Revisit only if native is used as the daily compiler and opaque C failures dominate

### 1.3 Freeze std surface  **(Done:host)**
Locked in `SPEC.md` §8 — only these are the supported host surface:

| Module / kind | Surface |
|---------------|---------|
| `std.str` | SPEC §8 string API; `rpl` and `rpt` implemented in `lib/std/str.te` |
| `std.io`  | File I/O plus documented TCP socket and wait operations |
| `std.tst` | `eq`, `ne`, `chk`, `report` |
| Maps      | `m[k]`, `m[k]=v`, `has(m,k)`, `keys(m)`, `len(m)`, `lp k:m` |
| Env       | `env(k)`, `env(k)=v` |
| Core      | `pr`, `len`, `arg` |

No silent expansion of std without a SPEC/BNF note.

- **`tc.te`:** when lifting std, only emit calls the native runtime already has

### 1.4b Optional packages (`lib/`)  **(Done:host)**
- SPEC §5 + README: `lib/<name>.te` → `use name` (e.g. `math`, `http` stub)
- Math and HTTP parsing/formatting tests: `tst/t_math.te`, `tst/t_http.te`
- `std.json` value tree and tests: `lib/std/json.te`, `tst/t_json.te`
- Loopback HTTP client/server tests in `compiler/test_compiler.py` exercise TCP connect, listen, accept, send, receive, and close.
- No package registry

### 1.4 List / map edge cases  **(Done:host)**
- Empty typed lists `var xs: [int] = []`, width lists, push/concat/`len` — working
- Tests cover `map`, all primitive list element types, and rejected mixed list types
- Maps `{str:long}`: `{:}`, put/get, `has`, `keys`, `len`, `lp k:m` — tests `t_map_has`, `t_map_lp`
- Bounds process-exit with `index`/`len` in message; tests cover negative and upper-bound indexes **(Done:host)**
- **`tc.te`:** T3/T4 when native must compile non-`long` lists / maps

### 1.5 Tooling quality gate  **(Done:host)**
- `make verify` = `test_compiler.py` + all top-level `tst/t_*.te`
- `make verify-all` is an explicit alias for the combined gate
- `support/run_tst.py` provides the cross-platform Terse test runner
- GitHub Actions runs `make verify` on Linux, macOS, and Windows (MSYS2 UCRT64).
- The runner handles Windows `.exe` outputs and reports common MinGW/OpenSSL DLL and PATH failures.
- Keep unknown-name / mismatch tests in the suite
- **`tc.te`:** `make bootstrap-verify` builds stage0 and compiles a small native smoke program; it is separate from `make verify`

---

## 2. Near-term language (after §1)

### 2.0 Generics phase 1–2  **(Done:host)**
- `fn f[T](...)` + monomorphize; infer or `f[long](...)`
- `Box[T]` records, `en Opt[T]` + monomorphize (`Box[long] {…}`, `Opt[long].Some(…)`)
- Examples: `src/generic_demo.te`, `src/generic_rec_en.te`
- T1 parametric `tr Eq[T]` parse + structural sat after subst **Done**
- T2 generic trait bounds are supported: `fn same[T: Eq](a: T, b: T)` **Done**
- T3 generic trait-typed parameters are supported: `fn show(p: Show[Pt]) -> str`
- Later: pattern-arm sugar without `Opt__long`



### 2.1 String `+` and minimal `fmt`  **(Done:host)**
- Official concat: `"a" + x` (`str` with `str` / `long` / `bool`)
- Minimal helper: `fmt(a, b, ...)` → stringify + concat (no `{x}` interpolation)
- Examples: `src/hello.te`, `src/fmt_demo.te`, `src/quickstart.te`
- **`tc.te`:** optional later — emit as nested `str_concat` / `str_from_*`

### 2.2 Compiler diagnostics  **In progress (host)**
- Source locations are provided for unknown names/functions, return/body mismatches,
  bindings, assignments, tuple errors, list/map elements and keys, defaults,
  arguments, incompatible `if`/ternary branches, unknown declared types, and
  invalid member/index operations.
- These covered type errors stop before C compilation; continue auditing remaining hard errors and silent recovery defaults.
- C compile/link failures include the Terse source path, phase, primary backend diagnostic, and remaining compiler output.
- Generated function-body failures map to the enclosing Terse body line; generated runtime/declaration and linker failures may still lack a Terse location.
- **`tc.te`:** low priority; native already prints `TC_GCC_ERROR`. Improve only if users compile primarily with `tc`

### 2.3 Public API defaults review  **(Done:host)**
- Confirmed: `en` public; `fn`/records/`tr`/`fix` private unless `pub` (`pub fix` to export)
- SPEC §4 quick reference + tests may call non-pub from parallel `src/`
- Example CLI: `src/cli_eg.te` (`arg` / `env` / `fmt`)
- **`tc.te`:** update module export filtering when native gains real `use`/`pub` (see §6)

### 2.4 `use` / package paths  **(Done:host)**
- Document and test host module resolution, including project search precedence.
- Third-party modules load from `~/.terse/lib/<path>.te` (`TERSE_HOME` or
  `TERSE_LIB` can override the root).
- `std.*` resolves through the documented std surface without path setup.
- **`tc.te`:** multi-file module support remains deferred until native compilation requires it.

### 2.5 Tuples  **(Done:host)**
- SPEC §3 and BNF document tuple literals, returns, destructuring with `_`, and tuple match patterns; nested tuple patterns remain limited.
- `tst/t_tuple.te` and compiler tests cover destructuring, wildcards, tuple matches, wrong arity, and non-tuple destructuring.
- Wrong arity and non-tuple destructuring are hard type errors.

### 2.6 Closures and higher-order functions  **(Done:host)**
- Lambdas copy captured outer `val`/`var` locals by value when created; later mutation of the source variable does not change the capture.
- `tst/t_closure.te` and `tst/t_lambda.te` cover capture, nested lambdas, and `|>` with a lambda.
- Capture lifetime edge cases remain limited.

---

## 3. Native compiler (`tc.te`) — when to update

**Goal:** useful stage compiler, **not** full host parity.

### 3.1 Standing rules

1. **Host first.** Land the feature in `tersec.py` + tests + SPEC/`terse_bnf` before teaching `tc.te`.
2. **Update `tc.te` only when one of these is true:**
   - Bootstrap **breaks** or cannot express a construct it needs to compile itself
   - A **demo / smoke program** is meant to be compiled by native and fails
   - Native is the **daily** compiler for a workflow and a gap blocks real use
   - A host feature is **stable ≥1 verify cycle** and is on the native lift checklist in §6
3. **Do not** chase host parity feature-by-feature for its own sake.
4. After any `tc.te` change: `python3 tersec.py build tc.te -o out/tc-stage0` → run stage0 on `tc.te` → smoke-compile a tiny `.te`.

### 3.2 Status table

| Item | Status | Update `tc.te` when… |
|------|--------|----------------------|
| Bootstrap stage0→stage1 (Linux/macOS, `-O0`) | **Done** | Regression only |
| CLI: argv source + optional output; default `~/.terse/out/<stem>` | **Done** | — |
| `env` get/set | **Host + native Done** | — |
| Typed lists (`long`, `int`, `bool`, `str`) | **Native: Done** | Add element types when a native demo needs them |
| Maps | Later | Native programs require maps |
| Numeric types beyond `long` | Later | Same as lists — when demos need `int`/`dbl` in native path |
| Modules `use` / `pub` | Later | Multi-file native compiles are required |
| Enums + pattern `if` | Later | Bootstrap or demos need `en` under native |
| Records / methods | Later | Same |
| Full type diagnostics | **Parked** | Host remains source of truth |
| Emit performance (string building) | **Later** | Stage compile times hurt daily workflow |
| Native emit size (self-host tc.te) | **Later** | stage0→tc.te OOMs cc1 on Windows; host builds stage1 until emit is compact |
| Feature parity with host | **Parked** | Never a goal by itself |

### 3.3 What native does **not** need soon

- Full TypeChecker parity with host
- `std.tst` runner logic (tests stay on host)
- Trait/impl elaboration beyond what bootstrap needs
- LSP / package registry

### 3.4 Workflow for a native update

```
1. Feature stable on host (tests green)
2. Add minimal scan/parse/emit or runtime in tc.te
3. Rebuild: tersec.py build tc.te -o out/tc-stage0
4. ./out/tc-stage0   # or with argv once T1 lands
5. Confirm stage1 binary compiles a smoke .te
6. Note the lift in this roadmap (check off T*)
```

---

## 4. Medium-term (usable beyond the author)

1. **Editor basics (In progress)** — the VS Code preview uses host `check`
   diagnostics in Problems on file open/save; CLI JSON diagnostics provide the
   editor boundary. Compile/run/test commands use the configured host compiler.
   Remaining: unsaved-buffer checking and a language server are not included.
   - **`tc.te`:** not involved
2. **Package layout / tpm** — deferred; design in `tpm_spec.md` (install into `lib/`, lockfile, no compiler changes)
   - **`tc.te`:** not involved until a Terse-written tpm needs HTTP/hash
3. **More std (optional)** — only with SPEC entries  
   - **`tc.te`:** runtime stubs only when native must link them
4. **Ownership / borrowing** — Parked  
5. **Full generics / higher-order with capture** — Limited; full trait constraints and complete dispatch remain deferred
   - **`tc.te`:** Parked
6. **Networking/event-loop expansion (`nhttp`) and broader OpenSSL/install complexity** — Deferred; TLS remains opt-in.

### Unprioritized ideas
- `mock`
- `uuid`
- `crypto`
- `ai`
- `te -p` package management
---


## 5. Definition of “usable”

Terse is **usable** when:

1. A new file in `src/` + `tst/t_*.te` compiles and tests without hand-written C.
2. Unknown names and obvious type mismatches fail **before** gcc with readable messages.
3. Lists, maps, modules, and std.str/io/tst behave as SPEC says.
4. `make verify` is green on the reference host.

**Native is “good enough”** when:

1. `tc.te` still bootstraps stage0 → stage1 on the main platforms.
2. Smoke programs in the intended native set compile and run.
3. Gaps vs host are documented (this file), not accidental.

Ship host features that move the four usability needles; lift into **`tc.te` only at the triggers in §6**.

## 6. Final checklist

### Host completion
- [x] §1 host usability-polish work is complete.
- [x] Host language work in §2.0, §2.1, and §2.3–§2.6 is implemented, documented, and tested.
- [x] `make verify` runs in CI on Linux, macOS, and Windows (MSYS2 UCRT64).
- [x] File I/O, JSON, HTTP, and sockets are documented and tested; loopback HTTP client/server tests exercise TCP operations.
- [x] **Diagnostics (§2.2, complete):** located type and syntax failures, missing-source I/O diagnostics, and GCC/MinGW link diagnostics avoid traceback noise; generated function-body and backend locations are mapped where `#line` data is available.

### Platform status
- [x] **Windows:** MSYS2 UCRT64 install and quick start are documented; PowerShell-native installation, `tc`/`tersec` wrappers, `te.exe`, TLS handling, `.exe`/`-mconsole`, common MinGW PATH/DLL diagnostics, Windows CI verification, installer smoke tests, and prebuilt stage0 distribution packaging are implemented.
- [ ] **Native compiler (partial):** a basic Linux stage0 compile/run works after bootstrap; Windows-native setup and multi-file module support remain outstanding.

### Native lift triggers
Apply only when a trigger in §3.1 requires the native compiler to gain the feature:
- [x] **T1** CLI source path and optional output; default `~/.terse/out/<stem>` with environment fallback.
- [x] **T2** Native environment get/set (`terse_env`, `terse_env_set`).
- [x] **T3** Typed list runtime/emission for `[long]`, `[int]`, `[bool]`, and `[str]`, including push, length, indexing, and function parameters/returns.
- [ ] **T4** Map runtime/emission when native programs require maps.
- [ ] **T5** Minimal `use` resolver when native must compile multi-file programs.
- [ ] **T6** Enum/record tags and field access when native programs require them.
- [x] **T7** Smaller native emit mitigations: fixed duplicate `strcmp`/`+` emission, chunked C writes and entry emission, and `fs_append_text`; full `tc.te` may still stress `cc1`.
- [x] **T8** `make bootstrap-verify` stage0 smoke target.
- [x] **T9** Native default output path and fresh `~/.terse/out/lib/*.o` linking.
