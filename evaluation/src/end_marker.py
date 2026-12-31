"""
The evaluators count a program as passing when it exits with code 0. A
completion can get there without running the tests: it can exit early (exit(0)
in an error branch, die, os._exit, a Go TestMain that never calls m.Run), or
stop the program before the tests are read at all (__END__ in Perl).

To rule this out, add_end_marker adds a line to the tests that prints a random
marker after the last assertion, and eval_string_script only reports "OK" if
the marker is a line of the output. The marker is new for every run, so a
completion cannot print it without running the tests to the end. The program
text holds the marker in two parts, so printing the program, or searching it
for the marker, does not produce it either. A program that decodes its own
text on purpose can still find it; ruling that out needs a signal outside the
program text.

Languages and test suites not listed here are evaluated as before.
"""
import re
import secrets
from typing import Callable, Optional, Tuple

ALIASES = {
    "python": "py",
    "notypes.py": "py",
    "javascript": "js",
    "ruby": "rb",
    "rust": "rs",
    "racket": "rkt",
    "julia": "jl",
    "go_test.go": "go",
    "humaneval_to_r.py": "r",
    "humaneval_to_dlang.py": "d",
}

# The lines below print a newline and then the marker, put together from its
# two parts {a} and {b} at run time.

# Test suites that end with top-level statements: print the marker after them.
APPEND = {
    "py": 'print("\\n" + "{a}" + "{b}")',
    "js": 'console.log("\\n" + "{a}" + "{b}");',
    "ts": 'console.log("\\n" + "{a}" + "{b}");',
    "php": 'echo "\\n" . "{a}" . "{b}" . "\\n";',
    "pl": 'print "\\n" . "{a}" . "{b}" . "\\n";',
    "r": 'cat("\\n", "{a}", "{b}", "\\n", sep = "")',
    "sh": 'echo; echo "{a}""{b}"',
    "jl": 'println("\\n", "{a}", "{b}")',
    "swift": 'print("\\n" + "{a}" + "{b}")',
    "rkt": '(displayln (string-append "\\n" "{a}" "{b}"))',
}

# Test suites that end in main (or a test function): print the marker before
# the k-th closing brace from the end.
BEFORE_BRACE = {
    "cpp": ('    puts("\\n" "{a}" "{b}");', 1),
    "rs": ('    println!("\\n{}{}", "{a}", "{b}");', 1),
    "go": ('\tprintln("\\n" + "{a}" + "{b}")', 1),  # go test needs -v to show it (eval_go.py)
    "java": ('    System.out.println("\\n" + "{a}" + "{b}");', 2),
    "cs": ('    System.Console.WriteLine("\\n" + "{a}" + "{b}");', 2),
    "scala": ('    println("\\n" + "{a}" + "{b}");', 2),
}

LUA = 'local result = lu.LuaUnit.run()\nprint("\\n" .. "{a}" .. "{b}")\nos.exit(result)'
RUBY = '\n    puts "\\n" + "{a}" + "{b}"'
DLANG = '    { import std.stdio : writeln; writeln("\\n", "{a}", "{b}"); }'


def _before_brace(tests: str, line: str, k: int) -> Optional[str]:
    i = len(tests)
    for _ in range(k):
        i = tests.rfind("}", 0, i)
        if i < 0:
            return None
    return tests[:i] + line + "\n" + tests[i:]


def _with_marker(language: str, tests: str, line: Callable[[str], str]) -> Optional[str]:
    if language in APPEND:
        return tests + "\n" + line(APPEND[language]) + "\n"
    if language in BEFORE_BRACE:
        template, k = BEFORE_BRACE[language]
        return _before_brace(tests, line(template), k)
    if language == "lua":
        run = "os.exit(lu.LuaUnit.run())"
        if run not in tests:
            return None
        return tests.replace(run, line(LUA))
    if language == "rb":
        # Inside the test method, after its last assertion.
        end = re.search(r"\n\s*end\s*\nend\s*$", tests)
        if end is None:
            return None
        return tests[:end.start()] + line(RUBY) + tests[end.start():]
    if language == "d":
        # With -unittest, main does not run: print at the end of the last unittest block.
        main = tests.rfind("void main(){}")
        if main < 0:
            return None
        head = _before_brace(tests[:main], line(DLANG), 1)
        return None if head is None else head + tests[main:]
    return None


def add_end_marker(language: str, tests: str) -> Tuple[Optional[str], str]:
    """
    Returns (marker, tests that print the marker after the last assertion), or
    (None, tests) if we do not know where the tests of this language end.
    """
    a, b = "MULTIPL_E_END_" + secrets.token_hex(8), secrets.token_hex(8)
    line = lambda template: template.replace("{a}", a).replace("{b}", b)
    marked = _with_marker(ALIASES.get(language, language), tests, line)
    if marked is None:
        return None, tests
    return a + b, marked


def has_end_marker(output: str, marker: str) -> bool:
    """The marker must be a line of its own, not just part of the output."""
    return marker in output.splitlines()
