# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Verify an IRQ-backed DPU timeout keeps the nominal third poll deadline."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


SOURCE = r"""
#include "Tb321fuLatch27.h"
#include <cassert>
#include <cstdint>
#include <initializer_list>

int main() {
    constexpr uint64_t p=8333333, q=150000, a=2*p;
    uint64_t count=0;
    for (uint64_t offset=0;offset<=q+1;offset+=73) {
        for (uint64_t age=0;age<p;age+=7919) {
            const uint64_t irq=a-offset;
            const uint64_t now=a+age;
            uint64_t deadline=a+p-2*q,old=deadline;
            bool ok=tb_latch27::combine(deadline,2*q,q,p,a,now,irq);
            bool expected=offset<=q && age+offset<p && now<old;
            assert(ok==expected);
            if(ok){assert(deadline==a+p && deadline==old+2*q);++count;}
            else assert(deadline==old);
        }
    }
    assert(count>1000000);
    uint64_t d=a+p-2*q;
    for (uint64_t irq : {uint64_t{0},a+1,a-q-1,a-p}) {
        assert(!tb_latch27::combine(d,2*q,q,p,a,a+1,irq));
    }
    assert(!tb_latch27::combine(d,2*q,q,p,a,a-1,a));
    assert(!tb_latch27::combine(d,2*q,q,p-1,a,a+1,a));
    assert(!tb_latch27::combine(d,2*q,0,p,a,a+1,a));
    assert(!tb_latch27::combine(d,2*q,UINT64_MAX/2+1,p,a,a+1,a));
    assert(!tb_latch27::combine(d,2*q-1,q,p,a,a+1,a));
    assert(!tb_latch27::combine(d,2*q,q,p,a,d,a));
    assert(!tb_latch27::combine(d,2*q,q,p,a,a+p,a));
    assert(d==a+p-2*q);
    d=UINT64_MAX-2*q+1;
    const uint64_t last=UINT64_MAX-p+1;
    assert(!tb_latch27::combine(d,2*q,q,p,last,last+1,last));
    assert(d==UINT64_MAX-2*q+1);
}
"""


class TestLatchDeadline(unittest.TestCase):
    def test_coalesced_deadline(self):
        root = Path(__file__).resolve().parents[1]
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "latch"
            subprocess.run(["clang++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-Ipackage", "-x", "c++", "-", "-o", exe], cwd=root, env=env,
                           check=True, input=SOURCE.encode())
            subprocess.run([exe], env=env, check=True, timeout=10)
