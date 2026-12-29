"""The "Publish to the store" step of action.yml, run as the runner runs it, against a store of this test's own.

    python3 -m unittest discover -s tests -p "*_test.py"

Needs bash, jq and curl, as the step does. Nothing leaves the machine, and the waits are written down, not waited.
"""
import http.server
import json
import os
import pathlib
import re
import subprocess
import tempfile
import threading
import unittest

ACTION = pathlib.Path(__file__).resolve().parent.parent / "action.yml"
PARSED = (200, {}, {"packageId": "Acme.Widget", "version": "1.0.0", "nupkgUploadId": "u1", "hasMarker": True})
PUBLISHED = (200, {}, {"slug": "acme-widget"})
BUSY = {"message": "The store is busy unpacking another package."}


def step(name):
    """The script of one step, taken out of action.yml as it stands."""
    lines = ACTION.read_text(encoding="utf-8").splitlines()
    begin = lines.index(f"    - name: {name}")
    begin = next(i for i in range(begin, len(lines)) if lines[i] == "      run: |") + 1
    end = next((i for i in range(begin, len(lines)) if lines[i].strip() and not lines[i].startswith("        ")), len(lines))
    return "\n".join(line[8:] for line in lines[begin:end])


class Store(http.server.ThreadingHTTPServer):
    """Answers each address by its list, the last answer over and over, and gives out GitHub's tokens."""

    def __init__(self, **answers):
        super().__init__(("127.0.0.1", 0), Handler)
        self.answers = {"/api/extensions/parse-nupkg": answers.get("parse", [PARSED]), "/api/extensions/pack-folder": [PARSED],
                        "/api/extensions": answers.get("publish", [PUBLISHED]), "/api/storage/upload": answers.get("upload", [])}
        self.asked, self.tokens, self.tokens_left, self.packed = [], 0, answers.get("tokens", 100), None
        self.names, self.published = [], None

    def times(self, path):
        return sum(1 for asked, _ in self.asked if asked == path)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.tokens += 1
        self.say(200, {}, {"value": f"jwt-{self.server.tokens}"} if self.server.tokens <= self.server.tokens_left else {})

    def do_POST(self):
        sent = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path.endswith("/pack-folder"):
            self.server.packed = sent
        elif self.path.endswith("/upload"):
            self.server.names.append(re.search(rb'filename="([^\r\n]*)"', sent)[1].decode())
        elif self.path == "/api/extensions":
            self.server.published = sent
        self.server.asked.append((self.path, self.headers.get("X-GitHub-OIDC-Token") or self.headers.get("Authorization")))
        answers = self.server.answers[self.path]
        self.say(*(answers.pop(0) if len(answers) > 1 else answers[0]))

    def say(self, status, headers, body):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class PublishStepTest(unittest.TestCase):

    def run_step(self, store, files=(), **inputs):
        """What came of the run: its exit code, all it printed, the waits it made, and the reason left for the failure report."""
        threading.Thread(target=store.serve_forever, daemon=True).start()
        self.addCleanup(store.server_close)
        self.addCleanup(store.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        work = pathlib.Path(folder.name)
        (work / "widget.nupkg").write_bytes(b"PK")
        (work / "out" / "ru").mkdir(parents=True)
        (work / "out" / "Acme.dll").write_bytes(b"MZ")
        (work / "out" / "ru" / "Acme.resources.dll").write_bytes(b"MZ")
        for name in files:
            (work / "out" / name).write_bytes(b"x")
        (work / "bin").mkdir()
        sleep = work / "bin" / "sleep"
        sleep.write_text(f'#!/bin/sh\necho "$1" >> "{work}/waits"\n')
        sleep.chmod(0o755)
        host = f"http://127.0.0.1:{store.server_port}"
        env = {**os.environ, "PATH": f"{work / 'bin'}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(work),
               "GITHUB_OUTPUT": str(work / "output"), "GITHUB_STEP_SUMMARY": str(work / "summary"), "API": f"{host}/api",
               "NUPKG_INPUT": str(work / "widget.nupkg"), "TOKEN": "esk_key", "DRY_RUN": "false", "LICENSED": "false",
               **{name: "" for name in ("NUPKG_PACKED", "FOLDER", "STAMP_VERSION", "CATEGORY", "SUMMARY", "PRICE", "MONTHLY_PRICE", "TRIAL_DAYS",
                                        "ACTIONS_ID_TOKEN_REQUEST_URL")}, **inputs}
        if "TOKEN" in inputs:
            env.update(ACTIONS_ID_TOKEN_REQUEST_URL=f"{host}/token?a=b", ACTIONS_ID_TOKEN_REQUEST_TOKEN="runner")
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(name, None)
        done = subprocess.run(["bash", "-c", step("Publish to the store")], env=env, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        waits = (work / "waits").read_text().split() if (work / "waits").exists() else []
        refusal = work / "ency-store-refusal.txt"
        return done.returncode, done.stdout.decode(), waits, refusal.read_text() if refusal.exists() else ""

    def test_a_busy_store_is_asked_again_after_the_wait_it_names(self):
        for status in (503, 429):
            for where in ("parse", "publish"):
                with self.subTest(status=status, where=where):
                    last = PARSED if where == "parse" else PUBLISHED
                    store = Store(**{where: [(status, {"Retry-After": "60"}, BUSY), last]})

                    code, said, waits, refusal = self.run_step(store)

                    self.assertEqual((0, ["60"], ""), (code, waits, refusal), said)
                    self.assertIn("PUBLISHED Acme.Widget 1.0.0", said)
                    self.assertIn(f"HTTP {status}", said)
                    self.assertIn("again in 60 s (1 of 3)", said)
                    self.assertNotIn("::error::", said)

    def test_a_store_that_stays_busy_is_asked_three_times_more_and_no_further(self):
        store = Store(publish=[(503, {"Retry-After": "60"}, BUSY)])

        code, said, waits, refusal = self.run_step(store)

        self.assertNotEqual(0, code)
        self.assertEqual(["60"] * 3, waits)
        self.assertEqual(4, store.times("/api/extensions"))
        self.assertIn("::error::HTTP 503 — The store is busy", said)
        self.assertTrue(refusal.startswith("HTTP 503 — The store is busy"), refusal)

    def test_what_is_no_busy_store_is_not_asked_again(self):
        for status, headers in ((503, {}), (429, {}), (502, {"Retry-After": "5"}), (504, {"Retry-After": "5"}), (400, {"Retry-After": "5"}),
                                (503, {"Retry-After": "121"}), (503, {"Retry-After": "soon"}), (503, {"Retry-After": "-5"}),
                                (503, {"Retry-After": "Sun, 27 Dec 2026 12:00:00 GMT"})):
            with self.subTest(status=status, headers=headers):
                store = Store(publish=[(status, headers, BUSY), PUBLISHED])

                code, said, waits, _ = self.run_step(store)

                self.assertNotEqual(0, code)
                self.assertEqual(([], 1), (waits, store.times("/api/extensions")), said)
                self.assertIn(f"::error::HTTP {status} — The store is busy", said)

    def test_the_longest_wait_is_two_minutes(self):
        code, said, waits, _ = self.run_step(Store(publish=[(503, {"retry-after": "120"}, BUSY), PUBLISHED]))

        self.assertEqual((0, ["120"]), (code, waits), said)

    def test_githubs_token_is_taken_anew_after_a_wait(self):
        """It lives five minutes, and the waits may be longer."""
        store = Store(parse=[(503, {"Retry-After": "120"}, BUSY), PARSED])

        code, said, _, _ = self.run_step(store, TOKEN="")

        self.assertEqual(0, code, said)
        first, again, publish = [token for _, token in store.asked]
        self.assertEqual("jwt-1", first)
        self.assertNotEqual("jwt-1", again)
        self.assertNotEqual("jwt-1", publish)

    def test_a_token_github_does_not_give_after_a_wait_fails_the_run(self):
        store = Store(parse=[(503, {"Retry-After": "120"}, BUSY), PARSED], tokens=1)

        code, said, _, _ = self.run_step(store, TOKEN="")

        self.assertNotEqual(0, code)
        self.assertEqual(1, len(store.asked), said)
        self.assertIn("::error::could not obtain a GitHub OIDC token.", said)

    def test_a_file_of_the_build_output_is_sent_again_and_counted_once(self):
        store = Store(upload=[(503, {"Retry-After": "60"}, BUSY), (200, {}, {"uploadId": "f1"}), (200, {}, {"uploadId": "f2"})])

        code, said, waits, _ = self.run_step(store, NUPKG_INPUT="", FOLDER="out")

        self.assertEqual((0, ["60"], 3), (code, waits, store.times("/api/storage/upload")), said)
        self.assertEqual({"fileUploadIds": ["f1", "f2"], "paths": ["Acme.dll", "ru/Acme.resources.dll"]}, json.loads(store.packed))

    def test_words_beyond_ascii_reach_the_store_whole(self):
        store = Store(upload=[(200, {}, {"uploadId": "f"})])
        summary = 'Drills "holes" — 5° steps, für alle, 日本語, C:\\dir'
        names = ["größe; and 'more'.txt", "ru/Инструкция.txt"]

        code, said, _, _ = self.run_step(store, files=names, NUPKG_INPUT="", FOLDER="out", SUMMARY=summary)

        self.assertEqual(0, code, said)
        self.assertEqual({"Acme.dll", "Acme.resources.dll", names[0], "Инструкция.txt"}, set(store.names))
        self.assertEqual({"Acme.dll", "ru/Acme.resources.dll", *names}, set(json.loads(store.packed)["paths"]))
        self.assertEqual(summary, json.loads(store.published)["description"])

    def test_a_control_character_in_a_name_stops_the_run_before_anything_is_sent(self):
        for name in ("two\nlines.txt", "tab\there.txt", "del\x7f.txt"):
            with self.subTest(name=name):
                store = Store(upload=[(200, {}, {"uploadId": "f"})])

                code, said, _, _ = self.run_step(store, files=[name], NUPKG_INPUT="", FOLDER="out")

                self.assertNotEqual(0, code)
                self.assertEqual([], store.asked, said)
                self.assertIn("holds a control character", said)

    def test_without_a_wait_githubs_token_is_taken_once(self):
        store = Store()

        code, said, waits, _ = self.run_step(store, TOKEN="")

        self.assertEqual((0, [], 1), (code, waits, store.tokens), said)


class ReportTest(unittest.TestCase):

    def test_a_linux_runner_can_start_the_report(self):
        """The steps call report.sh as a program, and there it is one only by the mode git keeps."""
        kept = subprocess.run(["git", "ls-files", "-s", "report.sh"], cwd=ACTION.parent, stdout=subprocess.PIPE, check=True).stdout.decode()

        self.assertTrue(kept.startswith("100755 "), kept)


if __name__ == "__main__":
    unittest.main()
