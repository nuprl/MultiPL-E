import ast
import unittest

import humaneval_to_hs as hs
import humaneval_to_ml as ml


class OptionalLiteralTests(unittest.TestCase):
    def test_ocaml_absent_and_present_values(self):
        annotation = ast.parse("Optional[str]", mode="eval").body
        translator = ml.Translator()
        self.assertEqual(ml.coerce(translator.gen_literal(None), annotation), "None")
        self.assertEqual(ml.coerce(translator.gen_literal("None"), annotation), 'Some("None")')

    def test_haskell_absent_and_present_values(self):
        annotation = ast.parse("Optional[str]", mode="eval").body
        translator = hs.Translator()
        self.assertEqual(hs.coerce(translator.gen_literal(None), annotation), "Nothing")
        self.assertEqual(hs.coerce(translator.gen_literal("Nothing"), annotation), 'Just ("Nothing")')

    def test_ocaml_optional_tuple(self):
        annotation = ast.parse("Optional[Tuple[str, int, int]]", mode="eval").body
        self.assertEqual(ml.translate_type(annotation), "(string * int * int) option")


if __name__ == "__main__":
    unittest.main()
