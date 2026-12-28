"""Opt-in native compiler controls, not model benchmark measurements.

SOUC=/verified/distribution/bin/souc SOUNIO_NATIVE_TESTS=1 \
    python3 -B -m unittest discover -s evaluation/tests -v
"""

import ast
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@unittest.skipUnless(
    os.environ.get("SOUNIO_NATIVE_TESTS") == "1" and os.environ.get("SOUC"),
    "set SOUC and SOUNIO_NATIVE_TESTS=1 to execute the pinned compiler",
)
class SounioIntegrationTests(unittest.TestCase):
    def evaluate(self, source, status, code=None):
        from containerized_eval import eval_string_script

        result = eval_string_script("sio", source)
        self.assertEqual(result["status"], status, result)
        if code is not None:
            self.assertEqual(result["exit_code"], code, result)

    def test_valid_program(self):
        self.evaluate("fn main() -> i64 { 0 }", "OK", 0)

    def test_nonzero_return(self):
        self.evaluate("fn main() -> i64 { 7 }", "Exception", 7)

    def test_invalid_source(self):
        self.evaluate("fn main() -> i64 { this is not valid Sounio }", "SyntaxError")

    def test_false_assertion(self):
        self.evaluate(
            "fn main() -> i64 with Panic {\nassert(false)\n0\n}", "Exception", 1
        )

    def test_runtime_timeout(self):
        self.evaluate(
            "fn main() -> i64 with Mut {\nwhile true { }\n0\n}", "Timeout", -1
        )

    def test_translated_string_identity(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dataset_builder"))
        from humaneval_to_sounio import Translator

        translator = Translator()
        string = ast.Name(id="str")
        prompt = translator.translate_prompt(
            "identity", [ast.arg(arg="x", annotation=string)], string, "Return x."
        )
        value = translator.gen_literal("å🚀")
        call = translator.gen_call("candidate", [value])
        assertion = translator.deep_equality(
            translator.finalize(call, "lhs"), translator.finalize(value, "rhs")
        )
        tests = "\n".join([
            *translator.test_suite_prefix_lines("identity"),
            assertion,
            *translator.test_suite_suffix_lines(),
        ])
        self.evaluate(prompt + "    x\n" + tests, "OK", 0)
        self.evaluate(prompt + "    mp_str_new()\n" + tests, "Exception", 1)
