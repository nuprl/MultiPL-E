import ast
import importlib
import unittest

from base_language_translator import quote_string


class StringLiteralTests(unittest.TestCase):
    def test_common_escapes(self):
        self.assertEqual(quote_string('a"b\\c\n\r\t'), r'"a\"b\\c\n\r\t"')
        self.assertEqual(quote_string("hello@people $price"), '"hello@people $price"')

    def test_quotes_in_translated_literals(self):
        value = '"Python", "PHP", "Java"'
        expected = r'"\"Python\", \"PHP\", \"Java\""'
        languages = (
            "clj", "cpp", "cs", "d", "dafny", "dart", "elixir", "fs",
            "fs_untyped", "go", "hs", "java", "jl", "js", "ml", "php",
            "pl", "rb", "rkt", "scala", "ts",
        )
        for lang in languages:
            with self.subTest(lang=lang):
                translator = importlib.import_module(f"humaneval_to_{lang}").Translator()
                literal = translator.gen_literal(value)
                if isinstance(literal, tuple):
                    literal = literal[0]
                self.assertEqual(literal, expected)
        rust = importlib.import_module("humaneval_to_rs").Translator()
        self.assertEqual(rust.gen_literal(value), f"String::from({expected})")

    def test_interpolation(self):
        for lang, value, expected in (
            ("pl", "hello@people", r'"hello\@people"'),
            ("pl", "$", r'"\$"'),
            ("pl", "python$program$language", r'"python\$program\$language"'),
            ("php", "python$program$language", r'"python\$program\$language"'),
            ("jl", "$price", r'"\$price"'),
            ("dart", "$price", r'"\$price"'),
            ("rb", "#{value} #@name #$name", r'"\#{value} \#@name \#$name"'),
            ("elixir", "#{value}", r'"\#{value}"'),
        ):
            with self.subTest(lang=lang, value=value):
                translator = importlib.import_module(f"humaneval_to_{lang}").Translator()
                self.assertEqual(translator.gen_literal(value), expected)

    def test_clojure_docstring(self):
        translator = importlib.import_module("humaneval_to_clj").Translator()
        prompt = translator.translate_prompt(
            "extract", [ast.arg(arg="text")], None,
            'Extract strings between quotation marks " ".',
        )
        self.assertIn(r'quotation marks \" \"."', prompt)


if __name__ == "__main__":
    unittest.main()
