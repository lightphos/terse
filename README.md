# Terse

A compact, statically typed language that compiles to native binaries. 

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/lightphos/terse/main/install.sh | sh
```

From a local clone, run `./install.sh` directly (do not pipe it into another `sh`).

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

## Third-party modules

Put a module at `~/.terse/lib/acme/math.te` (Windows:
`%USERPROFILE%\.terse\lib\acme\math.te`; or under `$TERSE_HOME/lib`), then
import it with `use acme.math` and call its public API through the last path
segment, for example `math.answer()`. Set `TERSE_LIB` to use a different
module directory. Project-local modules take precedence.

## Test Suite

```bash
make verify      # host unit tests + all tst/t_*.te programs
make verify-all  # explicit combined verification gate
make tst         # Terse tests only

WIP Native compiler:
make tcc && make tcc1 && make bootstrap   # native frontend stages

C Intermediate:
python3 compiler/tersec.py build src/hi.te -o out/hi --keep-c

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

## Layout

```text
compiler/     Host compiler (tersec.py, runtime.c, tc.te)
lib/          Standard and optional packages
src/          Examples
tst/          Tests (t_*.te)
install.sh    Install tc/tersec wrappers and the te launcher
SPEC.md       Language specification
BNF.md        Grammar
benchmark/    HTTP concurrency notes
```

## Language (see SPEC)

Details are in **[SPEC.md](./SPEC.md)** and **[BNF.md](./BNF.md)**. Topics covered there:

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

**[Roadmap.md](./roadmap.md)** 

## License

MIT
