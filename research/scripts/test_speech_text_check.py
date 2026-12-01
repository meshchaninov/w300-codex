import unittest

from speech_text_check import equivalent


class SpeechTextCheckTests(unittest.TestCase):
    def test_natural_readings(self):
        for written, spoken in (
            ('Сегодня 29 ноября.', 'Сегодня двадцать девятого ноября.'),
            ('21 рубль', 'двадцать один рубль'),
            ('100 рублей', 'сто рублей'),
            ('Минус 8 градусов', 'Минус восемь градусов'),
            ('Привет, Codex!', 'привет codex'),
        ):
            with self.subTest(written=written):
                self.assertTrue(equivalent(written, spoken))

    def test_changed_content_is_rejected(self):
        for written, spoken in (
            ('Сегодня 29 ноября', 'Сегодня двадцать восьмого ноября'),
            ('21 рубль', 'один двадцать рубль'),
            ('2.5 литра', 'двадцать пять литра'),
            ('007', 'семь'),
            ('8 градусов', 'минус восемь градусов'),
            ('-8 градусов', 'восемь градусов'),
            ('Привет', 'Да привет'),
            ('Ты меня слышишь?', 'Да, слышу.'),
            ('Дождя не будет', 'Дождя будет'),
            ('Сумма 100 рублей', 'Сумма сто долларов'),
        ):
            with self.subTest(written=written, spoken=spoken):
                self.assertFalse(equivalent(written, spoken))


if __name__ == '__main__':
    unittest.main()
