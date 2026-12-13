"""A copy downloaded from GitHub runs on its own: paths default to the desk folder, the bundled TradingAgents code is
used, a browser is found for PDFs, and start.bat's launcher finds a running desk or a port in use."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from importlib.util import find_spec
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from desk import config, launch

ROOT = Path(__file__).resolve().parents[1]


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        shutil.copyfile(ROOT / "config.example.toml", self.tmp / "config.example.toml")
        self.stack.enter_context(patch.object(config, "ROOT", self.tmp))
        self.local = self.tmp / "config.toml"
        self.stack.enter_context(patch.object(config, "CONFIG", self.local))
        config.settings.cache_clear()
        self.addCleanup(config.settings.cache_clear)

    def test_empty_paths_mean_the_desk_folder_and_its_own_python(self):
        self.stack.enter_context(patch.object(config, "find_browser", lambda: "C:/fixture/msedge.exe"))
        p = config.settings()["paths"]
        self.assertEqual(p["runs_dir"], str(self.tmp / "runs"))
        self.assertEqual(p["skill_dir"], str(self.tmp / "skill"))
        self.assertEqual(p["ta_python"], sys.executable)
        self.assertEqual(p["edge"], "C:/fixture/msedge.exe")
        self.assertTrue((self.tmp / "runs").is_dir())
        self.assertEqual({k: v for k, v in config.settings()["org"].items() if k != "backups"}, {})
        self.assertEqual(config.settings()["org"]["backups"], {})

    def test_relative_paths_are_taken_from_the_desk_folder(self):
        absolute = self.tmp / "elsewhere" / "python.exe"
        self.local.write_text("[paths]\nruns_dir = 'data/my-runs'\nskill_dir = '../shared/skill'\n"
                              f"ta_python = {json.dumps(str(absolute))}\nedge = 'tools/chrome.exe'\n", encoding="utf-8")
        p = config.settings()["paths"]
        self.assertEqual(p["runs_dir"], str(self.tmp / "data" / "my-runs"))
        self.assertEqual(p["skill_dir"], str(self.tmp / ".." / "shared" / "skill"))
        self.assertEqual(p["ta_python"], str(absolute))
        self.assertEqual(p["edge"], str(self.tmp / "tools" / "chrome.exe"))

    def test_find_browser_prefers_edge_then_chrome_then_path(self):
        pf = self.tmp / "pf"
        chrome = pf / "Google" / "Chrome" / "Application" / "chrome.exe"
        chrome.parent.mkdir(parents=True)
        chrome.write_bytes(b"")
        env = {"ProgramFiles(x86)": str(self.tmp / "none"), "ProgramFiles": str(pf), "LOCALAPPDATA": ""}
        with patch.dict(os.environ, env), patch.object(config.shutil, "which", lambda name: None):
            self.assertEqual(config.find_browser(), str(chrome))
            edge = pf / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            edge.parent.mkdir(parents=True)
            edge.write_bytes(b"")
            self.assertEqual(config.find_browser(), str(edge))
        with patch.dict(os.environ, {"ProgramFiles(x86)": "", "ProgramFiles": "", "LOCALAPPDATA": ""}):
            with patch.object(config.shutil, "which", lambda name: "/usr/bin/chromium" if name == "chromium" else None):
                self.assertEqual(config.find_browser(), "/usr/bin/chromium")
            with patch.object(config.shutil, "which", lambda name: None):
                self.assertEqual(config.find_browser(), "")

    def test_no_browser_means_a_plain_error_for_pdf(self):
        from desk.report import build
        self.stack.enter_context(patch.object(config, "find_browser", lambda: ""))
        with self.assertRaises(RuntimeError) as err:
            build.print_pdf(self.tmp / "r.html", self.tmp / "r.pdf")
        self.assertIn("Edge", str(err.exception))


class BundleTest(unittest.TestCase):
    """The skill and the TradingAgents code it needs ship inside the repository."""

    def test_skill_and_vendor_are_in_the_desk_folder(self):
        for rel in ("skill/SKILL.md", "skill/references/roles.md", "skill/scripts/ta_data.py",
                    "skill/scripts/ta_compute.mjs", "vendor/tradingagents-0.7.1/LICENSE",
                    "vendor/tradingagents-0.7.1/tradingagents/dataflows/router.py",
                    "vendor/tradingagents-1.0.2/compute.mjs", "vendor/tradingagents-1.0.2/LICENSE"):
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_scripts_find_the_bundled_data_layer(self):
        source = (ROOT / "skill" / "scripts" / "ta_common.py").read_text(encoding="utf-8")
        self.assertIn('HERE.parents[1] / "vendor" / "tradingagents-0.7.1"', source)
        if find_spec("yfinance") is None:
            self.skipTest("the data packages of requirements.txt are not installed here")
        code = ("import os, sys; os.environ.pop('TRADINGAGENTS_REPO', None); sys.path.insert(0, sys.argv[1]); "
                "import ta_common; print(ta_common.REPO.resolve())")
        out = subprocess.run([sys.executable, "-c", code, str(ROOT / "skill" / "scripts")], capture_output=True,
                             text=True, timeout=60, env={k: v for k, v in os.environ.items() if k != "TRADINGAGENTS_REPO"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(Path(out.stdout.strip()), (ROOT / "vendor" / "tradingagents-0.7.1").resolve())

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_compute_runs_on_the_bundled_code(self):
        js = (f"const m = await import({json.dumps((ROOT / 'vendor' / 'tradingagents-1.0.2' / 'compute.mjs').as_uri())});"
              "const r = m.evaluate('1 + 2 * 3', {}); console.log(JSON.stringify(r));")
        out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), {"value": 7})


class _Health(BaseHTTPRequestHandler):
    body = b'{"ok": true, "version": "test"}'

    def do_GET(self):  # noqa: N802
        self.send_response(200 if self.path == "/api/health" else 404)
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


class LaunchTest(unittest.TestCase):
    def serve(self, handler) -> int:
        httpd = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def test_running_desk_is_found_and_other_programs_are_not_mistaken_for_it(self):
        port = self.serve(_Health)
        self.assertTrue(launch.running(port))
        self.assertTrue(launch.port_taken(port))

        class Other(_Health):
            body = b"<html>not the desk</html>"
        other = self.serve(Other)
        self.assertFalse(launch.running(other))
        self.assertTrue(launch.port_taken(other))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        self.assertFalse(launch.running(free))
        self.assertFalse(launch.port_taken(free))

    def test_start_refuses_a_port_another_program_uses(self):
        class Other(_Health):
            body = b"{}"
        port = self.serve(Other)
        with patch.object(launch, "port", lambda: port), patch.object(launch, "serve") as serve, \
                patch("builtins.print"):
            self.assertEqual(launch.start(), 1)
            serve.assert_not_called()

    def test_start_beside_another_folders_desk_explains_instead_of_failing(self):
        class OtherDesk(_Health):
            def do_POST(self):  # noqa: N802  that desk's token is not this folder's
                self.send_response(401)
                self.end_headers()
        port = self.serve(OtherDesk)
        printed = []
        with patch.object(launch, "port", lambda: port), patch.object(launch, "serve") as serve, \
                patch.object(launch, "api_token", lambda: "rd_fixture"), \
                patch.object(launch.webbrowser, "open") as browser, \
                patch("builtins.print", lambda *a, **k: printed.append(" ".join(map(str, a)))):
            self.assertEqual(launch.start(), 1)
            serve.assert_not_called()
            browser.assert_not_called()
        self.assertIn("another copy of Research Desk", printed[-1])

    def test_start_on_a_running_desk_only_opens_a_tab(self):
        port = self.serve(_Health)
        with patch.object(launch, "port", lambda: port), patch.object(launch, "serve") as serve, \
                patch.object(launch, "link_from_running", lambda p: f"http://127.0.0.1:{p}/#connect=fixture"), \
                patch.object(launch.webbrowser, "open") as browser, patch("builtins.print"):
            self.assertEqual(launch.start(), 0)
            serve.assert_not_called()
            browser.assert_called_once_with(f"http://127.0.0.1:{port}/#connect=fixture")


if __name__ == "__main__":
    unittest.main()
