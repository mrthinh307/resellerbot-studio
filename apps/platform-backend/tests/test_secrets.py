from unittest import TestCase

from resellerbot_studio.security import SecretCipher, generate_encryption_key, mask_secret


class SecretSecurityTests(TestCase):
    def test_encrypt_decrypt_round_trip(self) -> None:
        key = generate_encryption_key()
        cipher = SecretCipher(key)
        plaintext = "123456789:AAH-example-bot-token-secret"
        ciphertext = cipher.encrypt(plaintext)
        self.assertNotEqual(ciphertext, plaintext)
        self.assertEqual(cipher.decrypt(ciphertext), plaintext)

    def test_rejects_invalid_or_wrong_key(self) -> None:
        with self.assertRaises(ValueError):
            SecretCipher("invalid-key")

        cipher_one = SecretCipher(generate_encryption_key())
        cipher_two = SecretCipher(generate_encryption_key())
        encrypted = cipher_one.encrypt("secret-value")
        with self.assertRaises(ValueError):
            cipher_two.decrypt(encrypted)

    def test_mask_secret_never_exposes_full_value(self) -> None:
        self.assertIsNone(mask_secret(None))
        self.assertIsNone(mask_secret(""))
        self.assertEqual(mask_secret("short"), "***")
        masked = mask_secret("123456789:AAH_token_value_9876")
        self.assertEqual(masked, "123456***9876")
