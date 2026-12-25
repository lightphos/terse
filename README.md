# Terse

A compact, statically typed language that compiles to native binaries. 

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/lightphos/terse/main/install.sh | sh
```


Installs the host compiler wrapper (`tc`/`tersec`) and the `te` launcher.

```
> te -h
usage: te -b|-r|-t <code>
or
       te <code>
```

## Quick start
```bash
# app.te

go {
  pr("This is terse!")
}
```
or
```
go pr("This is terse!")
```

### Build & Run

```bash
# build
te app
> This is terse!

# output
> $HOME/.terse/out/hi(.exe) there
Hi, there! This is terse!
```

## Prerequisites

- Python 3.12+
- `gcc` or `clang` on `PATH`
- **OpenSSL development files** (needed for HTTPS; optional otherwise)

`compiler/tc.te` is an experimental native subset. Once bootstrapped, it can
compile simple standalone programs without Python; bootstrapping still needs
the host compiler and a C toolchain. The native subset supports `[long]`,
`[int]`, `[bool]`, and `[str]` lists with `push`, `len`, indexing, and typed
function parameters and returns.

### Install dependencies

On Ubuntu/Debian:

```sh
sudo apt-get update
sudo apt-get install -y python3 gcc make
```

On Windows, use an MSYS2 UCRT64 terminal. Install the toolchain once, then run
the same installer from that terminal:

```bash
pacman -S --needed git python make mingw-w64-ucrt-x86_64-gcc
curl -fsSL https://raw.githubusercontent.com/lightphos/terse/main/install.sh | sh
```

The Windows installer includes the prebuilt `te.exe` launcher. Compiling Terse
programs still uses the installed Python and GCC toolchain; HTTPS additionally
needs the MSYS2 OpenSSL package (`mingw-w64-ucrt-x86_64-openssl`).

PowerShell-native installation is also supported without MSYS2 shell setup:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
irm https://raw.githubusercontent.com/lightphos/terse/main/install.ps1 | iex
```

The installer detects Python 3.12+ and GCC/Clang, installs `tc`, `tersec`, and
`te.exe` under `$env:USERPROFILE\.terse\bin`, adds that directory to the user
PATH, and copies the compiler and standard libraries under `%USERPROFILE%\.terse`.

## Third-party modules

Put a module at `~/.terse/lib/acme/math.te` (Windows:
`%USERPROFILE%\.terse\lib\acme\math.te`; or under `$TERSE_HOME/lib`), then
import it with `use acme.math` and call its public API through the last path
segment, for example `math.answer()`. Set `TERSE_LIB` to use a different
module directory. Project-local modules take precedence.

### SQLite

The optional `cnx.db` module provides SQLite connections, prepared statements,
and dynamic row access. It requires SQLite development files and an explicit
compiler feature:

```bash
python3 compiler/tersec.py run src/db.te --feature sqlite
```

Use `use cnx.db.*` for the public API. Bind values before calling `step()`;
inspect each result row when the status is `DB_ROW`, until it reaches
`DB_DONE`; operation errors return `DB_ERROR` and can be inspected with
`Conn.error()` or `Stmt.error()`. Call `finalize()` when finished with a
statement. `Row.text()` is valid until the statement advances or closes; use
`Row.is_null()` to distinguish SQL NULL from an empty string. For example, see
[src/db.te](./src/db.te).

## Test Suite

```bash
make verify      # host unit tests + all tst/t_*.te programs
make verify-all  # explicit combined verification gate
make tst         # Terse tests only

WIP Native compiler:
make tcc && make tcc1 && make bootstrap   # native frontend stages

C Intermediate:
python3 compiler/tersec.py build src/hi.te -o out/hi --keep-c
```

Cross-compiling a Windows executable from Linux:

```bash
sudo apt install gcc-mingw-w64-x86-64
python3 compiler/tersec.py build src/hi.te --target windows -o out/hi
# Produces out/hi.exe
```

Override the cross-compiler with `MINGW_CC` or `CC`:

```bash
MINGW_CC=x86_64-w64-mingw32-gcc \
python3 compiler/tersec.py build src/hi.te --target windows -o out/hi
```

## VS Code

The preview extension provides source diagnostics on open/save, plus compile,
run, and test commands. See the [extension guide](./vscode-terse/README.md).

To package it locally:

```bash
cd vscode-terse
npm ci
npm run compile
npx vsce package
```

Install the generated `.vsix` from VS Code's **Extensions: Install from VSIX...**
command. The extension requires the Terse host compiler (`tersec`) on `PATH`.

## Layout

```text
compiler/     Host compiler (tersec.py, runtime.c, tc.te)
lib/          Standard and optional packages
src/          Examples
tst/          Tests (t_*.te)
install.sh    Install tc/tersec wrappers and the te launcher
install.ps1   PowerShell-native Windows installer
SPEC.md       Language specification
BNF.md        Grammar
benchmark/    HTTP concurrency notes
```

## Language (see SPEC)

Details are in **[SPEC.md](./doc/SPEC.md)** and **[BNF.md](./doc/BNF.md)**. Topics covered there:

- Keywords
- Types and primitives (`long`, `int`, `str`, lists, maps, …)
- Functions, methods, modules (`use` / `pub`)
- Control flow, pattern `if`, loops
- Records, enums, traits, generics
- Lambdas and closures
- Pipe `|>`
- Thread async `~~` / `~` and event-loop `~~>` / `~>`
- Awaitable I/O (`io.wait`, `io.recv`, `io.send`, `io.connect`)
- Arena, sockets, HTTP, JSON (`std.json`)

## Tooling

```
te [-b|-r|t] {app} -h
```

## Roadmap

**[roadmap.md](./doc/roadmap.md)**

## License

MIT
