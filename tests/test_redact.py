import unittest

from nowuseeme.redact import mask


class RedactTest(unittest.TestCase):
    def test_mask_tokens(self):
        cases = [
            "key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123",
            "openai sk-abcdefghijklmnopqrstuvwx",
            "gh ghp_abcdefghijklmnopqrstuvwxyz0123456789",
            "slack xoxb-123456789012-abcdefghij",
            "aws AKIAABCDEFGHIJKLMNOP",
        ]
        for text in cases:
            out = mask(text)
            self.assertIn("***", out, text)
            self.assertNotRegex(out, r"(sk-|ghp_|xoxb-|AKIA)[A-Za-z0-9]{8,}")

    def test_mask_password_assignment(self):
        self.assertEqual(mask("password=hunter2 next"), "password=*** next")
        self.assertEqual(mask("API_KEY: abc123def"), "API_KEY: ***")

    def test_mask_url_credentials(self):
        self.assertEqual(mask("https://user:pass@host/x"), "https://user:***@host/x")

    def test_plain_text_untouched(self):
        text = "Implement login on src/auth.py:42 (commit 9f2c1ab)"
        self.assertEqual(mask(text), text)


if __name__ == "__main__":
    unittest.main()
