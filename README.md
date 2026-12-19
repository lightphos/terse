# Terse

A compact, statically typed language that compiles to native binaries. 

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/lightphos/terse/main/install.sh | sh
```

From a local clone, run `./install.sh` directly (do not pipe it into another `sh`).

Installs `te`, 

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

```
WIP: Native compiler written in terse 
```
### Install dependencies

On ubuntu like distros:

```bash
sudo apt
sudo apt install python3
sudo apt install gcc
sudo apt install build-essential
sudo apt install gcc-mingw-w64-x86-64
```
On windows:

```bash
install choco

then as admin:

choco install mingw -y
```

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
install.sh    Install tc → $HOME/.terse/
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
- Arena, sockets, HTTP

## Tooling

```
te [-b|-r|t] {app} -h
```

## Roadmap

**[Roadmap.md](./roadmap.md)** 

## License

MIT
