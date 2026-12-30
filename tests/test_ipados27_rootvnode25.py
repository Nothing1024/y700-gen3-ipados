# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the owner SystemOS mount hunk with the XNU 12377 checkdirs lifecycle."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PATCHES = Path(__file__).resolve().parents[1] / "patches/xnu-12377"
PATCH = "ipados/tb321fu-ipados27-rootvnode-union-refcount.patch"

# The old root starts with the filesystem's own reference and the single
# reference bsd_init.c gives both rootvnode and kernproc's cwd. Mount takes
# another, independent covered-vnode reference before calling checkdirs.
HARNESS = r"""
#include <assert.h>
#include <errno.h>
#include <stddef.h>

enum scenario { OK, GET_ERROR, REF_ERROR, MOUNT_ERROR, LIST_ERROR };
static enum scenario scenario;
static int old_root, *rootvnode;
static int refs, io, calls;
static int native_owner_cache_stage, native_owner_cache_mount_status;

#if XNU_OWNER_UNION_SYSTEMOS
static int new_root;

static int vnode_getwithref(int *vp) {
    assert(vp == &old_root && io == 0);
    if (scenario == GET_ERROR) return ENOENT;
    ++io;
    return 0;
}
static int vnode_ref(int *vp) {
    assert(vp == &old_root && io == 1);
    if (scenario == REF_ERROR) return EIO;
    ++refs;
    return 0;
}
static void vnode_put(int *vp) {
    assert(vp == &old_root && io == 1);
    --io;
}
static void vnode_rele(int *vp) {
    assert(vp == &old_root && refs > 0);
    --refs;
}
#endif

static int mount(int p, int *args, int *result) {
    (void)p; (void)args; (void)result;
    assert(io == 0);
    ++calls;
    if (scenario == MOUNT_ERROR) return EIO;
#if XNU_OWNER_UNION_SYSTEMOS
    ++refs;                     /* mount_common's covered vnode */
    vnode_rele(&old_root);      /* checkdirs_callback: kernproc cwd */
    rootvnode = &new_root;
    vnode_rele(&old_root);      /* checkdirs: old rootvnode */
    if (scenario == LIST_ERROR) {
        vnode_rele(&old_root);  /* mount_list_add failed after checkdirs */
        return EBUSY;
    }
#endif
    return 0;
}

#define copyout(src, dst, len) 0
static int prepare(void) {
    int p = 0, request = 0, result = 0, error;
#if XNU_OWNER_UNION_SYSTEMOS
    int *original_os_root = rootvnode;
#endif
	if ((error = copyout("apfs", request.type, 5)) != 0 ||
	    (error = copyout(mountpoint, request.path, strlen(mountpoint) + 1)) != 0 ||
	    (error = copyout(device_path, spec, strlen(device_path) + 1)) != 0 ||
	    (error = copyout(mount_data, request.data, sizeof(mount_data))) != 0) goto done;
	native_owner_cache_stage = 3;
	error = mount(p, &request, &result);
	native_owner_cache_mount_status = error;
	if (error) goto done;
	native_owner_cache_stage = 4;
done:
    return error;
}

static void check(enum scenario test, int expected) {
    scenario = test;
    refs = 2;
    rootvnode = &old_root;
    io = calls = 0;
    native_owner_cache_mount_status = -1;
    assert(prepare() == expected);
    assert(!io && native_owner_cache_stage == (expected ? 3 : 4));
    int attempted = test != GET_ERROR && test != REF_ERROR;
    assert(calls == attempted);
    assert(native_owner_cache_mount_status == (attempted ? expected : -1));
#if XNU_OWNER_UNION_SYSTEMOS
    if (test == OK || test == LIST_ERROR) {
        assert(rootvnode == &new_root);
        if (test == OK) vnode_rele(&old_root);  /* uncover during unmount */
        assert(refs == 1);
        vnode_rele(&old_root);  /* final filesystem release */
        assert(refs == 0);
        return;
    }
#endif
    assert(rootvnode == &old_root && refs == 2);
}

int main(void) {
    check(OK, 0);
    check(MOUNT_ERROR, EIO);
#if XNU_OWNER_UNION_SYSTEMOS
    check(GET_ERROR, ENOENT);
    check(REF_ERROR, EIO);
    check(LIST_ERROR, EBUSY);
#endif
}
"""


class RootVnodeTest(unittest.TestCase):
    def test_mount_and_unmount_references(self):
        series = (PATCHES / "ipados-series").read_text().splitlines()
        self.assertEqual(series.count(PATCH), 1)
        cc = shutil.which("clang") or "cc"
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / "bsd/kern/kern_exec.c"
            src.parent.mkdir(parents=True)
            src.write_text(HARNESS)
            subprocess.run(["git", "apply", str(PATCHES / PATCH)], cwd=temp, check=True, env=env)
            for union in (0, 1):
                with self.subTest(union=union):
                    subprocess.run([
                        cc, "-std=c11", "-Wall", "-Werror", "-fsanitize=address,undefined",
                        f"-DXNU_OWNER_UNION_SYSTEMOS={union}", str(src), "-o", "mount-test",
                    ], cwd=temp, check=True, env=env)
                    subprocess.run(["./mount-test"], cwd=temp, check=True, env=env)
