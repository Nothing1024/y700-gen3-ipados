# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the iPadOS initial backlight write, including inherited levels above target."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
BUS=runpy.run_path(str(ROOT/'tests/test_ipados27_backlight.py'))['RUNTIME_BUS_SOURCE']
HOST=r"""
#include <cstdio>
#include <initializer_list>
constexpr unsigned kDefaultInitLevel=1380;
unsigned requested;
bool PE_parse_boot_argn(const char *name,unsigned *v,size_t size) {
    assert(!strcmp(name,"bl-init-lvl") && size==sizeof(unsigned));
    *v=requested;
    return true;
}
int main() {
    for(unsigned inherited:{64u,1380u,2047u}) for(unsigned goal:{0u,64u,915u,1380u,1795u,2047u})
    for(unsigned errors:{0u,1u,2u}) {
        // PREPARE
        f.failNextWrite=errors;
        requested=goal;
        struct {unsigned level;} stats{lvl};
        struct {unsigned applied,shown;} ui{};
        struct {TbBlBus &bus;} engine{bus};
        unsigned tb321fu_bl_writes_live=0,tb321fu_bl_shown_live=0;
        // INIT
        const unsigned actual=(f.ktz[TB_BL_HI]<<3)|(f.ktz[TB_BL_LO]&7u);
        assert(actual==(!goal || errors==2?inherited:goal));
        if(shown!=actual || ui.shown!=actual || tb321fu_bl_shown_live!=actual ||
           tb321fu_bl_writes_live!=unsigned(inherited!=actual) || ui.applied!=tb321fu_bl_writes_live) {
            std::fprintf(stderr,"inherited=%u goal=%u actual=%u shown=%u writes=%u\n",
                         inherited,goal,actual,shown,tb321fu_bl_writes_live);
            return 81;
        }
    }
}
"""


def unit(root=ROOT):
    bl=(root/'package/Tb321fuBacklight.cpp').read_text()
    start=bl.index('    unsigned shown = stats.level;')
    code=bl[start:bl.index('    if (!display->activate(provider, shown))',start)]
    pre,body=BUS.split('int main() {',1)
    setup=body.split('    assert(lvl == 1380')[0]
    setup=setup.replace('0x38 | 4','0x38 | (inherited & 7u)').replace('1380 >> 3','inherited >> 3')
    return pre+HOST.replace('// PREPARE',setup).replace('// INIT',code)


class InitialLevel(unittest.TestCase):
    def test_level_after_boot_write(self):
        env={k:v for k,v in os.environ.items() if k!='SDKROOT'}
        flags=['-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all']
        geni=ROOT.parent/'refs/UniXNU-sheng/package'
        with tempfile.TemporaryDirectory() as t:
            subprocess.run([env.get('CC','clang'),'-std=c11',*flags,'-c',geni/'GeniI2c.c','-o','bus.o'],
                           cwd=t,env=env,check=True,timeout=30)
            subprocess.run([env.get('CXX','clang++'),'-std=c++17',*flags,'-DTB321FU_IPADOS27=1',
                            '-I',geni,'-I',ROOT/'package','bus.o','-x','c++','-','-o','initial'],
                           input=unit(),cwd=t,text=True,env=env,check=True,timeout=30)
            subprocess.run(['./initial'],cwd=t,env=env,check=True,timeout=15)


if __name__=='__main__':
    unittest.main()
