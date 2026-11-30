import time

import pytest

from embody.script import Script, ScriptError, ScriptObject


def run(src, fn="main", *args, env=None, fuel=20_000):
    return Script(src).call(fn, list(args), env=env, fuel=fuel)


def test_arithmetic_and_control_flow():
    src = """
LIMIT = 3
def main(n):
    total = 0
    for i in range(n):
        if i % 2 == 0:
            total += i
        else:
            total -= 1
    while total < LIMIT:
        total += 1
    return total
"""
    assert run(src, "main", 6) == max(0 + 2 + 4 - 3, 3)


def test_helpers_strings_and_collections():
    src = """
def dmg(base, armor):
    return max(0, base - armor)

def main():
    hits = [dmg(5, 2), dmg(1, 4)]
    names = {"a": "Brann", "b": "Ysolde"}
    out = [n.lower() for n in names.values() if n.startswith("B")]
    return f"{sum(hits)}:{','.join(out)}:{names.get('z', 'none')}"
"""
    assert run(src) == "3:brann:none"


def test_the_trimming_and_splitting_methods_an_author_reaches_for():
    src = """
def main(text):
    head, _, tail = text.partition(":")
    return [text.rstrip("."), text.lstrip("M"), head, tail.removesuffix("..").rsplit(" ", 1)[0], "a\\nb".splitlines()]
"""
    assert run(src, "main", "Marr: the gate is open..") == [
        "Marr: the gate is open", "arr: the gate is open..", "Marr", " the gate is", ["a", "b"]]
    with pytest.raises(ScriptError, match="not allowed"):
        run('def main():\n    return "x".ljust(10)\n')  # padding grows a string past its input: still out


def test_fuel_limit():
    src = """
def main():
    x = 0
    while True:
        x += 1
"""
    with pytest.raises(ScriptError) as e:
        run(src, fuel=500)
    assert "fuel" in e.value.reason


@pytest.mark.parametrize(
    "src",
    [
        "import os",
        "def main():\n    return open('x')",
        "def main():\n    return ().__class__",
        "class A: pass",
        "def main():\n    try:\n        pass\n    except Exception:\n        pass",
        "def main():\n    f = lambda: 1",
        "def main():\n    return [].__len__()",
        "x = len('a')",
    ],
)
def test_forbidden_constructs(src):
    with pytest.raises(ScriptError):
        Script(src).call("main") if "def main" in src else Script(src)


def test_script_objects_and_attribute_rules():
    class Door(ScriptObject):
        _script_attrs = ("open", "toggle")

        def __init__(self):
            self.open = False
            self.secret = 1

        def toggle(self):
            self.open = not self.open
            return self.open

        def _script_set(self, name, value):
            if name == "open":
                self.open = bool(value)
            else:
                super()._script_set(name, value)

    d = Door()
    src = """
def main(door):
    door.toggle()
    door.open = door.open and True
    return door.open
"""
    assert run(src, "main", d) is True
    with pytest.raises(ScriptError):
        run("def main(d):\n    return d.secret", "main", d)
    with pytest.raises(ScriptError):
        run("def main(d):\n    return d.toggle.__name__", "main", d)


def test_missing_name_error_points_forward():
    with pytest.raises(ScriptError) as e:
        run("def main():\n    return ctx")
    assert "not defined" in e.value.reason
    assert e.value.hint


def test_a_call_on_a_dicts_method_name_is_the_method_even_with_a_key_of_that_name():
    # a phrase table whose keys came from players held the key "get", and table.get(k) called the entry
    src = """
def main(t):
    return [t.get('hello', 'none'), t.get('nope', 'none'), t.get, len(t.keys()), t.height]
"""
    assert run(src, "main", {"get": "a word", "hello": "hi", "height": 3}) == ["hi", "none", "a word", 3, 3]


def test_a_source_is_checked_once_and_each_script_keeps_its_own_constants(monkeypatch):
    import embody.script as S
    checks = []
    real = S.Script._validate
    monkeypatch.setattr(S.Script, "_validate", lambda self: (checks.append(self.name), real(self))[1])
    src = "ITEMS = [1]\ndef main():\n    ITEMS.append(2)\n    return len(ITEMS)\n"
    a, b = Script(src, name="a"), Script(src, name="b")
    assert checks == ["a"] and (a.name, b.name) == ("a", "b")
    assert a.call("main") == 2 and b.call("main") == 2  # a list one script changes is never another's
    assert Script(src).call("main") == 2
    b.limits = {"under": "x"}
    assert a.limits is None


def test_a_source_that_fails_the_check_is_refused_every_time():
    for _ in range(2):
        with pytest.raises(ScriptError) as e:
            Script("import os\n")
        assert "not allowed" in e.value.reason


def test_a_puzzle_can_be_real_cryptography_with_ord_chr_bits_and_sha256():
    import hashlib

    src = """
def vigenere(text, key):
    out = []
    for i, c in enumerate(text):
        out.append(chr((ord(c) - 97 + ord(key[i % len(key)]) - 97) % 26 + 97))
    return "".join(out)

def rotl32(x, n):
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF

def main():
    return [vigenere("attack", "lemon"), rotl32(0x80000001, 1), 0b1100 ^ 0b1010, ~5, {1, 2} | {3},
            sha256("cord"), int(sha256("cord")[:8], 16) & 255, f"{255:08x}"]
"""
    out = run(src)
    assert out[:5] == ["lxfopv", 3, 6, -6, {1, 2, 3}]
    assert out[5] == hashlib.sha256(b"cord").hexdigest()
    assert out[6] == int(out[5][:8], 16) & 255
    assert out[7] == "000000ff"


def test_the_new_builtins_refuse_what_would_hurt_and_say_why():
    for body, said in [("return 1 << 5000", "4096 bits"), ("return ord('ab')", "one character"),
                       ("return chr(-1)", "0 to 1114111"), ("return sha256(5)", "takes a string"),
                       ("return 'a' ^ 'b'", "two whole numbers or two sets"), ("return ~'a'", "whole number"),
                       ("return 1.5 << 2", "two whole numbers")]:
        with pytest.raises(ScriptError) as e:
            run(f"def main():\n    {body}\n")
        assert said in str(e.value), body
    x = run("def main():\n    x = 1\n    for i in range(400):\n        x = (x << 31) & 0xFFFFFFFF | 1\n    return x\n")
    assert x < 2 ** 32


@pytest.mark.parametrize("body", [
    "return sum(range(10 ** 9))",  # a builtin that eats a whole range (the Annealed's find)
    "return len(sorted(range(10 ** 7)))",
    "return max(range(10 ** 9))",
    "return len(list(enumerate(range(10 ** 9))))",
    "a = [0] * 10000\n    return len(str([a] * 10000))",  # one list held ten thousand times, printed whole
    "a = [0] * 10000\n    return [a] * 10000 == [list(a)] * 10000",
    "a = [0] * 10000\n    return [a] * 10000",  # what it hands back is read whole too
    "t = (0,) * 10000\n    return {(t,) * 10000: 1}",  # a key is hashed whole
    "s = 'x'\n    for i in range(40):\n        s = s + s\n    return len(s)",
    "s = 'x' * 10000\n    return len(s.replace('x', s))",
    "s = 'x' * 10000\n    return len(''.join([s] * 10000))",
    "return len(f'{1:>999999999}')",
    "return len('{:>999999999}'.format(1))",
    "return len('%999999999d' % 1)",
])
def test_fuel_pays_for_the_work_an_op_does_so_a_budget_bounds_time_and_memory(body):
    t = time.monotonic()
    with pytest.raises(ScriptError) as e:
        run(f"def main():\n    {body}\n", fuel=200_000)
    assert e.value.code == "out_of_fuel" and time.monotonic() - t < 2


def test_what_cannot_be_paid_for_up_front_is_refused_and_says_why():
    for body, said in [("x = 3\n    for i in range(40):\n        x = x * x\n    return 1", "16384 bits"),
                       ("return '{:{}}'.format(1, 999999999)", "written in the template"),
                       ("return '%*d' % (999999999, 1)", "written in the template"),
                       ("return sum([[1]] * 10, [])", "adds numbers"),
                       ("a, b = range(10 ** 12)\n    return a", "expected 2 values")]:
        with pytest.raises(ScriptError) as e:
            run(f"def main():\n    {body}\n", fuel=200_000)
        assert said in str(e.value), body


def test_a_loop_over_a_huge_range_is_walked_as_it_goes_and_small_work_costs_what_it_did():
    assert run("def main():\n    for i in range(10 ** 12):\n        if i == 3:\n            return i\n") == 3
    assert run("def main():\n    return 10 ** 12 - 1 in range(10 ** 12)\n") is True
    s = Script("def main():\n    xs = sorted([3, 1, 2])\n    return [xs, '%3d' % 7, f'{3.14159:.2f}', "
               "list(enumerate('ab')), 2 ** 64 % 7, 'abc'.replace('b', 'xx'), {(1, 2): 'a'}[(1, 2)]]\n")
    assert s.call("main") == [[1, 2, 3], "  7", "3.14", [(0, "a"), (1, "b")], 2, "axxc", "a"]
    assert s.used < 60  # nothing here walks 32 elements: fuel is one a step, as before
