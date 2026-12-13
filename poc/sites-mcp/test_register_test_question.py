import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import register_test_question as register

QUESTION_ID = "730181ca-13a6-483f-a30c-e847c361e76c"
MULTILINE = "한국어 첫 줄\n\n  공백과 줄바꿈 \n마지막 줄 "


def extract_payload(message):
    return json.loads(message[message.index("{"):message.rindex("}") + 1])


class QuestionRegistrationTests(unittest.TestCase):
    def test_interactive_input_keeps_blank_lines_and_spaces(self):
        with patch.object(register.sys, "stdin", StringIO(MULTILINE + "\n/done\n")), redirect_stderr(StringIO()):
            self.assertEqual(register.read_question(None), MULTILINE)

    def test_file_input_has_no_newline_normalization(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "question.txt"
            question = "한글\r\n\r\n문장\n"
            path.write_bytes(question.encode("utf-8"))
            self.assertEqual(register.read_question(path), question)

    def test_modes_keep_identical_json_and_project_has_no_explicit_call(self):
        question = MULTILINE + "\n`````"
        options = {"provider": "claude", "model": "claude-sonnet-5-5", "reasoning_effort": "medium",
                   "web_search": True}
        expected = {"test_question_id": QUESTION_ID, "question": question, **options}
        explicit = register.chat_message(question, QUESTION_ID, options, "explicit")
        project = register.chat_message(question, QUESTION_ID, options, "project")
        self.assertEqual(extract_payload(explicit), expected)
        self.assertEqual(extract_payload(project), expected)
        self.assertIn("crosscheck 도구를 직접 한 번 호출", explicit)
        self.assertTrue(project.startswith("``````json"))
        self.assertNotIn("호출", project)

    @patch.object(register.subprocess, "run")
    def test_clipboard_uses_utf8_and_safely_falls_back(self, run):
        with patch.object(register.sys, "platform", "darwin"):
            self.assertTrue(register.copy_to_clipboard(MULTILINE))
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["/usr/bin/pbcopy"])
            self.assertEqual(run.call_args.kwargs["input"], MULTILINE.encode("utf-8"))
            run.side_effect = subprocess.TimeoutExpired("pbcopy", 5)
            self.assertFalse(register.copy_to_clipboard(MULTILINE))

    @patch.object(register, "build_opener")
    @patch.object(register.getpass, "getpass")
    def test_successful_registration_generates_no_credential_in_the_message(self, getpass, build):
        site_token, owner_token = "secret-site", "b" * 64
        getpass.side_effect = [site_token, owner_token]
        reply = build.return_value.open.return_value.__enter__.return_value
        reply.status = 201
        reply.read.return_value = json.dumps({
            "status": "registered", "test_question_id": QUESTION_ID, "expires_at": "2026-12-13T12:50:00Z",
        }).encode()
        stdout, stderr = StringIO(), StringIO()
        stdin = MagicMock()
        stdin.isatty.return_value = True
        with (
            patch.object(register.sys, "stdin", stdin),
            patch.object(register.sys, "argv", ["register_test_question.py", "--web-search"]),
            patch.object(register, "read_question", return_value=MULTILINE),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            self.assertEqual(register.main(), 0)
        request = build.return_value.open.call_args.args[0]
        expected = {"question": MULTILINE, "provider": "gpt", "model": "gpt-6.1-sol",
                    "reasoning_effort": "medium", "web_search": True}
        self.assertEqual(json.loads(request.data), expected)
        self.assertEqual(extract_payload(stdout.getvalue()), {**expected, "test_question_id": QUESTION_ID})
        self.assertIn(QUESTION_ID, stderr.getvalue())
        self.assertNotIn(site_token, stdout.getvalue() + stderr.getvalue())
        self.assertNotIn(owner_token, stdout.getvalue() + stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
