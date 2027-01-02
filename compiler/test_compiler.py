#!/usr/bin/env python3
"""Unit tests for the Terse host compiler (tersec.py).

Aligned with SPEC 0.3: val/var (no let), go entry, modules, lists, tst.
Exit code may equal the go result when non-zero; tests primarily assert stdout.
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import textwrap
import time
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.dirname(__file__))
TERSEC = os.path.join(ROOT, "tersec.py")
SRC = os.path.join(ROOT, "..", "src")


def load_tersec_driver():
    sys.path.insert(0, ROOT)
    try:
        spec = importlib.util.spec_from_file_location("terse_driver_for_test", TERSEC)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(ROOT)


def compile_src(src: str, name: str = "t", extra_args=None):
    tmp = tempfile.mkdtemp(prefix="terse_test_")
    src_path = os.path.join(tmp, name + ".te")
    bin_path = os.path.join(tmp, name)
    with open(src_path, "w", encoding="utf-8") as f:
        f.write(src)
    r = subprocess.run(
        [sys.executable, TERSEC, "build", src_path, "-o", bin_path] + list(extra_args or []),
        capture_output=True,
        text=True,
    )
    return bin_path, r.returncode, r.stdout + r.stderr


def run_bin(bin_path: str, timeout: float = 5.0):
    r = subprocess.run([bin_path], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def compile_and_run(src: str):
    bin_path, code, log = compile_src(src)
    if code != 0:
        raise AssertionError(f"compile failed:\n{log}")
    return run_bin(bin_path)


def assert_result(test: unittest.TestCase, src: str, expected: str):
    """Last stdout line equals expected (exit code may equal numeric result)."""
    rc, out, err = compile_and_run(src)
    lines = [ln for ln in out.strip().splitlines() if ln]
    test.assertTrue(lines, msg=f"empty stdout rc={rc} err={err!r}")
    test.assertEqual(lines[-1], expected, msg=f"stdout={out!r} stderr={err!r}")


class TestWindowsDistribution(unittest.TestCase):
    def test_powershell_installer_copies_compiler_and_launchers(self):
        installer = os.path.join(ROOT, "..", "install.ps1")
        with open(installer, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Python 3.12+", text)
        self.assertIn("tc.cmd", text)
        self.assertIn("te.exe", text)
        self.assertIn("SetEnvironmentVariable", text)
        self.assertIn("tersec.py", text)

    def test_support_installer_delegates_to_root_installer(self):
        installer = os.path.join(ROOT, "..", "support", "install.ps1")
        with open(installer, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("rootInstaller", text)
        self.assertIn("Split-Path", text)

    def test_windows_ci_uploads_distribution_artifact(self):
        workflow = os.path.join(ROOT, "..", ".github", "workflows", "makefile.yml")
        with open(workflow, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Package Windows distribution", text)
        self.assertIn("terse-windows.zip", text)
        self.assertIn("actions/upload-artifact@v4", text)
        self.assertIn("Smoke test Windows installer", text)


class TestSQLiteModule(unittest.TestCase):
    def test_feature_is_required_for_sqlite_module(self):
        source = textwrap.dedent("""\
            use cnx.db.*
            use cnx.dbSqlite.*
            go { val conn = open(":memory:") }
        """)
        _, code, log = compile_src(source)
        self.assertNotEqual(code, 0)
        self.assertIn("requires compiler feature '--feature sqlite'", log)

    def test_prepared_statement_and_dynamic_row(self):
        source = textwrap.dedent("""\
            use cnx.db.*
            use cnx.dbSqlite.*
            go {
              val conn = open(":memory:")
              if !conn.isOpen() { pr(conn.error()) }
              else {
                val bad = conn.prepare("NOT SQL")
                pr(bad.isOpen())
                pr(len(bad.error()) > 0)
                pr(conn.exec("NOT SQL") == DB_ERROR)
                pr(len(conn.error()) > 0)
                pr(conn.exec("CREATE TABLE notes (id INTEGER, body TEXT, score REAL, extra TEXT)") == DB_DONE)
                val insert = conn.prepare(
                  "INSERT INTO notes (id, body, score, extra) VALUES (?, ?, ?, ?)"
                )
                insert.bindInt(1, 7)
                insert.bindText(2, "prepared statement")
                insert.bindDouble(3, 3.5)
                insert.bindNull(4)
                pr(insert.step() == DB_DONE)
                insert.finalize()

                val query = conn.prepare("SELECT id, body, score, extra FROM notes")
                if query.step() == DB_ROW {
                  val row = query.row()
                  pr(row.columnCount())
                  pr(row.columnName(1))
                  pr(row.asInt(0))
                  pr(row.text(1))
                  pr(row.columnType(2))
                  pr(row.asDouble(2) == 3.5)
                  pr(row.isNull(3))
                }
                query.finalize()
                conn.close()
              }
            }
        """)
        binary, code, log = compile_src(source, extra_args=["--feature", "sqlite"])
        if code != 0 and (
            ("sqlite3.h" in log and ("file not found" in log or "No such file or directory" in log))
            or "library not found for -lsqlite3" in log
            or "cannot find -lsqlite3" in log
        ):
            self.skipTest("SQLite development library is not installed")
        self.assertEqual(code, 0, log)

        rc, output, error = run_bin(binary)
        self.assertEqual(rc, 0, error)
        self.assertEqual(
            output,
            "false\ntrue\ntrue\ntrue\ntrue\ntrue\n4\nbody\n7\nprepared statement\n2\ntrue\ntrue\n",
        )

    def test_configured_connection_preserves_sqlite_and_rejects_unknown_driver(self):
        source = textwrap.dedent("""\
            use cnx.db.*
            use cnx.dbSqlite.*

            fn isOpen[T: DbConnection](conn: T) -> bool = conn.isOpen()

            go {
              val conn = connect(DbConfig { driver: "sqlite", dsn: ":memory:" })
              pr(conn.driver())
              pr(isOpen(conn))
              conn.close()

              val unavailable = connect(
                DbConfig { driver: "postgres", dsn: "host=localhost dbname=test" }
              )
              pr(isOpen(unavailable))
              pr(unavailable.error())
            }
        """)
        binary, code, log = compile_src(source, extra_args=["--feature", "sqlite"])
        if code != 0 and (
            ("sqlite3.h" in log and ("file not found" in log or "No such file or directory" in log))
            or "library not found for -lsqlite3" in log
            or "cannot find -lsqlite3" in log
        ):
            self.skipTest("SQLite development library is not installed")
        self.assertEqual(code, 0, log)

        rc, output, error = run_bin(binary)
        self.assertEqual(rc, 0, error)
        self.assertEqual(
            output,
            "sqlite\ntrue\nfalse\nunsupported database driver 'postgres' "
            "(this backend is sqlite)\n",
        )


class TestPostgreSQLModule(unittest.TestCase):
    def test_feature_is_required_for_postgresql_module(self):
        source = textwrap.dedent("""\
            use cnx.db.*
            use cnx.dbPgsql.*
            go {
              val conn = connect(
                DbConfig { driver: "postgres", dsn: "host=localhost dbname=test" }
              )
            }
        """)
        _, code, log = compile_src(source)
        self.assertNotEqual(code, 0)
        self.assertIn("requires compiler feature '--feature pgsql'", log)


class TestBackendSourceLocations(unittest.TestCase):
    def test_malformed_source_has_located_syntax_diagnostic(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              val n = }
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(log, r":\d+:\d+: syntax error:")
        self.assertNotIn("Traceback", log)

    def test_missing_source_has_io_diagnostic_without_traceback(self):
        missing = os.path.join(tempfile.gettempdir(), "terse_missing_48231.te")
        r = subprocess.run(
            [sys.executable, TERSEC, "check", missing],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("I/O error:", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_backend_diagnostic_accepts_missing_column(self):
        source_path = os.path.abspath(os.path.join(tempfile.gettempdir(), "mapped.te"))
        output = f'{source_path}:12: error: invalid generated declaration'

        message = load_tersec_driver()._format_c_backend_failure(
            source_path, "C compilation", output
        )

        self.assertIn(f"failed at '{source_path}:12'", message)
        self.assertIn("invalid generated declaration", message)

    def test_linker_diagnostic_has_source_and_phase(self):
        source_path = os.path.abspath(os.path.join(tempfile.gettempdir(), "linked.te"))
        output = "undefined reference to `terse_missing_symbol'"

        message = load_tersec_driver()._format_c_backend_failure(
            source_path, "linking", output
        )

        self.assertIn("C backend linking failed for", message)
        self.assertIn("undefined reference", message)

    def test_backend_diagnostic_prefers_mapped_terse_location(self):
        source_path = os.path.abspath(os.path.join(tempfile.gettempdir(), "mapped.te"))
        output = f"{source_path}:2:7: error: invalid generated expression"

        message = load_tersec_driver()._format_c_backend_failure(
            source_path, "C compilation", output
        )

        self.assertIn(f"failed at '{source_path}:2'", message)
        self.assertIn("invalid generated expression", message)

    def test_generated_c_maps_function_body_to_terse_line(self):
        with tempfile.TemporaryDirectory(prefix="terse_line_map_") as tmp:
            src_path = os.path.join(tmp, "mapped.te")
            bin_path = os.path.join(tmp, "mapped")
            with open(src_path, "w", encoding="utf-8") as f:
                f.write("fn answer() -> long =\n  42\ngo answer()\n")

            r = subprocess.run(
                [
                    sys.executable, TERSEC, "build", src_path, "-o", bin_path,
                    "--keep-c",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            with open(bin_path + ".c", encoding="utf-8") as f:
                generated = f.read()
            expected_path = os.path.abspath(src_path).replace("\\", "/")
            self.assertIn(f'#line 2 "{expected_path}"', generated)


class TestCliDiagnostics(unittest.TestCase):
    def run_json_check(self, source_path):
        return subprocess.run(
            [
                sys.executable, TERSEC, "check", source_path,
                "--diagnostics", "json",
            ],
            capture_output=True,
            text=True,
        )

    def test_json_check_reports_source_location_for_type_error(self):
        with tempfile.TemporaryDirectory(prefix="terse_json_diag_") as tmp:
            src_path = os.path.join(tmp, "bad.te")
            with open(src_path, "w", encoding="utf-8") as f:
                f.write("go {\n  pr(missing_name)\n}\n")

            result = self.run_json_check(src_path)
            payload = json.loads(result.stdout)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(payload["version"], 1)
        self.assertEqual(len(payload["diagnostics"]), 1)
        diagnostic = payload["diagnostics"][0]
        self.assertEqual(diagnostic["file"], os.path.abspath(src_path))
        self.assertEqual(diagnostic["line"], 2)
        self.assertIsInstance(diagnostic["column"], int)
        self.assertEqual(diagnostic["severity"], "error")
        self.assertIn("missing_name", diagnostic["message"])

    def test_json_check_reports_syntax_error_and_success_shape(self):
        with tempfile.TemporaryDirectory(prefix="terse_json_diag_") as tmp:
            src_path = os.path.join(tmp, "syntax.te")
            with open(src_path, "w", encoding="utf-8") as f:
                f.write("go { val n = }\n")
            failed = self.run_json_check(src_path)
            with open(src_path, "w", encoding="utf-8") as f:
                f.write('go { pr("ok") }\n')
            passed = self.run_json_check(src_path)

        failure_payload = json.loads(failed.stdout)
        success_payload = json.loads(passed.stdout)
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failure_payload["diagnostics"][0]["severity"], "error")
        self.assertIn("syntax error", failure_payload["diagnostics"][0]["message"])
        self.assertEqual(passed.returncode, 0)
        self.assertEqual(success_payload, {"version": 1, "diagnostics": []})

    def test_json_check_reports_missing_source(self):
        with tempfile.TemporaryDirectory(prefix="terse_json_diag_") as tmp:
            missing_path = os.path.join(tmp, "missing.te")
            result = self.run_json_check(missing_path)

        payload = json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(payload["diagnostics"][0]["file"], os.path.abspath(missing_path))
        self.assertIn("I/O error:", payload["diagnostics"][0]["message"])

    def test_json_check_reads_stdin_and_keeps_document_path(self):
        with tempfile.TemporaryDirectory(prefix="terse_stdin_diag_") as tmp:
            source_path = os.path.join(tmp, "unsaved.te")
            result = subprocess.run(
                [
                    sys.executable, TERSEC, "check", source_path,
                    "--stdin", "--diagnostics", "json",
                ],
                input="go {\n  pr(missing_name)\n}\n",
                capture_output=True,
                text=True,
            )

        payload = json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(payload["diagnostics"][0]["file"], os.path.abspath(source_path))
        self.assertEqual(payload["diagnostics"][0]["line"], 2)
        self.assertIn("missing_name", payload["diagnostics"][0]["message"])

    def test_json_check_stdin_success_shape(self):
        with tempfile.TemporaryDirectory(prefix="terse_stdin_diag_") as tmp:
            result = subprocess.run(
                [
                    sys.executable, TERSEC, "check",
                    os.path.join(tmp, "unsaved.te"),
                    "--stdin", "--diagnostics", "json",
                ],
                input='go { pr("ok") }\n',
                capture_output=True,
                text=True,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"version": 1, "diagnostics": []})


class TestJsonDiagnostics(unittest.TestCase):
    def test_json_rejects_wrong_handle_type_before_c_compilation(self):
        _, code, log = compile_src(
            'use std.json\ngo json.get("not a JSON handle", "key")'
        )

        self.assertNotEqual(code, 0)
        self.assertIn("argument 1 of 'json.get'", log)
        self.assertIn("expected 'long'", log)


class TestHttpSocketIntegration(unittest.TestCase):
    def test_http_get_round_trips_over_loopback_tcp(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        port = listener.getsockname()[1]
        server_errors = []

        def serve_once():
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(5)
                    request = b""
                    while b"\r\n\r\n" not in request:
                        chunk = conn.recv(4096)
                        if not chunk:
                            raise RuntimeError("client closed before sending headers")
                        request += chunk
                    conn.sendall(
                        b"HTTP/1.1 200 OK\r\n"
                        b"Content-Type: text/plain\r\n"
                        b"Content-Length: 9\r\n"
                        b"Connection: close\r\n\r\n"
                        b"socket-ok"
                    )
            except Exception as exc:
                server_errors.append(exc)
            finally:
                listener.close()

        src = (
            "use cnx.http\n"
            "go {\n"
            f'  val response = http.get("http://127.0.0.1:{port}/health")\n'
            "  pr(response.body)\n"
            "}\n"
        )
        bin_path, code, log = compile_src(src, name="http_socket")
        self.assertEqual(code, 0, log)
        server = threading.Thread(target=serve_once, daemon=True)
        server.start()

        try:
            result = subprocess.run(
                [bin_path], capture_output=True, text=True, timeout=10
            )
        finally:
            server.join(timeout=10)

        self.assertFalse(server.is_alive(), "loopback HTTP server did not finish")
        self.assertEqual(server_errors, [])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("socket-ok", result.stdout)

    def test_http_server_accepts_loopback_tcp_request(self):
        reservation = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
        reservation.close()
        src = (
            "use cnx.http\n"
            "fn handler(req: Req) -> Rsp {\n"
            '  ret http.success("socket-server-ok", "text/plain")\n'
            "}\n"
            f"go http.srv({port}, handler)\n"
        )
        bin_path, code, log = compile_src(src, name="http_socket_server")
        self.assertEqual(code, 0, log)

        process = subprocess.Popen(
            [bin_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        response = b""
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    self.fail("HTTP server exited before accepting a request")
                try:
                    with socket.create_connection(
                        ("127.0.0.1", port), timeout=0.2
                    ) as client:
                        client.settimeout(5)
                        client.sendall(
                            b"GET /health HTTP/1.1\r\n"
                            b"Host: localhost\r\n"
                            b"Connection: close\r\n\r\n"
                        )
                        while True:
                            chunk = client.recv(4096)
                            if not chunk:
                                break
                            response += chunk
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                self.fail("HTTP server did not start listening")
        finally:
            if process.poll() is None:
                process.terminate()
            stdout, stderr = process.communicate(timeout=5)

        self.assertIn(b"socket-server-ok", response, (stdout, stderr))


class TestArithmetic(unittest.TestCase):
    def test_add(self):
        assert_result(self, "go 40 + 2", "42")

    def test_mul_div(self):
        assert_result(self, "go (3 * 4) + (10 / 2)", "17")

    def test_fact(self):
        src = textwrap.dedent("""\
            fn fact(n: long) -> long =
              if n <= 1 { 1 } else { n * fact(n - 1) }
            go fact(6)
        """)
        assert_result(self, src, "720")


class TestDefaultParameters(unittest.TestCase):
    def test_default_parameters(self):
        test_path = os.path.join(ROOT, "..", "tst", "t_def_param.te")
        with open(test_path, encoding="utf-8") as f:
            src = f.read() + textwrap.dedent("""\
                go {
                  pr(pair(49))
                  pr(pair(1))
                  pr(sum(1))
                  pr(sum(1, 5))
                  pr(sum(1, 2, 3))
                  pr(def())
                }
            """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["99", "3", "6", "12", "6", "4"])

    def test_required_parameter_cannot_follow_default(self):
        _, code, log = compile_src(
            "fn invalid(a: long = 1, b: long) -> long = a + b\ngo invalid(2)"
        )
        self.assertNotEqual(code, 0)
        self.assertIn("cannot follow", log)

    def test_overloaded_default_parameters(self):
        src = textwrap.dedent("""\
            fn suffix(value: long, extra: long = 1) -> long = value + extra
            fn suffix(value: str, extra: str = "!") -> str = value + extra
            go {
              pr(suffix(2))
              pr(suffix("ok"))
              0
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["3", "ok!"])

    def test_too_many_arguments_with_defaults(self):
        _, code, log = compile_src(
            "fn value(a: long = 1) -> long = a\ngo value(1, 2)"
        )
        self.assertNotEqual(code, 0)
        self.assertIn("expects 0..1 argument(s), got 2", log)


class TestControl(unittest.TestCase):
    def test_compatible_branch_types(self):
        src = textwrap.dedent("""\
            go {
              val a = if true { 2 } else { 3 }
              val b = false ? 4 : 5
              a + b
            }
        """)
        assert_result(self, src, "7")

    def test_discarded_if_statement_allows_different_branch_values(self):
        src = textwrap.dedent("""\
            go {
              var number = 0
              var text = ""
              if true { number = 1 } else { text = "unused" }
              number
            }
        """)
        assert_result(self, src, "1")

    def test_if(self):
        src = textwrap.dedent("""\
            fn abs(x: long) -> long = if x < 0 { 0 - x } else { x }
            go abs(0 - 7) + abs(3)
        """)
        assert_result(self, src, "10")

    def test_ret_without_value(self):
        assert_result(self, "go { ret }", "0")

    def test_ret_with_value(self):
        src = textwrap.dedent("""\
            go {
              val x = 10
              ret x + 2
            }
        """)
        assert_result(self, src, "12")

    def test_val(self):
        src = textwrap.dedent("""\
            go {
              val a = 10
              val b = 32
              a + b
            }
        """)
        assert_result(self, src, "42")

    def test_typed_val(self):
        src = textwrap.dedent("""\
            go {
              val s: str = "s"
              val i = 1
              pr(s)
              pr(i)
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertIn("s", out)
        self.assertIn("1", out)

    def test_loop_condition(self):
        src = textwrap.dedent("""\
            go {
              var i = 0
              var sum = 0
              lp i < 5 {
                sum = sum + i
                i = i + 1
              }
              sum
            }
        """)
        assert_result(self, src, "10")

    def test_while_keyword_removed(self):
        _, code, log = compile_src("go { while true { 1 } }")
        self.assertNotEqual(code, 0)
        self.assertIn("unknown name 'while'", log)
        self.assertRegex(log, r":1:\d+: unknown name 'while'")

    def test_unknown_function_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              missing(42)
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertIn("unknown function 'missing'", log)
        self.assertRegex(log, r":2:\d+: unknown function 'missing'")

    def test_loop_for(self):
        src = textwrap.dedent("""\
            go {
              var sum = 0
              lp i = 0; i < 10; i = i + 1 {
                sum = sum + i
              }
              sum
            }
        """)
        assert_result(self, src, "45")


class TestHigherOrder(unittest.TestCase):
    def test_apply(self):
        src = textwrap.dedent("""\
            fn apply(f: fn, x: long) -> long = f(x)
            fn double(n: long) -> long = n * 2
            go apply(double, 21)
        """)
        assert_result(self, src, "42")

    def test_lambda(self):
        src = textwrap.dedent("""\
            fn apply(f: fn, x: long) -> long = f(x)
            go apply(|n| n + 100, 7)
        """)
        assert_result(self, src, "107")

    def test_lambda_mul(self):
        src = textwrap.dedent("""\
            fn apply(f: fn, x: long) -> long = f(x)
            go apply(|n| n * 3, 4)
        """)
        assert_result(self, src, "12")

    def test_lambda_nested(self):
        src = textwrap.dedent("""\
            fn apply(f: fn, x: long) -> long = f(x)
            go {
              val a = apply(|n| n * 2, 5)
              apply(|n| n + 1, a)
            }
        """)
        assert_result(self, src, "11")

    def test_lambda_captures_var_by_value(self):
        src = textwrap.dedent("""\
            fn apply(f: fn, x: long) -> long = f(x)
            go {
              var k = 3
              val f = |n| n * k
              k = 10
              apply(f, 4)
            }
        """)
        assert_result(self, src, "12")

    def test_lambda_map_pipe(self):
        src = textwrap.dedent("""\
            fn sum(xs: [long]) -> long {
              var total = 0
              lp x:xs { total += x }
              total
            }
            go {
              val xs = [1, 2, 3]
              xs |> map(|n| n * 2) |> sum()
            }
        """)
        assert_result(self, src, "12")


class TestTuples(unittest.TestCase):
    def test_destructure_with_wildcard(self):
        src = textwrap.dedent("""\
            go {
              val _, value = (7, "items")
              pr(value)
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), "items")

    def test_destructure_wrong_arity_rejected(self):
        _, code, log = compile_src(
            "go { val a, b, c = (1, 2); 0 }"
        )
        self.assertNotEqual(code, 0)
        self.assertIn("tuple destructuring expects 3 value(s), got 2", log)

    def test_destructure_requires_tuple(self):
        _, code, log = compile_src(
            'go { val a, b = "not a tuple"; 0 }'
        )
        self.assertNotEqual(code, 0)
        self.assertIn("tuple destructuring requires a tuple value", log)

    def test_tuple_match_pattern(self):
        src = textwrap.dedent("""\
            fn second(p: (long, str)) -> str =
              if p {
                (n, s) => s
              }
            go { pr(second((1, "ok"))) }
        """)
        assert_result(self, src, "ok")


class TestRecords(unittest.TestCase):
    def test_bare_record_declaration(self):
        src = textwrap.dedent("""\
            Point { x: long, y: long }
            go {
              val p = Point { x: 3, y: 4 }
              p.x + p.y
            }
        """)
        assert_result(self, src, "7")

    def test_rec_is_an_identifier_not_a_keyword(self):
        assert_result(self, "go { val rec = 1; rec }", "1")

    def test_method(self):
        src = textwrap.dedent("""\
            Point { x: long, y: long }
            fn Point.add() -> long { self.x + self.y }
            go {
              val p = Point { x: 3, y: 2 }
              p.add()
            }
        """)
        assert_result(self, src, "5")

    def test_record_return(self):
        src = textwrap.dedent("""\
            Pair { value: long }
            fn make_pair() -> Pair { Pair { value: 41 } }
            go {
              val pair = make_pair()
              pair.value + 1
            }
        """)
        assert_result(self, src, "42")


class TestStringsLists(unittest.TestCase):
    def test_print_int(self):
        rc, out, _ = compile_and_run("go { pr(42) }")
        self.assertIn("42", out)

    def test_string_concat(self):
        src = textwrap.dedent("""\
            go {
              val s = "hel" + "lo"
              pr(s)
              pr(len(s))
            }
        """)
        rc, out, _ = compile_and_run(src)
        self.assertIn("hello", out)
        self.assertIn("5", out)

    def test_pr_mixed_string_concat(self):
        src = textwrap.dedent("""\
            go {
              val a = 7
              pr("> " + a)
            }
        """)
        rc, out, _ = compile_and_run(src)
        self.assertIn("> 7", out)

    def test_list(self):
        src = textwrap.dedent("""\
            go {
              val xs = [10, 20, 30]
              pr(xs)
              pr(len(xs))
              pr(xs[1])
            }
        """)
        rc, out, _ = compile_and_run(src)
        self.assertIn("[10, 20, 30]", out)
        self.assertIn("3", out)
        self.assertIn("20", out)

    def test_list_push_concat(self):
        src = textwrap.dedent("""\
            go {
              var xs: [long] = []
              xs = xs + 1
              xs = xs + [2, 3]
              len(xs)
            }
        """)
        assert_result(self, src, "3")

    def test_list_ins_rmv(self):
        src = textwrap.dedent("""\
            go {
              var xs: [long] = [10, 30]
              xs = ins(xs, 1, 20)
              xs = rmv(xs, 0)
              pr(xs[0])
              pr(xs[1])
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["20", "30"])

    def test_list_ins_rmv_type_mismatch_rejected(self):
        _, code, log = compile_src(
            'go { val xs: [long] = [1, 2]; ins(xs, 1, "wrong") }'
        )
        self.assertNotEqual(code, 0)
        self.assertIn("cannot insert 'str' into 'list_long'; expected 'long'", log)

    def test_list_slice_first_last_find_count(self):
        src = textwrap.dedent("""\
            go {
              val xs: [long] = [10, 20, 20, 30]
              val mid = xs[1..3]
              pr(len(mid))
              pr(mid[0])
              pr(first(xs))
              pr(last(xs))
              pr(find(xs, 20))
              pr(count(xs, 20))
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["2", "20", "10", "30", "1", "2"],
        )

    def test_list_filter_and_width_slice(self):
        src = textwrap.dedent("""\
            go {
              val xs: [int] = [1, 2, 3, 4]
              val kept = fltr(xs, |n| n > 2)
              val tail: [int] = xs[2..4]
              pr(len(kept))
              pr(kept[0])
              pr(tail[1])
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["2", "3", "4"],
        )

    def test_list_slice_clamps_endpoints(self):
        src = textwrap.dedent("""\
            go {
              val xs = [10, 20, 30]
              val a = xs[-5..2]
              val b = xs[2..99]
              val c = xs[99..100]
              pr(len(a))
              pr(a[1])
              pr(len(b))
              pr(b[0])
              pr(len(c))
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["2", "20", "1", "30", "0"],
        )

    def test_list_ins_rmv_out_of_bounds(self):
        for src in (
            "go { var xs = [1, 2]; xs = ins(xs, -1, 0); pr(len(xs)) }",
            "go { var xs = [1, 2]; xs = ins(xs, 3, 0); pr(len(xs)) }",
            "go { var xs = [1, 2]; xs = rmv(xs, -1); pr(len(xs)) }",
            "go { var xs = [1, 2]; xs = rmv(xs, 2); pr(len(xs)) }",
        ):
            with self.subTest(src=src):
                bin_path, code, log = compile_src(src)
                self.assertEqual(code, 0, log)
                rc, _, err = run_bin(bin_path)
                self.assertNotEqual(rc, 0)
                self.assertIn("index out of bounds", err)

    def test_record_find_count_and_filter(self):
        src = textwrap.dedent("""\
            Item { value: long }
            go {
              val a = Item { value: 1 }
              val b = Item { value: 2 }
              val xs: [Item] = [a, b, a]
              pr(find(xs, a))
              pr(count(xs, a))
              val kept = fltr(xs, |x| x.value > 1)
              pr(len(kept))
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["0", "2", "1"],
        )

    def test_filter_rejects_bad_predicate(self):
        for src, expected in (
            (
                "go { val xs = [1, 2]; fltr(xs, |a, b| a + b) }",
                "fltr predicate expects 1 parameter",
            ),
            (
                "go { val xs = [1, 2]; fltr(xs, |a| a + 1) }",
                "fltr predicate returns 'long', expected 'bool'",
            ),
        ):
            _, code, log = compile_src(src)
            self.assertNotEqual(code, 0)
            self.assertIn(expected, log)

    def test_map_remove(self):
        src = textwrap.dedent("""\
            go {
              var m: {str: long} = {:}
              m["a"] = 1
              m["b"] = 2
              m = rmv(m, "a")
              pr(len(m))
              pr(has(m, "a"))
              pr(m["b"])
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["1", "false", "2"],
        )

    def test_map_remove_str_value(self):
        src = textwrap.dedent("""\
            go {
              var m: {str: str} = {:}
              m["a"] = "one"
              m["b"] = "two"
              m = rmv(m, "b")
              pr(len(m))
              pr(m["a"])
              pr(has(m, "b"))
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["1", "one", "false"],
        )

    def test_list_spread_literal(self):
        src = textwrap.dedent("""\
            go {
              val a = [10, 20]
              val xs = [0, ...a, 30]
              pr(len(xs))
              pr(xs[0])
              pr(xs[2])
              pr(xs[3])
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["4", "0", "20", "30"],
        )

    def test_list_spread_rejects_non_list_and_mixed_types(self):
        cases = (
            ('go { val xs = [1, ...42, 2] }', "spread expects a list"),
            ('go { val xs = [1, ...["two"], 2] }', "list element"),
        )
        for src, expected in cases:
            _, code, log = compile_src(src)
            self.assertNotEqual(code, 0)
            self.assertIn(expected, log)

    def test_named_filter_predicate(self):
        src = textwrap.dedent("""\
            fn keep(n: long) -> bool = n > 2
            go {
              val xs = [1, 2, 3, 4]
              val kept = fltr(xs, keep)
              pr(len(kept))
              pr(kept[0])
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["2", "3"],
        )

    def test_list_equality(self):
        for src in (
            "go { val a = [1, 2]; val b = [1, 2]; pr(a == b); pr(a != [1, 3]) }",
            "go { val a = [\"x\", \"y\"]; val b = [\"x\", \"y\"]; pr(a == b); pr(a != [\"x\", \"z\"]) }",
        ):
            bin_path, code, log = compile_src(src)
            self.assertEqual(code, 0, log)
            rc, out, err = run_bin(bin_path)
            self.assertEqual(rc, 0, err)

    def test_map_remove_missing_key_and_wrong_key(self):
        src = textwrap.dedent("""\
            go {
              var m: {str: long} = {:}
              m["a"] = 1
              m = rmv(m, "missing")
              pr(len(m))
              pr(m["a"])
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            ["1", "1"],
        )

        _, code, log = compile_src(
            "go { var m: {str: long} = {:}; m = rmv(m, 42) }"
        )
        self.assertNotEqual(code, 0)
        self.assertIn("map key", log)

    def test_first_last_empty_abort(self):
        for helper in ("first", "last"):
            bin_path, code, log = compile_src(
                f"go {{ val xs: [long] = []; {helper}(xs) }}"
            )
            self.assertEqual(code, 0, log)
            rc, _, err = run_bin(bin_path)
            self.assertNotEqual(rc, 0)
            self.assertIn("index out of bounds", err)

    def test_unknown_record_constructor_location(self):
        _, code, log = compile_src(
            "go Missing { value: 1 }"
        )
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":1:\d+: unknown record 'Missing'",
        )

    def test_generic_trait_parameter_location(self):
        src = textwrap.dedent("""\
            tr Show[T] { fn str() -> str }
            Pt { x: long, y: long }
            fn Pt.str() -> str = fmt(self.x, ",", self.y)
            fn show(p: Show[Pt]) -> str = p.str()
            go pr(show(Pt { x: 3, y: 4 }))
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), "3,4")

    def test_generic_trait_parameter_mismatch_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            tr Show[T] { fn str() -> str }
            Pt { x: long }
            fn Pt.str() -> str = "point"
            fn show(p: Show[Pt]) -> str = p.str()
            go show(42)
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":5:\d+: type error: argument 1 of 'show' has type 'long', expected 'Show__Pt'"
        )

    def test_list_of_generic_records(self):
        src = textwrap.dedent("""\
            Box[T] {
              value: T
            }
            go {
              var boxes: [Box[long]] = []
              boxes = boxes + Box[long] { value: 7 }
              boxes = boxes + [Box[long] { value: 8 }]
              pr(len(boxes))
              pr(boxes[0].value)
              pr(boxes[1].value)
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["2", "7", "8"])

    def test_list_type_mismatch_rejected(self):
        _, code, log = compile_src(
            'go { val xs: [long] = ["wrong"]; len(xs) }'
        )
        self.assertNotEqual(code, 0)
        self.assertIn("declared 'list_long' but value is 'list_str'", log)

    def test_list_index_out_of_bounds(self):
        for index in ("-1", "2"):
            with self.subTest(index=index):
                src = f"go {{ val xs = [10, 20]; xs[{index}] }}"
                bin_path, code, log = compile_src(src)
                self.assertEqual(code, 0, log)
                rc, _, err = run_bin(bin_path)
                self.assertNotEqual(rc, 0)
                self.assertIn("index out of bounds: index", err)
                self.assertIn("len 2", err)


class TestSemanticFreeze(unittest.TestCase):
    def test_go_is_the_only_entrypoint_and_top_level_is_rejected(self):
        for src in (
            "go 1\ngo 2",
            "pr(1)\ngo 2",
            "fn main() -> long = 1\ngo 1",
        ):
            _, code, log = compile_src(src)
            self.assertNotEqual(code, 0, src)

    def test_ret_returns_from_enclosing_function_not_block(self):
        src = textwrap.dedent("""\
            fn choose(stop: bool) -> long {
              if stop { ret 7 }
              8
            }
            go choose(true)
        """)
        assert_result(self, src, "7")

    def test_list_operations_return_values_without_mutating_source(self):
        src = textwrap.dedent("""\
            go {
              val xs = [1, 2]
              val ys = xs + 3
              pr(xs)
              pr(ys)
              0
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["[1, 2]", "[1, 2, 3]"])

    def test_map_bindings_do_not_share_mutations(self):
        src = textwrap.dedent("""\
            go {
              val a: {str: long} = {:}
              val b = a
              a["x"] = 42
              pr(b["x"])
              0
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["0"])

    def test_string_concat_has_one_defined_coercion_surface(self):
        src = textwrap.dedent("""\
            go {
              pr("n=" + 42)
              pr(true + "?")
              0
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["n=42", "true?"])

    def test_integer_overflow_is_a_runtime_error(self):
        bin_path, code, log = compile_src("go 9223372036854775807 + 1")
        self.assertEqual(code, 0, log)
        rc, _, err = run_bin(bin_path)
        self.assertNotEqual(rc, 0)
        self.assertIn("integer overflow", err)

    def test_division_by_zero_is_a_runtime_error(self):
        bin_path, code, log = compile_src("go 10 / 0")
        self.assertEqual(code, 0, log)
        rc, _, err = run_bin(bin_path)
        self.assertNotEqual(rc, 0)
        self.assertIn("division by zero", err)


class TestEntryPoints(unittest.TestCase):
    def test_go_empty(self):
        assert_result(self, "go()", "0")

    def test_fn_main_rejected(self):
        _, code, log = compile_src("fn main() -> long = 1")
        self.assertNotEqual(code, 0)
        self.assertTrue("go" in log.lower() or "main" in log.lower())

    def test_go_expr(self):
        assert_result(self, "go 55", "55")

    def test_go_block_pr(self):
        rc, out, _ = compile_and_run("go { pr(3); 9 }")
        self.assertIn("3", out)


class TestModules(unittest.TestCase):
    def test_use_module_across_mounts(self):
        with tempfile.TemporaryDirectory(prefix="terse_cross_mount_") as home:
            package_dir = os.path.join(home, "lib", "acme")
            os.makedirs(package_dir)
            with open(
                os.path.join(package_dir, "math.te"), "w", encoding="utf-8"
            ) as f:
                f.write("pub fn answer() -> long = 42\n")

            source_path = os.path.join(home, "app.te")
            driver = load_tersec_driver()
            program = driver.Parser(
                driver.Lexer("use acme.math\ngo { pr(math.answer()); 0 }\n").tokenize()
            ).parse_program()

            with mock.patch.dict(os.environ, {"TERSE_HOME": home}), mock.patch.object(
                driver.os.path, "relpath", side_effect=ValueError("different mounts")
            ):
                loaded = driver._load_source_modules(program, source_path)

            self.assertTrue(
                any(function.name.startswith("__module_acme_math_answer")
                    for function in loaded.funcs)
            )

    def test_use_module_from_terse_home_lib(self):
        with tempfile.TemporaryDirectory(prefix="terse_user_lib_") as home:
            package_dir = os.path.join(home, "lib", "acme")
            os.makedirs(package_dir)
            with open(
                os.path.join(package_dir, "math.te"), "w", encoding="utf-8"
            ) as f:
                f.write("pub fn answer() -> long = 42\n")

            source_path = os.path.join(home, "app.te")
            with open(source_path, "w", encoding="utf-8") as f:
                f.write("use acme.math\ngo { pr(math.answer()); 0 }\n")
            bin_path = os.path.join(home, "app")
            env = os.environ.copy()
            env["TERSE_HOME"] = home
            env.pop("TERSE_LIB", None)

            result = subprocess.run(
                [sys.executable, TERSEC, "build", source_path, "-o", bin_path],
                capture_output=True,
                text=True,
                cwd=os.path.dirname(ROOT),
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            rc, out, err = run_bin(bin_path)
            self.assertEqual(rc, 0, err)
            self.assertIn("42", out)

    def test_use_module_from_terse_lib_override(self):
        with tempfile.TemporaryDirectory(prefix="terse_lib_override_") as tmp:
            home = os.path.join(tmp, "home")
            module_root = os.path.join(tmp, "modules")
            package_dir = os.path.join(module_root, "acme")
            os.makedirs(package_dir)
            with open(
                os.path.join(package_dir, "math.te"), "w", encoding="utf-8"
            ) as f:
                f.write("pub fn answer() -> long = 42\n")

            source_path = os.path.join(tmp, "app.te")
            with open(source_path, "w", encoding="utf-8") as f:
                f.write("use acme.math\ngo { pr(math.answer()); 0 }\n")
            bin_path = os.path.join(tmp, "app")
            env = os.environ.copy()
            env["TERSE_HOME"] = home
            env["TERSE_LIB"] = module_root

            result = subprocess.run(
                [sys.executable, TERSEC, "build", source_path, "-o", bin_path],
                capture_output=True,
                text=True,
                cwd=os.path.dirname(ROOT),
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            rc, out, err = run_bin(bin_path)
            self.assertEqual(rc, 0, err)
            self.assertIn("42", out)

    def test_use_arith(self):
        arith = os.path.join(SRC, "arith.te")
        if not os.path.isfile(arith):
            self.skipTest("src/arith.te missing")
        tdir = os.path.join(ROOT, "..", "tst")
        fd, tpath = tempfile.mkstemp(
            prefix="t_use_arith_unit_", suffix=".te", dir=tdir, text=True
        )
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("use arith\ngo { pr(add()) }\n")
        tmp = tempfile.mkdtemp(prefix="terse_mod_")
        bin_path = os.path.join(tmp, "t_use_arith")
        try:
            r = subprocess.run(
                [sys.executable, TERSEC, "build", tpath, "-o", bin_path],
                capture_output=True,
                text=True,
                cwd=os.path.dirname(ROOT),
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            rc, out, err = run_bin(bin_path)
            self.assertEqual(rc, 0, err)
            self.assertIn("42", out)
        finally:
            os.unlink(tpath)

    def test_pub_trait_import(self):
        with tempfile.TemporaryDirectory(prefix="terse_pub_trait_") as tmp:
            with open(os.path.join(tmp, "shapes.te"), "w", encoding="utf-8") as f:
                f.write(textwrap.dedent("""\
                    pub tr Show {
                      fn show() -> str
                    }
                    pub Rec { x: long }
                    pub fn Rec.show() -> str = fmt("rec:", self.x)
                    pub fn invoke(v: Show) -> str = v.show()
                """))
            app_path = os.path.join(tmp, "app.te")
            with open(app_path, "w", encoding="utf-8") as f:
                f.write(textwrap.dedent("""\
                    use shapes.*
                    go {
                      val r = Rec { x: 7 }
                      val t: Show = r
                      pr(invoke(t))
                    }
                """))
            out = os.path.join(tmp, "app")
            build = subprocess.run(
                [sys.executable, TERSEC, "build", app_path, "-o", out],
                capture_output=True,
                text=True,
                cwd=tmp,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            rc, output, err = run_bin(out)
            self.assertEqual(rc, 0, err)
            self.assertEqual(output.strip(), "rec:7")

    def test_private_trait_not_exported(self):
        with tempfile.TemporaryDirectory(prefix="terse_private_trait_") as tmp:
            with open(os.path.join(tmp, "hidden.te"), "w", encoding="utf-8") as f:
                f.write(textwrap.dedent("""\
                    tr Hidden {
                      fn secret() -> long
                    }
                    pub Rec { x: long }
                    pub fn Rec.secret() -> long = self.x
                """))
            app_path = os.path.join(tmp, "app.te")
            with open(app_path, "w", encoding="utf-8") as f:
                f.write(textwrap.dedent("""\
                    use hidden.*
                    fn wants(v: Hidden) -> long = v.secret()
                    go pr(wants(Rec { x: 1 }))
                """))
            out = os.path.join(tmp, "app")
            build = subprocess.run(
                [sys.executable, TERSEC, "build", app_path, "-o", out],
                capture_output=True,
                text=True,
                cwd=tmp,
            )
            self.assertNotEqual(build.returncode, 0)
            self.assertIn("unknown type 'Hidden'", build.stdout + build.stderr)

    def test_unknown_import(self):
        _, code, log = compile_src("use no_such_module_xyz\ngo 0")
        self.assertNotEqual(code, 0)


class TestErrors(unittest.TestCase):
    def test_unknown_declared_types_fail_before_c_compilation(self):
        cases = (
            (
                "fn unused(value: MissingType) -> long = 0\ngo 0",
                "unknown type 'MissingType' in parameter 'value' of function 'unused'",
            ),
            (
                "fn unused() -> MissingType = 0\ngo 0",
                "unknown type 'MissingType' in return type of function 'unused'",
            ),
            (
                "go { val value: MissingType = 0; 0 }",
                "unknown type 'MissingType' in type annotation of 'value'",
            ),
        )
        for source, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                _, code, log = compile_src(source)
                self.assertNotEqual(code, 0)
                self.assertRegex(log, r":\d+:\d+: type error:")
                self.assertIn("type error:", log)
                self.assertIn(diagnostic, log)
                self.assertNotIn("C backend", log)

    def test_invalid_member_and_index_operations_fail_before_c(self):
        cases = (
            ("go { val n = 1; n.foo }", "unknown member 'foo' on 'long'"),
            ("go { val n = 1; n.foo() }", "unknown method 'foo' on 'long'"),
            (
                'go { val xs = [1]; xs["bad"] }',
                "index has type 'str', expected 'long'",
            ),
            (
                'go { val values = {"key": 1}; values[1] }',
                "map key has type 'long', expected 'str'",
            ),
            ("go { val n = 1; n[0] }", "cannot index value of type 'long'"),
        )
        for source, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                _, code, log = compile_src(source)
                self.assertNotEqual(code, 0)
                self.assertRegex(log, r":1:\d+: type error:")
                self.assertIn(diagnostic, log)
                self.assertNotIn("C backend", log)

    def test_if_branch_type_mismatch_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            fn bad(condition: bool) -> str =
              if condition { "ok" } else { 42 }
            go bad(true)
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: if branches have incompatible types 'str' and 'long'"
        )

    def test_ternary_branch_type_mismatch_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go true ? "ok" : 42
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":1:\d+: type error: ternary branches have incompatible types 'str' and 'long'"
        )

    def test_function_body_return_mismatch_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            fn bad() -> str {
              42
            }
            go bad()
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: function 'bad' returns 'str' but body yields 'long'"
        )

    def test_default_parameter_mismatch_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            fn bad(value: str = 42) -> str = value
            go bad()
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":1:\d+: type error: default for parameter 'value' in function 'bad' "
            r"has type 'long', expected 'str'"
        )

    def test_mixed_list_element_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              [1, "bad"]
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: list element 2 has type 'str', expected 'long'"
        )

    def test_mixed_map_value_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              {"first": 1, "second": "bad"}
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: map value 2 has type 'str', expected 'long'"
        )

    def test_tuple_pattern_mismatch_has_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            fn bad(value: long) -> long =
              if value { (a, b) => a }
            go bad(1)
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: tuple pattern requires a tuple subject, got 'long'"
        )

    def test_return_type_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            fn bad() -> long {
              ret "text"
            }
            go bad()
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: ret type 'str' does not match function 'bad' return type 'long'"
        )

    def test_declared_binding_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              val n: long = "text"
              n
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: 'n' declared 'long' but value is 'str'"
        )

    def test_assignment_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              var n = 1
              n = "text"
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":3:\d+: type error: cannot assign 'str' to 'long'"
        )

    def test_unknown_record_field_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            Point { x: long }
            go {
              val p = Point { x: 1 }
              p.y
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":4:\d+: unknown field 'y' on record 'Point'"
        )

    def test_unknown_enum_variant_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            en Option {
              Some(long),
              None
            }
            go Option.Missing()
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":5:\d+: unknown variant 'Missing' on enum 'Option'"
        )

    def test_unknown_string_method_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            go {
              val s = "hello"
              s.missing()
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":3:\d+: unknown string method 'missing'"
        )

    def test_argument_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            fn needs_long(n: long) -> long = n
            go needs_long("text")
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: argument 1 of 'needs_long' has type 'str', expected 'long'"
        )

    def test_unknown_function(self):
        _, code, log = compile_src("go { pr(no_such_fn()) }")
        self.assertNotEqual(code, 0)
        self.assertIn("unknown", log.lower())
        self.assertRegex(log, r":1:\d+: unknown function 'no_such_fn'")

    def test_unknown_name(self):
        _, code, log = compile_src("go { pr(not_defined) }")
        self.assertNotEqual(code, 0)
        self.assertIn("unknown", log.lower())
        self.assertRegex(log, r":1:\d+: unknown name 'not_defined'")

    def test_trap_catches_and_rethrows_to_outer_trap(self):
        src = textwrap.dedent("""\
            use std.err

            fn error() {
              err("this is an error")
            }

            fn trapper() {
              error()
              trap e: {
                pr("caught: " + e)
              }
            }

            fn next(s: bool) {
              if (s) {
                error()
                trap e: {
                  pr("caught in condition: " + e)
                  err(e)
                }
              }

              trap e: {
                pr("caught in next: " + e)
              }
            }

            go {
              trapper()
              next(true)
              next(false)
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            [line for line in out.splitlines() if line],
            [
                "caught: this is an error",
                "caught in condition: this is an error",
                "caught in next: this is an error",
            ],
        )

    def test_uncaught_error_exits_with_message(self):
        rc, out, err = compile_and_run('use std.err\ngo err("unhandled")')
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertIn("uncaught error: unhandled", err)

    def test_tst_error_helper_is_not_auto_run(self):
        src = textwrap.dedent("""\
            use std.err
            use std.tst

            fn error() {
              err("this is an error")
            }

            fn t_error() {
              error()
              trap e: {
                tst.eq("this is an error", e)
                pr("trap assertion ran")
              }
            }
        """)
        with tempfile.TemporaryDirectory(prefix="terse_test_") as tmp:
            test_dir = os.path.join(tmp, "tst")
            os.makedirs(test_dir)
            src_path = os.path.join(test_dir, "t_err.te")
            bin_path = os.path.join(tmp, "t_err")
            with open(src_path, "w", encoding="utf-8") as f:
                f.write(src)
            build = subprocess.run(
                [sys.executable, TERSEC, "build", src_path, "-o", bin_path],
                capture_output=True,
                text=True,
                cwd=ROOT,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            rc, out, err = run_bin(bin_path)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), "trap assertion ran")

    def test_prefixed_test_with_parameters_is_selected(self):
        with tempfile.TemporaryDirectory(prefix="terse_test_") as tmp:
            test_dir = os.path.join(tmp, "tst")
            os.makedirs(test_dir)
            src_path = os.path.join(test_dir, "t_param.te")
            with open(src_path, "w", encoding="utf-8") as f:
                f.write("fn t_requires_input(value: long) { pr(value) }")
            build = subprocess.run(
                [sys.executable, TERSEC, "build", src_path, "-o", os.path.join(tmp, "t_param")],
                capture_output=True,
                text=True,
                cwd=ROOT,
            )
        self.assertNotEqual(build.returncode, 0)
        self.assertIn("expects 1 argument(s), got 0", build.stdout + build.stderr)


class TestFix(unittest.TestCase):
    def test_fix_local(self):
        src = textwrap.dedent("""\
            fix N: long = 7
            go N + 1
        """)
        assert_result(self, src, "8")


class TestTypeAliases(unittest.TestCase):
    def test_alias_in_binding_parameter_and_return(self):
        src = textwrap.dedent("""\
            type Count = long
            fn add_one(value: Count) -> Count = value + 1
            go {
              val result: Count = add_one(41)
              result
            }
        """)
        assert_result(self, src, "42")

    def test_alias_to_typed_list(self):
        src = textwrap.dedent("""\
            type Names = [str]
            go {
              val names: Names = ["a", "b"]
              len(names)
            }
        """)
        assert_result(self, src, "2")

    def test_alias_mismatch_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            type Count = long
            go {
              val n: Count = "text"
              n
            }
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":3:\d+: type error: 'n' declared 'long' but value is 'str'"
        )

    def test_alias_cycle_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            type A = B
            type B = A
            go 0
        """))
        self.assertNotEqual(code, 0)
        self.assertIn("cyclic type alias", log)

    def test_unknown_alias_target_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            type MissingType = NoSuchType
            go 0
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":1:\d+: type error: unknown type 'NoSuchType' in type alias 'MissingType'"
        )

    def test_duplicate_alias_location(self):
        _, code, log = compile_src(textwrap.dedent("""\
            type Count = long
            type Count = str
            go 0
        """))
        self.assertNotEqual(code, 0)
        self.assertRegex(
            log,
            r":2:\d+: type error: duplicate type alias 'Count'"
        )

    def test_alias_in_record_tuple_map_and_fix(self):
        src = textwrap.dedent("""\
            type Count = long
            type Pair = (Count, str)
            type Counts = {str: Count}
            fix LIMIT: Count = 7
            PairRecord { value: Count }
            fn make() -> PairRecord { PairRecord { value: LIMIT } }
            go {
              val pair: Pair = (3, "ok")
              var counts: Counts = {:}
              counts["a"] = 3
              val first, second = pair
              make().value + counts["a"] + first
            }
        """)
        assert_result(self, src, "13")

    def test_pub_alias_import(self):
        with tempfile.TemporaryDirectory(prefix="terse_alias_module_") as tmp:
            tst_dir = os.path.join(tmp, "tst")
            os.makedirs(tst_dir)
            module_path = os.path.join(tst_dir, "aliasmod.te")
            test_path = os.path.join(tst_dir, "t_aliasmod.te")
            with open(module_path, "w", encoding="utf-8") as f:
                f.write(textwrap.dedent("""\
                    pub type Count = long
                    pub fn add_one(value: Count) -> Count = value + 1
                """))
            with open(test_path, "w", encoding="utf-8") as f:
                f.write(textwrap.dedent("""\
                    use aliasmod
                    go pr(add_one(41))
                """))
            out = os.path.join(tmp, "t_aliasmod")
            build = subprocess.run(
                [sys.executable, TERSEC, "build", test_path, "-o", out],
                capture_output=True,
                text=True,
                cwd=ROOT,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            rc, output, err = run_bin(out)
            self.assertEqual(rc, 0, err)
            self.assertEqual(output.strip(), "42")


class TestEnums(unittest.TestCase):
    def test_std_option_and_result_helpers(self):
        src = textwrap.dedent("""\
            use std.option
            use std.result
            go {
              pr(option.unwrap_or(option.some(9), 0))
              pr(option.unwrap_or(option.none(), 7))
              pr(result.unwrap_or(result.ok(3), -1))
              pr(result.unwrap_or(result.err("nope"), -1))
            }
        """)
        rc, out, err = compile_and_run(src)
        self.assertEqual(rc, 0, err)
        self.assertEqual([line for line in out.splitlines() if line], ["9", "7", "3", "-1"])

    def test_option_pattern(self):
        src = textwrap.dedent("""\
            en Option {
              Some(long),
              None
            }
            fn unwrap(o: Option) -> long =
              if o {
                Option.Some(n) => n
                Option.None => 0
              }
            go unwrap(Option.Some(9))
        """)
        assert_result(self, src, "9")


class TestIo(unittest.TestCase):
    def test_io_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="terse_io_") as d:
            path = os.path.join(d, "f.txt").replace("\\", "/")
            src = (
                "use std.io\n"
                "go {\n"
                f'  io.out("{path}", "hello")\n'
                f'  pr(io.in("{path}"))\n'
                "}\n"
            )
            rc, out, err = compile_and_run(src)
            self.assertIn("hello", out)

    def test_io_dir_recursive(self):
        with tempfile.TemporaryDirectory(prefix="terse_dir_") as d:
            nested = os.path.join(d, "nested")
            os.mkdir(nested)
            with open(os.path.join(nested, "file.txt"), "w", encoding="utf-8") as f:
                f.write("hello")
            root = d.replace("\\", "/")
            src = (
                "use std.io\n"
                "go {\n"
                f'  val paths: [str] = io.dir("{root}")\n'
                "  pr(len(paths))\n"
                "}"
            )
            assert_result(self, src, "2")


class TestProcess(unittest.TestCase):
    def test_prc_exec_returns_output(self):
        src = 'use std.prc\ngo pr(prc.exec("printf terse-prc-ok"))'
        assert_result(self, src, "terse-prc-ok")


class TestMaps(unittest.TestCase):
    def test_map_put_get(self):
        src = (
            "go {\n"
            "  var m: {str: long} = {:}\n"
            '  m["a"] = 3\n'
            '  m["a"]\n'
            "}\n"
        )
        assert_result(self, src, "3")


class TestPipeMap(unittest.TestCase):
    def test_pipe_map_sum(self):
        src = textwrap.dedent("""\
            fn double(n: long) -> long = n * 2
            fn sum(xs: [long]) -> long {
              var total = 0
              lp x:xs {
                total += x
              }
              total
            }
            go {
              val xs = [1, 2, 3]
              xs |> map(double) |> sum()
            }
        """)
        assert_result(self, src, "12")


if __name__ == "__main__":
    unittest.main()
