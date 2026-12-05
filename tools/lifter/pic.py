"""RECOMP_PIC=1 (iOS): the lifted C names every guest address as GUEST_BASE + offset instead of a constant, so the game
runs wherever the app finds room at start-up (runtime.h GUEST_PIC; iOS moves its free address space on every launch).

The lifters write their C as before, for the lift's base (recomp.py BASE, 0x7100000000); apply() rewrites it:
  - a 0x...ULL literal inside the guest areas [BASE, BASE + 5 * stride) -> (GUEST_BASE + 0x<offset>ULL)
  - the address switches (switch (jt) / (rp) / (a), the in-function dispatch, the resume entries, call_indirect) switch on
    the offset, and their case labels are offsets: case labels must stay constants
The address tables (table.c, sdklift_gen.c's sdk_fns) keep the lift's addresses; game_rebase() (game_shim.c) moves them
once the base is known, so they are written without const (TABLE_CONST)."""
import os
import re

ON = os.environ.get('RECOMP_PIC', '') not in ('', '0')
LIFT_BASE = int(os.environ.get('RECOMP_GUEST_BASE') or '0x7100000000', 0)
STRIDE = int(os.environ.get('RECOMP_GUEST_STRIDE') or '0x100000000', 0)
HI = LIFT_BASE + 5 * STRIDE
TABLE_CONST = 'GUEST_TABLE_CONST ' if ON else 'const '   # runtime.h: not const in a GUEST_PIC build

_case = re.compile(r'\bcase 0x([0-9a-fA-F]+)ULL:')
_switch = re.compile(r'\bswitch \((jt|rp|a)\) \{')
_lit = re.compile(r'(?<![\w.])0x([0-9a-fA-F]+)ULL\b')


def _in(v):
    return LIFT_BASE <= v < HI


def apply(text):
    if not ON:
        return text
    text = _case.sub(lambda m: 'case 0x%xULL:' % (int(m.group(1), 16) - LIFT_BASE) if _in(int(m.group(1), 16)) else m.group(0), text)
    text = _switch.sub(lambda m: 'switch (%s - GUEST_BASE) {' % m.group(1), text)
    return _lit.sub(lambda m: '(GUEST_BASE + 0x%xULL)' % (int(m.group(1), 16) - LIFT_BASE) if _in(int(m.group(1), 16)) else m.group(0), text)
