"""EIP-160 EXP gas-cost simulator in pure Python.

EIP-160 (Spurious Dragon) raised the price of the EVM ``EXP`` opcode
(0x0a) because its old price badly undercharged large exponents:

    pre-EIP-160:  gas = 10 + 10 * byte_length(exponent)
    EIP-160:      gas = 50 + 50 * byte_length(exponent)

The cost depends only on how many bytes the *exponent* needs, never on
the base.  An exponent of 0 needs no bytes, so it pays only the base
cost; the largest 256-bit exponent needs 32 bytes.

This module prices EXP under both schedules, inverts the formula
(how large an exponent fits in a gas budget?), compares workloads, and
runs a tiny fork-aware stack machine whose EXP follows real EVM
semantics: arithmetic wraps modulo 2**256 and 0**0 is 1.

Run the doctests with::

    python3 -m doctest eip160.py -v

or run the demo::

    python3 eip160.py
"""

from fractions import Fraction

__all__ = [
    "EXP_OPCODE",
    "WORD_BITS",
    "byte_length",
    "exp_gas",
    "exp_gas_for_bytes",
    "gas_increase",
    "gas_ratio",
    "max_exponent_bytes_for_gas",
    "max_exponent_for_gas",
    "workload_gas",
    "pow256",
    "StackMachine",
]

EXP_OPCODE = 0x0A
WORD_BITS = 256
WORD_MODULUS = 1 << WORD_BITS

# fork name -> (G_exp, G_expbyte)
_SCHEDULES = {
    "pre_spurious_dragon": (10, 10),
    "legacy": (10, 10),
    "spurious_dragon": (50, 50),
    "eip160": (50, 50),
}


def _schedule(fork):
    try:
        return _SCHEDULES[fork]
    except KeyError:
        raise ValueError(f"unknown fork: {fork!r}") from None


def byte_length(value):
    """Bytes needed to represent ``value``; 0 needs none.

    >>> byte_length(0)
    0
    >>> byte_length(1), byte_length(255)
    (1, 1)
    >>> byte_length(256), byte_length(65_535), byte_length(65_536)
    (2, 2, 3)
    >>> byte_length(2**256 - 1)
    32
    >>> byte_length(-1)
    Traceback (most recent call last):
    ...
    ValueError: value must be non-negative
    """
    if value < 0:
        raise ValueError("value must be non-negative")
    return (value.bit_length() + 7) // 8


def exp_gas_for_bytes(exponent_bytes, fork="spurious_dragon"):
    """EXP gas when the exponent occupies ``exponent_bytes`` bytes.

    >>> exp_gas_for_bytes(0), exp_gas_for_bytes(0, "legacy")
    (50, 10)
    >>> exp_gas_for_bytes(1), exp_gas_for_bytes(1, "legacy")
    (100, 20)
    >>> exp_gas_for_bytes(32), exp_gas_for_bytes(32, "legacy")
    (1650, 330)
    >>> exp_gas_for_bytes(33)
    Traceback (most recent call last):
    ...
    ValueError: exponent_bytes must be between 0 and 32
    """
    if not 0 <= exponent_bytes <= 32:
        raise ValueError("exponent_bytes must be between 0 and 32")
    base, per_byte = _schedule(fork)
    return base + per_byte * exponent_bytes


def exp_gas(exponent, fork="spurious_dragon"):
    """Gas charged for EXP with the given exponent value.

    Only the exponent's byte length matters, so every exponent in
    [256, 65535] costs the same:

    >>> exp_gas(0), exp_gas(0, "legacy")
    (50, 10)
    >>> exp_gas(1), exp_gas(255)
    (100, 100)
    >>> exp_gas(256), exp_gas(65_535), exp_gas(65_536)
    (150, 150, 200)
    >>> exp_gas(2**64)  # 9 exponent bytes
    500
    >>> exp_gas(2**256 - 1), exp_gas(2**256 - 1, "legacy")
    (1650, 330)
    >>> exp_gas(2**256)
    Traceback (most recent call last):
    ...
    ValueError: exponent must fit in 256 bits
    """
    if not 0 <= exponent < WORD_MODULUS:
        raise ValueError("exponent must fit in 256 bits")
    return exp_gas_for_bytes(byte_length(exponent), fork)


def gas_increase(exponent):
    """Extra gas EIP-160 charges for this exponent vs the old schedule.

    >>> gas_increase(0), gas_increase(1), gas_increase(256)
    (40, 80, 120)
    >>> gas_increase(2**256 - 1)
    1320
    """
    return exp_gas(exponent) - exp_gas(exponent, "legacy")


def gas_ratio(exponent):
    """EIP-160 gas as an exact multiple of the legacy gas.

    Both constants grew 5x, so the ratio is 5 at every size:

    >>> gas_ratio(0), gas_ratio(1), gas_ratio(2**256 - 1)
    (Fraction(5, 1), Fraction(5, 1), Fraction(5, 1))
    """
    return Fraction(exp_gas(exponent), exp_gas(exponent, "legacy"))


def max_exponent_bytes_for_gas(budget, fork="spurious_dragon"):
    """Largest exponent byte length whose EXP fits in ``budget`` gas.

    Returns ``None`` when even a zero exponent (base cost only) does
    not fit, and caps at 32 bytes for generous budgets.

    >>> max_exponent_bytes_for_gas(49) is None
    True
    >>> max_exponent_bytes_for_gas(50), max_exponent_bytes_for_gas(99)
    (0, 0)
    >>> max_exponent_bytes_for_gas(100), max_exponent_bytes_for_gas(149)
    (1, 1)
    >>> max_exponent_bytes_for_gas(1650), max_exponent_bytes_for_gas(10**9)
    (32, 32)
    >>> max_exponent_bytes_for_gas(330, "legacy")
    32
    """
    base, per_byte = _schedule(fork)
    if budget < base:
        return None
    return min(32, (budget - base) // per_byte)


def max_exponent_for_gas(budget, fork="spurious_dragon"):
    """Largest exponent value whose EXP fits in ``budget`` gas.

    >>> max_exponent_for_gas(49) is None
    True
    >>> max_exponent_for_gas(50)
    0
    >>> max_exponent_for_gas(100), max_exponent_for_gas(150)
    (255, 65535)
    >>> max_exponent_for_gas(1650) == 2**256 - 1
    True
    """
    nbytes = max_exponent_bytes_for_gas(budget, fork)
    if nbytes is None:
        return None
    return (1 << (8 * nbytes)) - 1


def workload_gas(exponents, fork="spurious_dragon"):
    """Total EXP gas for a sequence of exponent values.

    >>> workload_gas([])
    0
    >>> workload_gas([0, 1, 256])
    300
    >>> workload_gas([0, 1, 256], "legacy")
    60
    >>> workload_gas([2**256 - 1] * 10)
    16500
    """
    return sum(exp_gas(e, fork) for e in exponents)


def pow256(base, exponent):
    """EVM EXP result: ``base ** exponent`` modulo 2**256.

    >>> pow256(2, 10), pow256(3, 0), pow256(0, 0), pow256(0, 5)
    (1024, 1, 1, 0)
    >>> pow256(2, 256)
    0
    >>> pow256(2**255, 2)
    0
    >>> pow256(-1, 3)
    Traceback (most recent call last):
    ...
    ValueError: base and exponent must fit in 256 bits
    """
    if not (0 <= base < WORD_MODULUS and 0 <= exponent < WORD_MODULUS):
        raise ValueError("base and exponent must fit in 256 bits")
    return pow(base, exponent, WORD_MODULUS)


class StackMachine:
    """Tiny stack machine with EXP priced by the chosen fork.

    EXP pops the base from the top of the stack and the exponent
    below it, exactly like the EVM: push the exponent first, then
    the base.

    >>> vm = StackMachine(gas=1000)
    >>> vm.push(10); vm.push(2); vm.exp()  # 2 ** 10
    1024
    >>> vm.gas_used, vm.gas_remaining
    (100, 900)

    The same exponent cost 5x less before Spurious Dragon:

    >>> old = StackMachine(gas=1000, fork="legacy")
    >>> old.push(10); old.push(2); old.exp()
    1024
    >>> old.gas_used
    20

    Running out of gas halts without touching the stack:

    >>> poor = StackMachine(gas=99)
    >>> poor.push(10); poor.push(2)
    >>> poor.exp()
    Traceback (most recent call last):
    ...
    RuntimeError: out of gas: EXP needs 100, only 99 left
    >>> poor.stack
    [10, 2]
    """

    def __init__(self, gas, fork="spurious_dragon"):
        _schedule(fork)  # validate early
        if gas < 0:
            raise ValueError("gas must be non-negative")
        self.gas_remaining = gas
        self.gas_used = 0
        self.fork = fork
        self.stack = []

    def push(self, value):
        """Push a 256-bit word (PUSH itself is not metered here)."""
        if not 0 <= value < WORD_MODULUS:
            raise ValueError("value must fit in 256 bits")
        if len(self.stack) >= 1024:
            raise RuntimeError("stack overflow")
        self.stack.append(value)

    def exp(self):
        """Execute EXP (0x0a): pop base (top), pop exponent, push result."""
        if len(self.stack) < 2:
            raise RuntimeError("stack underflow")
        base, exponent = self.stack[-1], self.stack[-2]
        cost = exp_gas(exponent, self.fork)
        if cost > self.gas_remaining:
            raise RuntimeError(
                f"out of gas: EXP needs {cost}, only {self.gas_remaining} left"
            )
        del self.stack[-2:]
        self.gas_remaining -= cost
        self.gas_used += cost
        result = pow256(base, exponent)
        self.stack.append(result)
        return result


def _demo():
    print("EIP-160 EXP repricing (opcode 0x0a)")
    print(f"{'exponent':>22} {'bytes':>5} {'legacy':>7} {'eip160':>7}")
    for exponent in (0, 1, 255, 256, 65_536, 2**64, 2**256 - 1):
        label = str(exponent) if exponent < 10**12 else f"2^{exponent.bit_length() - 1}.."
        print(
            f"{label:>22} {byte_length(exponent):>5} "
            f"{exp_gas(exponent, 'legacy'):>7} {exp_gas(exponent):>7}"
        )
    vm = StackMachine(gas=1000)
    vm.push(10)
    vm.push(2)
    print(f"\n2 ** 10 = {vm.exp()}  (gas used: {vm.gas_used})")


if __name__ == "__main__":
    _demo()
