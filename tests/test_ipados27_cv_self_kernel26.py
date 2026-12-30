# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile the added counters against synthetic C++ objects, without XNU or USB."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PATCH = (Path(__file__).resolve().parents[1] / 'patches/xnu-12377/ipados/'
         'tb321fu-ipados27-cv-self-observe.patch')

PREAMBLE = r'''
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <map>
#include <string>
#ifndef __unused
#define __unused __attribute__((unused))
#endif
using IOReturn = int;
const IOReturn kIOReturnSuccess = 0;
struct OSObject {
    const char *name;
    OSObject *getMetaClass() {return this;}
    const char *getClassName() {return name;}
};
using IOUserClient = OSObject;
struct sysctl_req {void *newptr; uint32_t data[13];};
struct sysctl_oid {};
#define SYSCTL_PROC(...)
#define SYSCTL_OUT(r,c,s) (memcpy((r)->data, c, s), 0)
static int pid = 51;
static const char *name = "tb321fu-cv27";
static void proc_selfname(char *s, int n) {assert((int)strlen(name)<n);strcpy(s, name);}
static int proc_selfpid() {return pid;}
static std::map<std::string,int> boot = {{"tb-live",1},{"tb-sf",1},{"tb-g2",2},{"tb-fb",3},
                                        {"autoreset",95},{"audio",0},{"adsp",2},{"battery",1}};
static bool PE_parse_boot_argn(const char *s, int *p, size_t n) {
    assert(n==sizeof(*p)); if(!boot.count(s)) return false; *p=boot.at(s); return true;
}
'''
MAIN = r'''
int main() {
    static_assert(TB26_N==13);
    sysctl_req req = {};
    auto read = [&](){ return tb26_read(nullptr,nullptr,0,&req); };
    IOUserClient surface{"IOSurfaceRootUserClient"}, other{"Other"};
    OSObject root{"IOSurfaceRoot"}, old{"IOCoreSurfaceRoot"};
    assert(tb26_root(&root) && tb26_root(&old) && !tb26_root(&other) && !tb26_root(nullptr));
    tb26_method(&surface, -1);
    assert(!tb26_self());
    for (auto &item:boot) {
        ++item.second;
        assert(read()==EPERM && !tb26_self());
        --item.second;
    }
    req.newptr=&pid;
    assert(read()==EPERM && !tb26_self());
    req.newptr=nullptr;
    name="tb321fu-cv27x";
    assert(read()==EPERM && !tb26_self());
    name="tb321fu-cv27";
    assert(!read() && tb26_self());
    for(auto n:req.data) assert(!n);
    pid++;
    tb26_method(&surface,-2);
    assert(!tb26_self() && read()==EPERM);
    pid--;
    name="other";
    tb26_method(&surface,-3);
    assert(!tb26_self() && read()==EPERM);
    name="tb321fu-cv27";
    tb26_method(&other,-4);
    tb26_method(&surface,-5);
    tb26_method(&surface,0);
    assert(!read());
    assert(req.data[9]==3 && req.data[10]==2 && req.data[11]==1 && req.data[12]==(uint32_t)-5);
}
'''


class SelfCounters(unittest.TestCase):
    def test_only_add_observations(self):
        lines = PATCH.read_text().splitlines()
        self.assertFalse(any(s.startswith('-') and not s.startswith('--- ') for s in lines))
        added = '\n'.join(s[1:] for s in lines if s.startswith('+') and not s.startswith('+++ '))
        self.assertEqual(added.count('tb26_method(client, ret);'), 2)
        self.assertNotIn('selector', added.split('static int tb26_owner;')[1])
        self.assertNotIn('->newUserClient(', added)
        self.assertNotIn('->callExternalMethod(', added)
        self.assertNotIn('*result =', added)

    @unittest.skipUnless(shutil.which('clang++'), 'C++ compiler unavailable')
    def test_scope_and_methods(self):
        lines = PATCH.read_text().splitlines()
        start = lines.index('+static int tb26_owner;')
        end = next(i for i in range(start, len(lines)) if not lines[i].startswith('+'))
        source = '\n'.join(s[1:] for s in lines[start:end])
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'obs'
            subprocess.run(['clang++', '-x', 'c++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-o', exe, '-'],
                           input=PREAMBLE + source + MAIN, text=True, check=True)
            subprocess.run([exe], check=True, timeout=15)
