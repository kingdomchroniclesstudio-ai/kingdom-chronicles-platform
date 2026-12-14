import json
import unittest
from unittest.mock import Mock, patch

from app.notifications import normalize_push_subscription, send_resend_email


class PushSubscriptionValidationTests(unittest.TestCase):
    def setUp(self):
        self.valid = {
            "endpoint": "https://push.example.test/send/abc123",
            "keys": {
                "p256dh": "A" * 65,
                "auth": "B" * 22,
            },
            "expirationTime": None,
        }

    def test_normalizes_only_required_fields(self):
        result = normalize_push_subscription(self.valid)
        self.assertEqual(set(result), {"endpoint", "p256dh", "auth"})
        self.assertEqual(result["endpoint"], self.valid["endpoint"])

    def test_rejects_non_https_endpoint(self):
        data = dict(self.valid, endpoint="http://push.example.test/send/abc")
        with self.assertRaises(ValueError):
            normalize_push_subscription(data)

    def test_rejects_missing_keys(self):
        with self.assertRaises(ValueError):
            normalize_push_subscription({"endpoint": self.valid["endpoint"]})

    def test_rejects_invalid_key_material(self):
        data = {
            "endpoint": self.valid["endpoint"],
            "keys": {"p256dh": "not a key", "auth": "B" * 22},
        }
        with self.assertRaises(ValueError):
            normalize_push_subscription(data)


class ResendEmailTests(unittest.TestCase):
    @patch("app.notifications.urlopen")
    def test_sends_authenticated_idempotent_plain_text_email(self, mocked_urlopen):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'{"id":"email_test_123"}'
        mocked_urlopen.return_value = response

        result = send_resend_email(
            api_key="re_test_key",
            from_address="Commerce Alerts <alerts@example.com>",
            recipient="owner@example.com",
            subject="Payment confirmed",
            message="A payment was recorded.",
            idempotency_key="commerce-alert-42",
        )

        self.assertEqual(result, "email_test_123")
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.resend.com/emails")
        self.assertEqual(request.get_header("Authorization"), "Bearer re_test_key")
        self.assertEqual(request.get_header("Idempotency-key"), "commerce-alert-42")
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["to"], ["owner@example.com"])
        self.assertEqual(body["text"], "A payment was recorded.")

    def test_requires_all_sender_settings(self):
        with self.assertRaises(RuntimeError):
            send_resend_email(
                api_key="",
                from_address="",
                recipient="",
                subject="Test",
                message="Test",
                idempotency_key="test",
            )


if __name__ == "__main__":
    unittest.main()
