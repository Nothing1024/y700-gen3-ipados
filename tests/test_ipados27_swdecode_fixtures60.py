# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline C layout, pinned data, and mutation checks. No media player."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import importlib.util

HERE = Path(__file__).resolve().parents[1] / 'tools/tb321fu-swdecode27'
spec = importlib.util.spec_from_file_location('hd', HERE/'hd.py')
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)
ABI = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
enum { Frames=30 };
struct Clip {
    const uint8_t *data;
    unsigned length, offsets[Frames+1], crc[Frames], all;
};
#include "Fixtures.h"
#define TB_AV_LOCAL 1
struct Movie {
    const uint8_t *bytes, *rgb, *alt;
    unsigned length, offset[Frames+1], crc[Frames], all;
};
#include "MovieFixtures.h"
int main(void) {
    for (unsigned i=0;i<2;++i) {
        const struct Clip *c=&clips[i];
        const struct Movie *m=&movies[i];
        if (!filenames[i] || c->offsets[0] || c->offsets[Frames]!=c->length ||
            m->offset[Frames]!=m->length || c->length>=131072 || m->length>=131072 ||
            m->rgb || m->alt || c->all!=m->all || memcmp(c->crc,m->crc,sizeof m->crc)) return 1;
        for (unsigned k=0;k<Frames;++k) {
            unsigned p=c->offsets[k], n=c->offsets[k+1]-p, size=m->offset[k+1]-m->offset[k];
            if (!size || n<6 || n>=16384 || n!=size+(i&&!k ? 86 : 0) ||
                memcmp(c->data+p,"\0\0\0\1",4) || !c->crc[k]) return 2;
        }
        printf("%s %u %u %08x\n",filenames[i],c->length,m->length,c->all);
    }
}
'''


class HD(unittest.TestCase):
    def test_header_abi(self):
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d)
            (tmp/'Fixtures.h').write_text(hd.sw_header())
            (tmp/'MovieFixtures.h').write_text(hd.movie_header())
            (tmp/'abi.c').write_text(ABI)
            env=dict(os.environ,HOME=d,TMPDIR=d,CLANG_MODULE_CACHE_PATH=d)
            env.pop('SDKROOT',None)
            subprocess.run(['cc','-std=c17','-Wall','-Wextra','-Werror','abi.c','-o','abi'],cwd=tmp,
                           env=env,check=True,timeout=30)
            subprocess.run([tmp/'abi'],cwd=tmp,env=env,check=True,timeout=5)

    def test_pinned_positions_and_tables(self):
        v=json.loads((hd.HERE/'inventory.json').read_bytes())
        self.assertEqual((v['width'],v['height'],v['count']),(1920,1080,30))
        for i,(clip,info,(_,data,stream,offsets,row)) in enumerate(zip(hd.clips(),v['clips'],hd._movies(),strict=True)):
            self.assertEqual(info['mp4Sha256'],sha256(data).hexdigest())
            self.assertEqual(info['annexSha256'],sha256(clip['data']).hexdigest())
            self.assertEqual(sha256(stream[:offsets[1]]).hexdigest(),info['firstAccessUnitSha256'])
            self.assertEqual(clip['crc'][0],info['first']['nv12CRC32'])
            self.assertEqual(clip['offsets'],info['annexOffsets'])
            self.assertEqual(clip['all'],row['nvPrefix'][-1])
            self.assertEqual(clip['codec'],264+i)
            self.assertEqual(info['pts'],info['dts'])
            self.assertEqual(info['pts'],list(range(0,30000,1000)))
            self.assertEqual(len(set(info['nv12Sha256'])),30)

    def test_corrupt_offsets_configuration_or_sample(self):
        for i,(_,data,_,_,row) in enumerate(hd._movies()):
            p=row['offsets']
            for j in (0,1,29,30):
                altered=p.copy()
                altered[j]-=1
                with self.assertRaises(ValueError):
                    hd._annex(i,data,altered)
            for pos in (hd.INPUTS[i][3][0][0]-1,hd.INPUTS[i][3][1][0],p[0],p[1]+4,len(data)-1):
                dirty=bytearray(data)
                dirty[pos]^=1
                with self.assertRaises(ValueError):
                    hd._annex(i,bytes(dirty),p)

    def test_other_size_or_modified_reference_rejected(self):
        with patch.object(hd,'HERE',HERE/'uhd'):
            with self.assertRaises(ValueError):
                hd.clips()
        with tempfile.TemporaryDirectory() as d, patch.object(hd,'HERE',Path(d)):
            (Path(d)/'checks.json').write_bytes((HERE/'hd/checks.json').read_bytes()+b' ')
            with self.assertRaises(ValueError):
                hd.sw_header()


if __name__=='__main__':
    os.nice(max(0,14-os.nice(0)))
    unittest.main()
