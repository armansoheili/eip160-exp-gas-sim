# eip160-exp-gas-sim

EIP-160 EXP gas-cost simulator in pure Python (no dependencies).

EIP-160 (Spurious Dragon) raised the price of the EVM `EXP` opcode
(0x0a), whose old price badly undercharged large exponents:

| schedule        | formula                              |
| --------------- | ------------------------------------ |
| pre-EIP-160     | `10 + 10 * byte_length(exponent)`    |
| EIP-160         | `50 + 50 * byte_length(exponent)`    |

The cost depends only on how many bytes the **exponent** needs, never
on the base: exponent 0 pays just the base cost (50), exponent 255
costs 100, exponent 256 costs 150, and the largest 256-bit exponent
costs 1650 — exactly 5x the legacy price at every size.

## What's inside

- `byte_length(value)` — bytes needed to represent a value (0 → 0).
- `exp_gas(exponent, fork=...)` / `exp_gas_for_bytes(n, fork=...)` —
  EXP pricing under the `legacy` and `spurious_dragon` schedules.
- `gas_increase(exponent)` / `gas_ratio(exponent)` — EIP-160 vs legacy.
- `max_exponent_bytes_for_gas(budget)` / `max_exponent_for_gas(budget)`
  — invert the formula: the largest exponent that fits a gas budget.
- `workload_gas(exponents, fork=...)` — total EXP gas for a workload.
- `pow256(base, exponent)` — EVM EXP semantics (mod 2^256, 0^0 = 1).
- `StackMachine` — a tiny fork-aware stack machine; EXP pops the base
  from the top of the stack and the exponent below it, charges the
  fork's price, and halts out-of-gas without touching the stack.

## Run

```sh
python3 eip160.py                  # demo table
python3 -m doctest eip160.py -v    # doctests
```
