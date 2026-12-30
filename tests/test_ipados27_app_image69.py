# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Test the optional static image worker without launching the application probe."""
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-app27"
BUILD = runpy.run_path(str(APP / "build.py"))
REQUIRED = ("suite", "phases", "mtu", "text_steps", "orientation", "early_repeat", "power_state")
V16 = dict.fromkeys(REQUIRED, True)
V17 = dict(V16, image_pair=True)


class Options(unittest.TestCase):
    def test_build(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__) as module:
            from unittest.mock import Mock
            module["build_executable"] = runner = Mock()
            build(Path("."), **V16)
            self.assertEqual(runner.call_args.kwargs, V16)
            build(Path("."), **V17)
            self.assertEqual(runner.call_args.kwargs, V17)
            for key in REQUIRED:
                with self.assertRaises(ValueError):
                    build(Path("."), **(V17 | {key: False}))
            for v in (0, 1, None, "", [], {}):
                with self.assertRaises(ValueError):
                    build(Path("."), **dict(V17, image_pair=v))
            for key in ("pcm", "rate", "text_timing", "planar", "resume"):
                with self.assertRaises(ValueError):
                    build(Path("."), **(V17 | {key: True}))
            self.assertEqual(runner.call_count, 2)
        self.assertEqual(BUILD["IMAGE_PAIR_FLAGS"], ["-DTB_APP_IMAGE_PAIR=1"])

    def test_fixture_and_expected_pixels(self):
        code = (APP / "AppImageFixtures69.h").read_text()
        images = [bytes(int(v,16) for v in re.findall("0x([0-9a-f]{2})", group))
                  for group in re.findall(r"\{([^}]+)\}", code)]
        self.assertEqual([hashlib.sha256(x).hexdigest() for x in images], [
            "b371323df795e3289b19afd8f95abc94a44498f826046e8a0531daf13a427a8d",
            "990f4b8c22b5ff49db16a93e4a4414c183b450517c0446629dd52a3801f8f5d2"])
        code = (APP / "AppImage69.h").read_text()

        def table(key):
            text = code.split(" "+key+"[8][4] = {")[1].split("};")[0]
            return [[int(v) for v in item.split(",")] for item in re.findall(r"\{([^}]+)\}", text)]

        webp = [[3,129,255,255], [183,96,51,170], [240,36,195,85], [0,0,0,0],
                [132,228,12,170], [72,12,201,255], [9,207,111,85], [255,204,27,255]]
        self.assertEqual(table("webp"), [[r*a//255, g*a//255, b*a//255, a] for r,g,b,a in webp])
        heic = []
        for y in (45,186,72,210,133,55,160,102):
            luma, cb, cr = (y-16)*255/219, (116-128)*255/224, (136-128)*255/224
            r = luma+2*(1-.2126)*cr
            b = luma+2*(1-.0722)*cb
            g = (luma-.2126*r-.0722*b)/.7152
            heic.append([round(r), round(g), round(b), 255])
        self.assertEqual(table("heic"), heic)


SOURCE = r"""
#import <Foundation/Foundation.h>
#include "AppImage69.h"
#include <assert.h>
#define TB_APP_IMAGE_PAIR 1
#define TB_APP_ORIENTATION 1
#define TB_APP_TEXT_STEPS 1
struct AppOrientation { const char *status; };
struct AppSuite {
    const char *sql, *text, *pdf;
    _Atomic unsigned text_steps;
    uint64_t text_deadline;
    struct AppOrientation orientation;
    struct AppImage69 webp, heic;
};
static unsigned mode, jobs, uploads, checks;
static uint64_t tick, intervals[2];
static dispatch_block_t pending;
static void suite_sql(struct AppSuite *s) { s->sql="ok"; tick+=NSEC_PER_MSEC; }
static void suite_pdf(struct AppSuite *s) { s->pdf="ok"; tick+=NSEC_PER_MSEC; }
static void suite_text(struct AppSuite *s) {
    s->text="ok";
    tick+=NSEC_PER_MSEC;
    if (mode==1) tick=s->text_deadline+1;
}
static struct AppOrientation orientation_check(uint64_t deadline) {
    assert(deadline>tick && deadline-tick<=100*NSEC_PER_MSEC);
    tick+=NSEC_PER_MSEC;
    return (struct AppOrientation){mode==2?"pixels":"ok"};
}
static void enqueue(dispatch_group_t g, dispatch_block_t body) {
    assert(g && !pending);
    ++jobs;
    pending=[body copy];
}
static long wait_for_work(dispatch_group_t g,dispatch_time_t when) {
    assert(g);
    if (when==DISPATCH_TIME_NOW) {
        return pending || (mode==3 && jobs==4) || (mode==4 && jobs==5);
    }
    assert(pending && when>tick);
    if ((mode==5 && jobs==5) || (mode==6 && jobs==6)) {
        tick=when;
        return 1;
    }
    dispatch_block_t job=pending;
    pending=nil;
    job();
    return tick>when;
}
static struct AppImage69 simulate(enum AppImage69Kind kind, uint64_t end) {
    assert((checks==0 && kind==App69WebP) || (checks==1 && kind==App69HEIC));
    intervals[checks++]=end-tick;
    assert(end>tick && end-tick<=(kind==App69WebP?100:250)*NSEC_PER_MSEC);
    tick+=NSEC_PER_MSEC;
    struct AppImage69 r={.stage="ok", .elapsed_us=1000, .checked=kind==App69WebP?512:8192};
    if ((mode==7 && kind==App69WebP) || (mode==8 && kind==App69HEIC)) tick=end+1;
    if ((mode==9 && kind==App69WebP) || (mode==10 && kind==App69HEIC)) {
        tick=end;
        r.late=true;
        r.stage="finish";
    }
    if (mode==11 && kind==App69WebP) {
        r.stage="pixels";
        r.errors=r.changed=r.peak_rgb=1;
    }
    if (mode==12 && kind==App69HEIC) r=(struct AppImage69){.stage="decode",.elapsed_us=1000};
    return r;
}
// Real run_phase and run_phases with deterministic time and an in-memory work queue.
#define clock_gettime_nsec_np(id) tick
#define dispatch_time(base,delta) (tick+(delta))
#define dispatch_group_async(g,q,...) enqueue((g),(__VA_ARGS__))
#define dispatch_group_wait(g,until) wait_for_work((g),(until))
#define app_image69 simulate
#include "AppPhases26.h"
#undef app_image69
#undef clock_gettime_nsec_np
static const char *score(const char *status,struct AppSuite suite) {
    // ACTUAL SCORE
    return status;
}
static void publish_pair(struct AppSuite s,const char *status) {
    char json[1408];
    snprintf(json,sizeof json,"{\"status\":\"%s\"",status);
    assert(append_image69(json,sizeof json,"webp",&s.webp));
    assert(append_image69(json,sizeof json,"heic",&s.heic));
    printf("%s}\n",json);
    ++uploads;
}
int main(void) {
    @autoreleasepool {
        dispatch_group_t g=dispatch_group_create();
        for (mode=0;mode<=16;++mode) {
            tick=NSEC_PER_SEC;
            jobs=checks=0;
            intervals[0]=intervals[1]=0;
            uint64_t cap=tick+(mode==13?4:mode==14?5:mode==15?70:2250)*NSEC_PER_MSEC;
            struct AppPhase phases[3]={0};
            struct AppSuite s={0};
            if (mode!=16) s=run_phases(cap,false,phases,g);
            if (pending) {
                assert(mode==5 || mode==6);
                // A queued block cannot start work even if it runs after the caller has returned.
                unsigned count=checks;
                pending();
                pending=nil;
                assert(checks==count);
            }
            if (!mode) assert(checks==2 && intervals[0]==100*NSEC_PER_MSEC && intervals[1]==250*NSEC_PER_MSEC);
            if (mode==15) assert(checks==2 && intervals[0]==66*NSEC_PER_MSEC && intervals[1]==65*NSEC_PER_MSEC);
            if (mode==1 || mode==2 || mode==3 || mode==5 || mode==13 || mode==16) assert(!checks);
            if (mode==4 || mode==6 || mode==7 || mode==9 || mode==11 || mode==14) assert(checks==1);
            assert(!strcmp(score("mtu",s),"mtu"));
            char phases_json[512]={0};
            assert(append_phases(phases_json,sizeof phases_json,phases));
            publish_pair(s,score(mode==16?"thermal":mode==1?"suite":"ok",s));
        }
        struct AppImage69 limit={.stage="pixels",.checked=8192,.errors=8192,.changed=8192,
                                 .peak_rgb=255,.alpha_errors=8192,.elapsed_us=250000};
        char exact[1408]={0};
        memset(exact,'a',1023);
        assert(append_image69(exact,sizeof exact,"webp",&limit));
        assert(append_image69(exact,sizeof exact,"heic",&limit));
        assert(!append_image69(exact,strlen(exact)+1,"heic",&limit));
        assert(app_image69(App69WebP,0).late);
        struct AppSuite real={0};
        real.webp=app_image69(App69WebP,clock_gettime_nsec_np(CLOCK_MONOTONIC)+NSEC_PER_SEC);
        real.heic=app_image69(App69HEIC,clock_gettime_nsec_np(CLOCK_MONOTONIC)+NSEC_PER_SEC);
        publish_pair(real,"host");
        assert(uploads==18);
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires Apple ImageIO and clang")
class Images(unittest.TestCase):
    def test_phases_and_static_images(self):
        src = (APP/"TbApp27.m").read_text()
        start = src.index("#if TB_APP_ORIENTATION\n", src.index('status = "mtu"'))
        code = SOURCE.replace("// ACTUAL SCORE",src[start:src.index("#if TB_APP_PCM",start)])
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+"/modules")
            env.pop("SDKROOT",None)
            exe = Path(td)/"images"
            subprocess.run(["xcrun","--sdk","macosx","clang","-std=gnu17","-x","objective-c","-",
                            "-Wall","-Wextra","-Werror","-fobjc-arc","-fno-modules","-O1",
                            "-fsanitize=address,undefined","-fno-sanitize-recover=all","-I",APP,
                            "-framework","Foundation","-framework","ImageIO","-framework","CoreGraphics",
                            "-o",exe],input=code,env=env,text=True,check=True,timeout=25)
            names = subprocess.check_output(["nm","-uj",exe],env=env,timeout=10)
            for tag in (b"_socket",b"_connect",b"_nw_",b"_sysctl",b"_Audio",b"_IOSurface",b"_VTDecompression"):
                self.assertNotIn(tag,names)
            raw = subprocess.check_output([exe],env=env,timeout=6,text=True)
        data = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(len(data),18)
        expected = [
            ("ok","ok","ok"), ("suite","skipped","skipped"), ("orientation","skipped","skipped"),
            ("webp","budget","skipped"), ("heic","ok","budget"),
            ("webp","budget","skipped"), ("heic","ok","budget"),
            ("webp","budget","skipped"), ("heic","ok","budget"),
            ("webp","budget","skipped"), ("heic","ok","budget"),
            ("webp","pixels","skipped"), ("heic","ok","decode"),
            ("webp","budget","skipped"), ("heic","ok","budget"), ("ok","ok","ok"),
            ("thermal","skipped","skipped"), ("host","ok","ok")]
        for case,(row,want) in enumerate(zip(data,expected,strict=True)):
            self.assertEqual((row["status"],row["webp"]["stage"],row["heic"]["stage"]),want,case)
            for kind,count in (("webp",512),("heic",8192)):
                r = row[kind]
                self.assertIs(r["late"],r["stage"]=="budget")
                if r["stage"] in ("budget","skipped"):
                    self.assertFalse(any(v for k,v in r.items() if k not in ("late","stage")))
                elif r["stage"]=="ok":
                    self.assertEqual(r["checked"],count)
                    self.assertEqual((r["errors"],r["alpha_errors"]),(0,0))
                    self.assertLessEqual(r["peak_rgb"],int(kind=="heic"))
                    self.assertGreater(r["elapsed_us"],0)


if __name__ == "__main__":
    unittest.main()
