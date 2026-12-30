# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the real HD97VT.m wait/return boundaries. No decoder, media, display or device."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from typing import NamedTuple
import unittest

SURFACE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_av_surface_session185.py")))
PROTOCOL = SURFACE["PROTOCOL"]
PRIVATE = {"clock", "deadline", "cancelled", "thermal", "exception"}


class Case(NamedTuple):
    name: str
    sync: str
    asynchronous: str = ""
    before: int = 1
    during: int = 0
    image: int = 1
    submit: int = 0
    wait: int = 0
    callback: int = 0
    sent: int = 0
    received: int = 0
    trial: str = "Good"


CASES = (
    Case("Inline", "ok"),
    Case("NoSurface", "ok"),
    Case("GateArrival", "late", "ok", before=0, during=1),
    Case("InWait", "late", "ok", before=0, during=1),
    Case("OtherThread", "late", "ok", before=0, during=1, sent=1, received=1),
    Case("Input", "input"),
    Case("Session", "session", trial="SessionFail"),
    Case("CancelEntry", "cancelled", trial="CancelEntry"),
    Case("NoReply", "no_callback", before=0),
    Case("AsyncNoReply", "async", "no_callback", before=0, sent=1),
    Case("NoImage", "no_image", image=0),
    Case("EmptyInWait", "late", "no_image", before=0, during=1, image=0),
    Case("TwiceBefore", "duplicate", before=2),
    Case("TwiceDuring", "late", "duplicate", before=0, during=2),
    Case("Both", "duplicate", during=1),
    Case("OnlySecondImage", "duplicate", during=1),
    Case("FirstError", "callback", during=1, callback=-12911),
    Case("ErrorSecond", "callback", during=1),
    Case("SubmitThrow", "exception"),
    Case("Submission", "submit", submit=-18),
    Case("SubmitError", "submit", submit=-18, callback=-12911, image=0, sent=1),
    Case("SubmitEmpty", "submit", before=0, submit=-18),
    Case("WaitFail", "wait", wait=-47),
    Case("WaitEmpty", "wait", before=0, wait=2147483647),
    Case("WaitFailDuring", "wait", before=0, during=1, wait=-2147483648, sent=1, received=2),
    Case("WaitThrow", "exception", during=1),
    Case("ThrowAfterImage", "exception", before=0, during=1),
    Case("Decoder", "callback", image=0, callback=-12911, trial="SharedYes"),
    Case("DecoderDuring", "callback", before=0, during=1, image=0, callback=-12911, trial="SharedYes"),
    Case("DecoderWaitFail", "callback", wait=-47, image=0, callback=-12911),
    Case("ErrorImage", "callback", wait=-47, callback=-12911),
    Case("FlaggedError", "callback", image=0, callback=-12911, received=1),
    Case("FlaggedSubmit", "callback", image=0, callback=-12911, sent=1),
    Case("DecodeOtherError", "callback", image=0, callback=-12910),
    Case("AsyncSubmit", "async", "ok", sent=1),
    Case("AsyncReply", "async", "ok", received=1),
    Case("Modifiable", "ok", received=4),
    Case("AsyncModifiable", "async", "ok", sent=1, received=4),
    Case("AsyncDropped", "async", "dropped", sent=1, received=2),
    Case("AsyncSkipped", "async", "dropped", sent=8, received=1),
    Case("AsyncInterrupted", "async", "interrupted", sent=1, received=16),
    Case("AsyncUnknown", "async", "flags", sent=32, received=1),
    Case("DeferredDropped", "late", "dropped", before=0, during=1, received=2),
    Case("MixedFlags", "dropped", sent=2, received=16),
    Case("BadTiming", "timing"),
    Case("WrongPixel", "pixels"),
    Case("AfterWait", "late"),
    Case("LateHW", "late", trial="LateHW"),
    Case("LateClose", "late", trial="LateClose"),
    Case("LateShared", "callback", callback=-12911, image=0, trial="LateShared"),
    Case("LateWrap", "late"),
    Case("CancelFailedSubmit", "cancelled", submit=-18, image=0, callback=-12911),
    Case("CancelSubmit", "cancelled"),
    Case("HotSubmit", "thermal", callback=-12911),
    Case("TimeoutSubmit", "deadline"),
    Case("ClockSubmit", "clock"),
    Case("CancelWait", "cancelled", wait=-47),
    Case("HotWait", "thermal", callback=-12911),
    Case("TimeoutWait", "deadline", before=0, during=1),
    Case("ClockWait", "clock"),
)

# The retained/copied objects, attributes, property values, partial session,
# stale callbacks and pixel evidence use the existing surface/pool doubles.
SETUP = r'''
struct Item219 {
    const char *name;
    unsigned before, during, image;
    OSStatus submit, wait, callback;
    VTDecodeInfoFlags sent, received;
    enum Trial variant;
};
static const struct Item219 cases219[] = {
// CASES
};
static const struct Item219 *item;
static unsigned waits, released_output, at_gate;
static BOOL is219(const char *name) { return !strcmp(item->name, name); }
static void reply219(unsigned count, BOOL during) {
    BOOL image=item->image && (during || !is219("OnlySecondImage"));
    BOOL second=during && (is219("ErrorSecond") || is219("FirstError"));
    for (unsigned i=0; i<count; ++i)
        saved(second ? -12910 : item->callback,
              item->received, image ? PICTURE : NULL,
              is219("BadTiming") ? duration : zero, duration);
}
static void *reply_thread219(void *arg) {
    (void)arg;
    @autoreleasepool { reply219(item->during, YES); }
    return NULL;
}
static OSStatus decode(VTDecompressionSessionRef s, CMSampleBufferRef idr, VTDecodeFrameFlags flags,
                       VTDecodeInfoFlags *info, VTDecompressionOutputHandler cb) {
    VERIFY(s==SESSION && idr==INPUT && info && cb && created && !submitted++ && !closed);
    VERIFY(flags==(WANT_ASYNC ? 1u : 0u));
    saved=[cb copy];
    *info=item->sent;
    reply219(item->before, NO);
    if (is219("SubmitThrow"))
        @throw [NSException exceptionWithName:@"submit" reason:nil userInfo:nil];
    if (is219("CancelSubmit") || is219("CancelFailedSubmit")) active=NO;
    if (is219("HotSubmit")) heat=NSProcessInfoThermalStateCritical;
    if (is219("TimeoutSubmit")) now=limit;
    if (is219("ClockSubmit")) --now;
    return item->submit;
}
static OSStatus __attribute__((unused)) wait219(VTDecompressionSessionRef s) {
    VERIFY(s==SESSION && !item->submit && saved && submitted && !closed && !hardware && !waits++);
    VERIFY(active && now==100 && heat==NSProcessInfoThermalStateFair);
    if (is219("GateArrival")) {
        VERIFY(at_gate);
    } else if (is219("OtherThread")) {
        // Completion on another thread must not need a lock held across the wait.
        pthread_t t;
        VERIFY(!pthread_create(&t,NULL,reply_thread219,NULL));
        VERIFY(!pthread_join(t,NULL));
    } else reply219(item->during, YES);
    if (is219("CancelWait")) active=NO;
    if (is219("HotWait")) heat=NSProcessInfoThermalStateSerious;
    if (is219("TimeoutWait")) now=limit;
    if (is219("ClockWait")) --now;
    if (is219("WaitThrow") || is219("ThrowAfterImage"))
        @throw [NSException exceptionWithName:@"wait" reason:nil userInfo:nil];
    return item->wait;
}
#define VTDecompressionSessionWaitForAsynchronousFrames wait219
'''

WORKER = r'''
static void replay(void) {
    trial=item->variant;
    scenario219=item->name;
    now=100;
    active=trial!=CancelEntry;
    heat=NSProcessInfoThermalStateFair;
    created=submitted=hardware=observed=closed=disposed=checked=wrapped=inspected=0;
    waits=released_output=at_gate=0;
    NSDictionary *facts=nil;
    CMSampleBufferRef result=HD97CopyVTImage(is219("Input") ? NULL : INPUT,
        limit,^BOOL{
            if (submitted && !at_gate && !hardware) {
                // Place a callback after the first lock but before the wait,
                // or immediately after the receipt has been closed.
                if (!waits && is219("GateArrival")) {
                    at_gate=1;
                    reply219(item->during, YES);
                } else if (waits && is219("AfterWait")) {
                    at_gate=1;
                    saved(0,0,PICTURE,zero,duration);
                }
            }
            return active;
        },&facts);
    VERIFY(at_gate==(is219("GateArrival") || is219("AfterWait")));
    VERIFY(facts && ![facts isKindOfClass:NSMutableDictionary.class]);
    VERIFY(created==(!is219("Input") && trial!=CancelEntry));
    VERIFY(submitted==(created && trial!=SessionFail));
    VERIFY(closed==created && disposed==created && !outstanding && !retained && !formats);
    VERIFY(inspected==checked && (!result || (result==OUTPUT && wrapped)));
    if (result) drop(result);
    VERIFY(wrapped==released_output);
    if (saved) {
        // Deliberately deliver a real image token after the return. It must
        // neither acquire a retain nor change the already exported receipt.
        NSDictionary *snapshot=[NSDictionary dictionaryWithDictionary:facts];
        saved(0,0,PICTURE,zero,duration);
        VERIFY([snapshot isEqual:facts] && !retained && !formats && !outstanding);
        saved=nil;
    }
    NSDictionary *record=@{@"name":@(item->name), @"facts":facts, @"waits":@(waits),
        @"hardware":@(hardware), @"shared":@(observed), @"checked":@(checked),
        @"wrapped":@(wrapped), @"output":@((BOOL)(result!=NULL))};
    NSData *data=[NSJSONSerialization dataWithJSONObject:record options:0 error:nil];
    VERIFY(data.length && fwrite(data.bytes,1,data.length,stdout)==data.length);
    putchar('\n');
}
static void *worker(void *arg) {
    (void)arg;
    for (unsigned i=0;i<sizeof cases219/sizeof *cases219;++i) @autoreleasepool {
        item=&cases219[i];
        replay();
    }
    return NULL;
}
'''

def harness(rows):
    # Only the doubles are replaced. The import compiles the actual receipt,
    # callback, snapshot, wait, gate handling, teardown and output packaging.
    src = SURFACE["harness"]()
    items = [f'    {{"{r.name}", {r.before}, {r.during}, {r.image}, {r.submit}, {r.wait}, '
             f'{r.callback}, {r.sent}, {r.received}, {r.trial}}},' for r in rows]
    for start, end, block in (
        ("static OSStatus decode(", "static OSStatus query120(", SETUP.replace("// CASES", "\n".join(items))),
        ("static NSString *originalStatus(", "int main(void)", WORKER),
    ):
        a = src.index(start)
        src = src[:a] + block + src[src.index(end, a):]
    for old, new in (
        ("static enum Trial trial;", "static enum Trial trial;\nstatic const char *scenario219;"),
        ("case %d line %d", "case %s line %d"),
        (",trial,__LINE__,#e", ",scenario219,__LINE__,#e"),
        ("    BOOL hw = CFEqual", "    VERIFY(waits==(WANT_WAIT && !item->submit));\n    BOOL hw = CFEqual"),
        ("    *out=OUTPUT;", '    if (is219("LateWrap")) saved(0,0,PICTURE,zero,duration);\n    *out=OUTPUT;'),
        ("    if (p==SESSION)",
         "    if (p==OUTPUT) { VERIFY(wrapped && !released_output++); return; }\n    if (p==SESSION)"),
        ("return FAKE_BACKING ?", 'return !is219("NoSurface") ?'),
        ('    *facts = @{@"matched":@YES, @"status":@"ok",',
         '    BOOL ok=!is219("WrongPixel");\n    *facts = @{@"matched":@(ok), @"status":ok ? @"ok":@"pixels",'),
        ('@"crc":@0x877301ad};\n\n    return YES;',
         '@"crc":@(ok ? 0x877301ad : 0)};\n    return ok;'),
    ):
        if src.count(old) != 1:
            raise ValueError(old)
        src = src.replace(old, new)
    if src.count('#import "HD97VT.m"') != 1:
        raise ValueError("missing production worker")
    return src


def replay(tmp, version, rows):
    exe = Path(tmp) / f"session{version}"
    flags = [*SURFACE["FIX"]["DEFS"], "-DTB_AV_SURFACE185=1",
             f"-DWANT_WAIT={int(version >= 17)}", f"-DWANT_ASYNC={int(version == 18)}"]
    if version >= 17:
        flags.append("-DTB_AV_WAIT215=1")
    if version == 18:
        flags.append("-DTB_AV_ASYNC215=1")
    env = dict(os.environ, TMPDIR=tmp, HOME=tmp, CLANG_MODULE_CACHE_PATH=str(Path(tmp) / "cache"))
    env.pop("SDKROOT", None)
    cmd = ["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fobjc-arc-exceptions",
           "-fblocks", "-fno-modules", "-Wall", "-Wextra", "-Werror", "-O1", *flags,
           "-I", SURFACE["POOL"]["APP"], "-x", "objective-c", "-", "-framework", "Foundation",
           "-framework", "CoreFoundation", "-o", exe]
    subprocess.run(cmd, input=harness(rows), text=True, cwd=tmp, env=env, check=True, timeout=45)
    data = subprocess.check_output([exe], cwd=tmp, env=env, timeout=10)
    return [json.loads(line) for line in data.splitlines()]


def validate(facts, version):
    return PROTOCOL["_idr_vt"](facts, shared=True, surface185=True, reference=PROTOCOL["IDR_MAIN720"],
                               wait215=version >= 17, async215=version == 18)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires the macOS SDK")
class WaitSession(unittest.TestCase):
    def check_case(self, version, case, row):
        status = case.asynchronous if version == 18 and case.asynchronous else case.sync
        facts = row["facts"]
        self.assertEqual(facts["status"], status)
        self.assertIs(row["output"], status == "ok")
        self.assertEqual(row["wrapped"], status == "ok" or case.name == "LateWrap")
        pixel = status in {"ok", "timing", "pixels"} or case.name == "LateWrap"
        self.assertEqual(row["checked"], pixel)
        self.assertEqual("has_surface" in facts, pixel)
        if pixel:
            self.assertIs(facts["has_surface"], case.name != "NoSurface")
        submitted = case.name not in {"Input", "Session", "CancelEntry"}
        protected = case.name in {"CancelSubmit", "HotSubmit", "TimeoutSubmit", "ClockSubmit"}
        aborted = protected or case.name == "SubmitThrow"
        wait = version >= 17 and submitted and not case.submit and not aborted
        self.assertEqual(row["waits"], int(wait))
        self.assertEqual(row["hardware"], submitted and status not in PRIVATE)
        self.assertEqual(row["shared"], case.name in {"Decoder", "DecoderDuring", "LateShared"})
        self.assertEqual("shared_status" in facts, case.name in {"Decoder", "DecoderDuring"})
        if "shared_status" in facts:
            self.assertIs(facts["shared"], True)
        if not submitted or version == 16:
            self.assertFalse({"wait", "async_requested", "callbacks_at_return"} & facts.keys())
        if status in PRIVATE:
            # Local guards and exceptions never become a VT wire row.
            with self.assertRaises(ValueError):
                validate(facts, version)
            if not wait or status == "exception":
                self.assertNotIn("wait", facts)
            return
        self.assertIs(validate(facts, version), status == "ok")
        if not submitted:
            return
        self.assertEqual(facts["submit"], case.submit)
        self.assertEqual(facts["callbacks"], case.before + case.during)
        images = 1 if case.name == "OnlySecondImage" else case.image * (case.before + case.during)
        self.assertEqual(facts["images"], images)
        self.assertEqual(facts["submit_flags"], case.sent)
        self.assertEqual(facts["callback_flags"], case.received)
        late = case.name in {"AfterWait", "LateHW", "LateShared", "LateClose", "LateWrap"}
        self.assertEqual(facts["late"], int(late))
        callback = -12910 if case.name == "ErrorSecond" else case.callback
        if facts["callbacks"]:
            self.assertEqual(facts["callback"], callback)
        self.assertEqual(facts["error"], case.submit or callback or case.wait)
        if version >= 17:
            self.assertEqual(facts["callbacks_at_return"], case.before)
            self.assertIs(facts["async_requested"], version == 18)
            self.assertEqual("wait" in facts, wait)
            if wait:
                self.assertEqual(facts["wait"], case.wait)
            for other in ({16, 17, 18} - {version}):
                with self.assertRaises(ValueError):
                    validate(facts, other)
        else:
            with self.assertRaises(ValueError):
                validate(facts, 17)

    def test_native_receipts_and_wait_boundaries(self):
        self.assertEqual(len({c.name for c in CASES}), len(CASES))
        legacy = {"Inline", "Input", "Session", "NoReply", "Submission", "AsyncSubmit", "Decoder", "LateClose"}
        self.assertLessEqual(legacy, {c.name for c in CASES})
        with tempfile.TemporaryDirectory() as tmp:
            for version in (16, 17, 18):
                with self.subTest(version=version):
                    cases = [r for r in CASES if version >= 17 or r.name in legacy]
                    rows = replay(tmp, version, cases)
                    self.assertEqual([r["name"] for r in rows], [c.name for c in cases])
                    for case, row in zip(cases, rows):
                        with self.subTest(case=case.name):
                            self.check_case(version, case, row)


if __name__ == "__main__":
    unittest.main()
