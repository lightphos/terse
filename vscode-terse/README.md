# VS Code Terse Extension

This extension provides editor diagnostics and compile/run/test commands for
Terse source files. It uses the installed host compiler (`tersec`) by default.

- `Terse: Compile` — compiles the current `.te` file into `out/<name>`
- `Terse: Run` — compiles and executes the generated binary, showing stdout in the `Terse` output channel
- `Terse: Test All` — compiles and runs the workspace's `tst/t_*.te` tests

Compiler errors and type errors appear in VS Code's Problems panel when a `.te`
file is opened, edited, or saved. While editing, checks are debounced and use
the current in-memory buffer, so unsaved changes are diagnosed without writing
temporary files. Set `terse.checkOnSave` to `false` to disable diagnostics.

## Requirements

- Install Terse and ensure `tersec` is on `PATH`.
- Install a C compiler (`gcc` or `clang`) for compile and run commands.

To develop the extension:

1. Open `vscode-terse` in VS Code.
2. Run `npm ci`.
3. Run `npm run compile`.
4. Press `F5` to launch the Extension Development Host.

## Install in main VS Code

1. Install `vsce` globally if needed:
	```bash
	npm install -g vsce
	```
2. From `vscode-terse`, run:
	```bash
	npm run package
	```
3. In main VS Code, open the Command Palette and choose `Extensions: Install from VSIX...`.
4. Select the generated `.vsix` file.
5. Reload VS Code.

## Usage

1. Open a workspace containing `.te` files.
2. Run the `Terse: Compile` or `Terse: Run` command from the command palette.
3. The output binary is written into the `out/` folder relative to the workspace root.

## Settings

- `terse.compilerPath` — compiler command or path (default: `tersec`). When
  opening a Terse source checkout, the extension automatically uses
  `<workspace>/compiler/tersec.py` instead of an older global `tersec`.
- `terse.compilerArgs` — extra arguments passed before the compiler command.
  For example, to run the compiler from a checkout, set this to
  `["/path/to/terse/compiler/tersec.py"]` and set `terse.compilerPath` to
  `python3` (or `python` on Windows).
- `terse.checkOnSave` — enable or disable diagnostics (default: enabled).
