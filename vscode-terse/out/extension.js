"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.activate = activate;
exports.deactivate = deactivate;
const vscode = require("vscode");
const child_process_1 = require("child_process");
const path = require("path");
const fs = require("fs");
const os = require("os");
const outputChannel = vscode.window.createOutputChannel('Terse');
const diagnosticCollection = vscode.languages.createDiagnosticCollection('terse');
const diagnosticTimers = new Map();
function compilerCommand(cwd) {
    const config = vscode.workspace.getConfiguration('terse');
    const compilerPath = config.get('compilerPath', 'tersec');
    const compilerArgs = config.get('compilerArgs', []);
    if (compilerPath === 'tersec') {
        const workspaceCompiler = path.join(cwd, 'compiler', 'tersec.py');
        if (fs.existsSync(workspaceCompiler)) {
            return {
                command: process.platform === 'win32' ? 'python' : 'python3',
                args: [...compilerArgs, workspaceCompiler],
            };
        }
    }
    if (process.platform === 'win32' && compilerPath === 'tersec') {
        const terseHome = process.env.TERSE_HOME || path.join(os.homedir(), '.terse');
        return {
            command: 'powershell.exe',
            args: [
                '-NoProfile',
                '-ExecutionPolicy',
                'Bypass',
                '-File',
                path.join(terseHome, 'bin', 'tersec.ps1'),
                ...compilerArgs,
            ],
        };
    }
    return {
        command: compilerPath,
        args: compilerArgs,
    };
}
function isTerseDocument(document) {
    return document.uri.scheme === 'file' && path.extname(document.fileName) === '.te';
}
function runProcess(command, args, cwd, input) {
    return new Promise((resolve, reject) => {
        const child = (0, child_process_1.spawn)(command, args, { cwd });
        let stdout = '';
        let stderr = '';
        child.stdout?.on('data', (data) => { stdout += data.toString(); });
        child.stderr?.on('data', (data) => { stderr += data.toString(); });
        child.on('error', reject);
        child.on('close', (code) => resolve({ stdout, stderr, code: code ?? -1 }));
        if (input !== undefined) {
            child.stdin?.on('error', (error) => {
                if (error.code !== 'EPIPE')
                    reject(error);
            });
            child.stdin?.end(input);
        }
    });
}
function formatProcessFailure(result) {
    return result.stderr.trim() || result.stdout.trim() || `Process exited with code ${result.code}`;
}
function diagnosticFromJson(item, documentPath) {
    if (typeof item.file !== 'string'
        || path.resolve(item.file) !== path.resolve(documentPath)
        || typeof item.message !== 'string') {
        return undefined;
    }
    const line = Number.isInteger(item.line) && item.line !== null && item.line > 0
        ? item.line - 1
        : 0;
    const column = Number.isInteger(item.column) && item.column !== null && item.column > 0
        ? item.column - 1
        : 0;
    const range = item.line === null
        ? new vscode.Range(0, 0, 0, 0)
        : new vscode.Range(line, column, line, column + 1);
    const severity = {
        error: vscode.DiagnosticSeverity.Error,
        warning: vscode.DiagnosticSeverity.Warning,
        information: vscode.DiagnosticSeverity.Information,
        hint: vscode.DiagnosticSeverity.Hint,
    }[item.severity];
    if (severity === undefined) {
        throw new Error(`Unknown diagnostic severity '${item.severity}'`);
    }
    const diagnostic = new vscode.Diagnostic(range, item.message, severity);
    diagnostic.source = 'tersec';
    return diagnostic;
}
function parseCheckOutput(stdout, stderr, documentPath) {
    let response;
    try {
        response = JSON.parse(stdout);
    }
    catch {
        const detail = stderr.trim() || stdout.trim();
        throw new Error(detail
            ? `Compiler returned invalid JSON: ${detail}`
            : 'Compiler returned invalid JSON');
    }
    if (response.version !== 1 || !Array.isArray(response.diagnostics)) {
        throw new Error('Compiler returned an unsupported diagnostic response');
    }
    return response.diagnostics
        .map((item) => diagnosticFromJson(item, documentPath))
        .filter((item) => item !== undefined);
}
async function buildTerse(sourcePath, outPath, cwd) {
    const compiler = compilerCommand(cwd);
    const result = await runProcess(compiler.command, [...compiler.args, 'build', sourcePath, '-o', outPath], cwd);
    if (result.stdout)
        outputChannel.append(result.stdout);
    if (result.stderr)
        outputChannel.append(result.stderr);
    if (result.code !== 0) {
        throw new Error(formatProcessFailure(result));
    }
}
async function runOutput(exePath, cwd) {
    const result = await runProcess(exePath, [], cwd);
    if (result.stdout)
        outputChannel.append(result.stdout);
    if (result.stderr)
        outputChannel.append(result.stderr);
    if (result.code !== 0) {
        throw new Error(formatProcessFailure(result));
    }
}
function queueDiagnostics(document) {
    if (!isTerseDocument(document))
        return;
    const key = document.uri.toString();
    const existing = diagnosticTimers.get(key);
    if (existing)
        clearTimeout(existing);
    diagnosticTimers.set(key, setTimeout(() => {
        diagnosticTimers.delete(key);
        void refreshDiagnostics(document);
    }, 250));
}
async function refreshDiagnostics(document) {
    if (!isTerseDocument(document) || document.isClosed)
        return;
    const version = document.version;
    const config = vscode.workspace.getConfiguration('terse');
    if (!config.get('checkOnSave', true)) {
        diagnosticCollection.delete(document.uri);
        return;
    }
    const workspace = vscode.workspace.getWorkspaceFolder(document.uri);
    const cwd = workspace?.uri.fsPath ?? path.dirname(document.uri.fsPath);
    const compiler = compilerCommand(cwd);
    try {
        const result = await runProcess(compiler.command, [...compiler.args, 'check', document.uri.fsPath, '--stdin', '--diagnostics', 'json'], cwd, document.getText());
        const diagnostics = parseCheckOutput(result.stdout, result.stderr, document.uri.fsPath);
        if (result.code !== 0 && diagnostics.length === 0) {
            throw new Error(formatProcessFailure(result));
        }
        if (document.isClosed || document.version !== version)
            return;
        diagnosticCollection.set(document.uri, diagnostics);
    }
    catch (error) {
        if (document.isClosed || document.version !== version)
            return;
        diagnosticCollection.delete(document.uri);
        const message = error instanceof Error ? error.message : String(error);
        outputChannel.appendLine(`Diagnostics failed for ${document.fileName}: ${message}`);
        vscode.window.showWarningMessage(`Terse diagnostics failed: ${message}`);
    }
}
async function compileCommand() {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
        vscode.window.showErrorMessage('No active editor');
        return;
    }
    const document = editor.document;
    if (!isTerseDocument(document)) {
        vscode.window.showErrorMessage('Active file is not a Terse source file');
        return;
    }
    await document.save();
    const workspace = vscode.workspace.getWorkspaceFolder(document.uri);
    if (!workspace) {
        vscode.window.showErrorMessage('Open the Terse workspace folder first');
        return;
    }
    const sourcePath = path.relative(workspace.uri.fsPath, document.uri.fsPath);
    const outputName = path.basename(document.fileName, '.te');
    const outPath = path.join('out', outputName + (process.platform === 'win32' ? '.exe' : ''));
    const outFsPath = path.join(workspace.uri.fsPath, outPath);
    fs.mkdirSync(path.dirname(outFsPath), { recursive: true });
    try {
        outputChannel.clear();
        outputChannel.show(true);
        outputChannel.appendLine(`Compiling ${path.basename(document.fileName)} -> ${outPath}`);
        await buildTerse(sourcePath, outFsPath, workspace.uri.fsPath);
        outputChannel.appendLine(`Compiled to ${outPath}`);
        vscode.window.showInformationMessage(`Compiled to ${outPath}`);
    }
    catch (error) {
        vscode.window.showErrorMessage(`Terse compile failed: ${error instanceof Error ? error.message : String(error)}`);
    }
}
async function runCommand() {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
        vscode.window.showErrorMessage('No active editor');
        return;
    }
    const document = editor.document;
    if (!isTerseDocument(document)) {
        vscode.window.showErrorMessage('Active file is not a Terse source file');
        return;
    }
    await document.save();
    const workspace = vscode.workspace.getWorkspaceFolder(document.uri);
    if (!workspace) {
        vscode.window.showErrorMessage('Open the Terse workspace folder first');
        return;
    }
    const sourcePath = path.relative(workspace.uri.fsPath, document.uri.fsPath);
    const outputName = path.basename(document.fileName, '.te');
    const outPath = path.join('out', outputName + (process.platform === 'win32' ? '.exe' : ''));
    const outFsPath = path.join(workspace.uri.fsPath, outPath);
    fs.mkdirSync(path.dirname(outFsPath), { recursive: true });
    try {
        outputChannel.clear();
        outputChannel.show(true);
        await buildTerse(sourcePath, outFsPath, workspace.uri.fsPath);
        await runOutput(outFsPath, workspace.uri.fsPath);
        vscode.window.showInformationMessage(`Ran ${outPath}`);
    }
    catch (error) {
        vscode.window.showErrorMessage(`Terse run failed: ${error instanceof Error ? error.message : String(error)}`);
    }
}
async function testCommand() {
    const workspace = vscode.workspace.workspaceFolders?.[0];
    if (!workspace) {
        vscode.window.showErrorMessage('Open the Terse workspace folder first');
        return;
    }
    const cwd = workspace.uri.fsPath;
    const tstDir = path.join(cwd, 'tst');
    if (!fs.existsSync(tstDir)) {
        vscode.window.showErrorMessage('The workspace does not contain a tst/ directory');
        return;
    }
    outputChannel.clear();
    outputChannel.show(true);
    outputChannel.appendLine('Running all tests in tst/...');
    const files = fs.readdirSync(tstDir)
        .filter((file) => file.startsWith('t_') && file.endsWith('.te'))
        .sort();
    let failures = 0;
    for (const file of files) {
        const base = path.basename(file, '.te');
        const executableName = base + (process.platform === 'win32' ? '.exe' : '');
        const outPath = path.join(cwd, 'out', executableName);
        fs.mkdirSync(path.dirname(outPath), { recursive: true });
        try {
            await buildTerse(path.join('tst', file), outPath, cwd);
            await runOutput(outPath, cwd);
        }
        catch (error) {
            failures += 1;
            outputChannel.appendLine(`FAIL ${base}: ${error instanceof Error ? error.message : String(error)}`);
        }
    }
    const summary = `${files.length - failures} passed, ${failures} failed`;
    outputChannel.appendLine(summary);
    if (failures) {
        vscode.window.showErrorMessage(`Terse tests: ${summary}`);
    }
    else {
        vscode.window.showInformationMessage(`Terse tests: ${summary}`);
    }
}
function activate(context) {
    context.subscriptions.push(vscode.commands.registerCommand('terse.compile', compileCommand), vscode.commands.registerCommand('terse.run', runCommand), vscode.commands.registerCommand('terse.test', testCommand), diagnosticCollection, vscode.workspace.onDidOpenTextDocument(queueDiagnostics), vscode.workspace.onDidChangeTextDocument((event) => queueDiagnostics(event.document)), vscode.workspace.onDidSaveTextDocument(queueDiagnostics), vscode.workspace.onDidCloseTextDocument((document) => {
        const key = document.uri.toString();
        const timer = diagnosticTimers.get(key);
        if (timer)
            clearTimeout(timer);
        diagnosticTimers.delete(key);
        diagnosticCollection.delete(document.uri);
    }));
    vscode.workspace.textDocuments.forEach(queueDiagnostics);
}
function deactivate() {
    diagnosticTimers.forEach(clearTimeout);
    diagnosticTimers.clear();
}
//# sourceMappingURL=extension.js.map