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

### Crypto package

`lib/crypto/crypto.te` is a pure-Terse crypto package with no additional C or
Python dependencies. Import it with `use crypto.crypto`:

```terse
use crypto.crypto

val salt = crypto.makeSalt("alice")
val stored = crypto.hashPassword("correct horse battery staple", salt)
val ok = crypto.verifyPassword("correct horse battery staple", salt, stored)
```

Public API (all digests use lowercase hex):

```terse
crypto.sha256(message) -> str
crypto.hmacSha256(key, message) -> str
crypto.pbkdf2Sha256(password, salt, iterations, keyLen) -> str
crypto.hashPassword(password, salt) -> str
crypto.verifyPassword(password, salt, expected) -> bool
crypto.makeSalt(seed = "") -> str
```

`hashPassword` uses PBKDF2-HMAC-SHA256 with `HASH_ITERATIONS` (default `1000`)
and stores `pbkdf2-sha256$<iterations>$<hex>`; `verifyPassword` accepts stored
hashes up to `MAX_ITERATIONS` (default `1000000`). `makeSalt` returns 32 hex
characters derived from the seed and clocks; mix in OS entropy (for example,
SQLite `randomblob`) when you need unpredictable salts. See
[`doc/SPEC.md`](./doc/SPEC.md) for the full behavior notes and the Terse tests
in `tst/t_crypto.te`.

### Database connections

The `cnx.db` module defines shared configuration, status codes, and backend
traits. The `cnx.dbSqlite` module implements the connection, statement, and row
API for SQLite. It requires SQLite development files and an explicit compiler
feature:

```bash
python3 compiler/tersec.py run src/db.te --feature sqlite
# or
make run.db
```

Import both modules to use the contracts and SQLite implementation:

```terse
use cnx.db.*
use cnx.dbSqlite.*

val config = DbConfig { driver: "sqlite", dsn: ":memory:" }
val conn = connect(config)
```

The SQLite connector rejects non-SQLite driver names. `dsn` is a SQLite path;
`open(path)` remains as a shorthand. The module does not parse `.properties`
files itself, so load settings in your application and pass them in a
`DbConfig`.

`DbConnection`, `DbStatement`, and `DbRow` define the shared no-argument
operations. Parameterized methods such as binding values and reading a
particular column remain on concrete backend records because trait-value
adapters currently support only no-argument methods. Bind values before calling
`step()`;
inspect each result row when the status is `DB_ROW`, until it reaches
`DB_DONE`; operation errors return `DB_ERROR` and can be inspected with
`Conn.error()` or `Stmt.error()`. Call `finalize()` when finished with a
statement. `Row.text()` is valid until the statement advances or closes; use
`Row.isNull()` to distinguish SQL NULL from an empty string. For example, see
[src/db.te](./src/db.te).

### PostgreSQL

The `cnx.dbPgsql` module implements the same connection, statement, and row
operations using libpq. Install its development package (Nobara/Fedora:
`sudo dnf install libpq-devel`; Debian/Ubuntu: `sudo apt install libpq-dev`)
and compile with the `pgsql` feature:

```bash
python3 compiler/tersec.py run app.te --feature pgsql
```

Import `cnx.db.*` and `cnx.dbPgsql.*`, then call `connect` with a
`DbConfig { driver: "postgres", dsn: "..." }`. PostgreSQL prepared statements
use `$1`, `$2`, ... placeholders (not SQLite's `?`). PostgreSQL does not
provide a universal row ID; use SQL `RETURNING` to retrieve inserted keys.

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
