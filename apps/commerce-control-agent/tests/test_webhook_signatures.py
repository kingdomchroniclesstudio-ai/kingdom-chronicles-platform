import base64
import hashlib
import hmac
import time
import unittest

from app.main import (
    verify_paystack_legacy_signature,
    verify_paystack_signature,
    verify_printful_signature,
    verify_woocommerce_signature,
)


class SignatureVerificationTests(unittest.TestCase):
    def setUp(self):
        self.body = b'{"event":"charge.success","data":{"id":123,"amount":5000,"currency":"USD"}}'

    def test_paystack_current_signature(self):
        secret = "whsec_example_signing_secret"
        timestamp = str(int(time.time()))
        digest = hmac.new(secret.encode(), timestamp.encode() + b"." + self.body, hashlib.sha512).hexdigest()
        header = f"t={timestamp},v1=whk_example:{digest}"
        self.assertTrue(verify_paystack_signature(self.body, header, secret))

    def test_paystack_rejects_old_timestamp(self):
        secret = "whsec_example_signing_secret"
        timestamp = str(int(time.time()) - 1000)
        digest = hmac.new(secret.encode(), timestamp.encode() + b"." + self.body, hashlib.sha512).hexdigest()
        header = f"t={timestamp},v1=whk_example:{digest}"
        self.assertFalse(verify_paystack_signature(self.body, header, secret))

    def test_paystack_legacy_signature(self):
        secret = "sk_test_example"
        digest = hmac.new(secret.encode(), self.body, hashlib.sha512).hexdigest()
        self.assertTrue(verify_paystack_legacy_signature(self.body, digest, secret))

    def test_woocommerce_signature(self):
        secret = "woocommerce-webhook-secret"
        digest = hmac.new(secret.encode(), self.body, hashlib.sha256).digest()
        header = base64.b64encode(digest).decode()
        self.assertTrue(verify_woocommerce_signature(self.body, header, secret))

    def test_printful_signature(self):
        secret = bytes.fromhex("aabbccddeeff00112233445566778899")
        digest = hmac.new(secret, self.body, hashlib.sha256).hexdigest()
        self.assertTrue(verify_printful_signature(self.body, digest, secret.hex()))

    def test_wrong_signature_is_rejected(self):
        self.assertFalse(verify_woocommerce_signature(self.body, "bad", "secret"))
        self.assertFalse(verify_printful_signature(self.body, "bad", "aabb"))
        self.assertFalse(verify_paystack_signature(self.body, "t=1,v1=wrong", "secret"))


if __name__ == "__main__":
    unittest.main()
