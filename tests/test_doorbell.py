import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from socket import create_connection
from subprocess import CompletedProcess
from unittest.mock import patch

from agent import doorbell

CODE = "/a-secret-code"
STARTED = CompletedProcess([], 0, stdout="{}", stderr="")
AT_WORK = CompletedProcess([], 1, stdout="", stderr='status=409 body={"error":{"code":"automation_running"}}')
BROKEN = CompletedProcess([], 1, stdout="", stderr="status=500")


def open_doorbell(test: unittest.TestCase, ring) -> int:
    """A doorbell on this computer, until the end of the test. Returns its port."""
    bell = doorbell.listen(CODE, ring, port=0)
    threading.Thread(target=bell.serve_forever, args=[0.01], daemon=True).start()
    test.addCleanup(bell.server_close)
    test.addCleanup(bell.shutdown)
    return bell.server_port


def request(port: int, method: str, path: str, body: bytes = b"sealed") -> int:
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, body)
        return connection.getresponse().status
    finally:
        connection.close()


class Bell(unittest.TestCase):
    def setUp(self):
        self.rings = 0
        self.agent_starts = True
        self.port = open_doorbell(self, self.ring)

    def ring(self) -> bool:
        self.rings += 1
        return self.agent_starts

    def test_a_notification_rings(self):
        self.assertEqual(request(self.port, "POST", CODE), 201)
        self.assertEqual(self.rings, 1)

    def test_nothing_else_does(self):
        for path in ("/", "/doorbell", CODE[:-1], CODE + "/", CODE + "?", CODE.upper()):
            with self.subTest(path=path):
                self.assertEqual(request(self.port, "POST", path), 404)
        for method in ("GET", "HEAD", "PUT", "DELETE"):
            with self.subTest(method=method):
                self.assertEqual(request(self.port, method, CODE, body=b""), 501)
        with create_connection(("127.0.0.1", self.port), timeout=5) as connection:
            connection.sendall("POST /caffè HTTP/1.1\r\n\r\n".encode())
            self.assertIn(b" 404 ", connection.recv(100))
        self.assertEqual(self.rings, 0)

    def test_it_says_when_the_agent_does_not_start(self):
        self.agent_starts = False
        self.assertEqual(request(self.port, "POST", CODE), 503)

    def test_it_never_writes_the_code(self):
        with redirect_stderr(io.StringIO()) as errors, redirect_stdout(io.StringIO()) as output:
            request(self.port, "POST", CODE)
            request(self.port, "GET", CODE, body=b"")
        self.assertEqual(errors.getvalue() + output.getvalue(), "")


class Address(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.enterContext(patch.dict(os.environ, {"MASK4AI_FOLDER": folder.name}))
        self.enterContext(patch("logging.basicConfig"))
        self.listen = self.enterContext(patch.object(doorbell, "listen"))
        service = json.dumps({"service": {"public_url": "https://doorbell.example/"}})
        self.sprite = self.enterContext(patch("subprocess.run", return_value=CompletedProcess([], 0, stdout=service)))

    def test_without_a_doorbell(self):
        self.assertIsNone(doorbell.address(self.folder))

    def test_the_secret_code_is_made_once(self):
        doorbell.main()
        address = doorbell.address(self.folder)
        site, _, code = address.rpartition("/")
        self.assertEqual(site, "https://doorbell.example")
        self.assertGreaterEqual(len(code), 43, "32 random bytes")
        doorbell.main()
        self.assertEqual(doorbell.address(self.folder), address)
        self.assertEqual([call.args[0] for call in self.listen.call_args_list], [f"/{code}"] * 2)
        self.assertEqual(self.sprite.call_count, 1)

    @unittest.skipUnless(os.name == "posix", "Windows protects the user's folder instead")
    def test_only_the_agent_can_read_it(self):
        doorbell.main()
        self.assertEqual((self.folder / "doorbell.json").stat().st_mode & 0o777, 0o600)


class StartAgent(unittest.TestCase):
    def start(self, *answers: CompletedProcess) -> tuple[bool, list[float]]:
        """Whether the agent starts when the Sprite gives these answers, and the pauses before each of them."""
        with patch("subprocess.run", side_effect=answers) as run, patch("time.sleep") as sleep:
            started = doorbell.start_agent()
        for call in run.call_args_list:
            self.assertEqual(call.args[0], ["sprite-env", "automation", "run", "check-chat"])
        self.assertEqual(run.call_count, len(answers))
        return started, [call.args[0] for call in sleep.call_args_list]

    def test_at_once_when_it_sleeps(self):
        with self.assertLogs("agent.doorbell", "INFO"):
            self.assertEqual(self.start(STARTED), (True, [0]))

    def test_a_second_time_if_it_was_about_to_leave(self):
        with self.assertLogs("agent.doorbell", "INFO"):
            self.assertEqual(self.start(AT_WORK, STARTED), (True, [0, 5]))

    def test_not_needed_during_a_conversation(self):
        with self.assertLogs("agent.doorbell", "INFO") as logs:
            self.assertEqual(self.start(AT_WORK, AT_WORK), (True, [0, 5]))
        self.assertIn("already in the chat", logs.output[0])

    def test_a_sprite_that_does_not_answer_well(self):
        with self.assertLogs("agent.doorbell", "INFO") as logs:
            self.assertEqual(self.start(BROKEN, STARTED), (True, [0, 5]))
            self.assertEqual(self.start(BROKEN, BROKEN), (False, [0, 5]))
        self.assertIn("does not start: status=500", logs.output[1])


if __name__ == "__main__":
    unittest.main()
