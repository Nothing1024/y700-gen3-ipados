# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic IDL2 boot options, fixed-slot publication and wire compatibility."""
from pathlib import Path
import runpy
import shutil
import struct
import unittest
import zlib

BT = runpy.run_path(str(Path(__file__).with_name('test_ipados27_bt_commit_kernel47.py')))
PKG, run_source, section = (BT[k] for k in ('PKG', 'run_source', 'section'))


def fixture():
    src = (PKG / 'Tb321fuIpados27Progress.c').read_text()
    gate = section(src, 'PE_parse_boot_argn("tb-g2", &trace', 'const uint64_t start = daily')
    publish = section(src, 'static __attribute__((noinline)) void publish_load(',
                      'static __attribute__((noinline)) void checksum(')
    archive = section(src, 'unsigned tb321fu_ipados27_load_history(', 'static uint64_t load_microseconds(')
    stub = BT['OLD']['PROGRESS'].split('static void gate(void)')[0]
    readers = section(stub, 'static uint64_t tb321fu_ipados27_bt_accept_tick(', 'static void configure(void)')
    # Allow a default IDL2 request while omitting or corrupting one other boot option.
    stub = 'static unsigned detail_mode;\n' + stub.replace('(i ? 1u : 2u)', '(i==8 ? detail_mode : i ? 1u : 2u)')
    return (stub.replace(readers, BT['READERS']).replace('// GATE', gate)
            .replace('// PUBLISH', publish).replace('// ARCHIVE', archive))


TEST = r'''
_Static_assert(TB_IDLE_WORDS==16 && TB_LOAD_ROWS==18 && TB_BT3_WORDS==12, "row sizes");
_Static_assert(1024+4*TB_LOAD_BT3_ARCHIVE_WORDS==12256 && 12256<=12*1024, "reply size");

static void gate(void) {
    detail_mode=2;
    tb321fu_autoreset_deadline_sec=95;
    for (exclude=0;exclude<=8;++exclude) {
        const unsigned values[]={0,1,2,3,5,UINT32_MAX}; // 5 omits this key.
        for (unsigned i=0;i<sizeof(values)/sizeof(*values);++i) {
            replacement=values[i];
            configure();
            unsigned want=exclude==8 ? (replacement<=2 ? replacement : 0)
                : (replacement==(exclude==0 ? 2u : 1u) ? 2u : 0);
            assert(load_history.idle_enabled==want && load_history.runs_enabled==!!want);
            assert(armed==!!want && load_history.bt_enabled==armed);
        }
    }
    exclude=11;
    for (unsigned t=74;t<=96;++t) {
        tb321fu_autoreset_deadline_sec=t;
        configure();
        assert(load_history.idle_enabled==(t==95 ? 2u : 0u));
    }
}

static void bits(void) {
    const unsigned positions[]={5,6,9,12};
    const uint32_t cpu[48]={[2]=5};
    struct tb_gov_window w={.seq=1, .unavailable_mask=UINT32_MAX, .regressed_mask=UINT32_MAX,
                            .excess_mask=UINT32_MAX, .outside_mask=UINT32_MAX};
    for (unsigned bit=0;bit<33;++bit) {
        memset(&load_history,0,sizeof load_history);
        load_history.idle_enabled=2;
        load_history.peaks_enabled=1;
        w.idle_pairs=bit==32 ? UINT32_MAX : 1u<<bit;
        tb_governor_record(&load_history,cpu,&w,0);
        for (unsigned j=0;j<4;++j) {
            const uint32_t mask=bit==32 ? 0xffu : bit/8==j ? 1u<<(bit%8) : 0;
            assert(load_history.idle[0][positions[j]]==(0xffu | (mask<<8)));
        }
    }
}

static void emit(unsigned detail, unsigned level) {
    // IDL alone, then THR with none of BTT or one of BTT1/2/3.
    detail_mode=detail;
    exclude=level ? 10 : 9;
    replacement=level ? level-1 : 0;
    tb321fu_autoreset_deadline_sec=95;
    configure();
    const unsigned sizes[]={9144,10368,11088,11160,11232};
    const unsigned size=sizes[level];
    assert(load_history.idle_enabled==detail && armed==replacement);
    const uint64_t start=1ull<<40, hz=19200000;
    accepted=start+6*hz;
    committed=start+4*hz;
    raw[1]=start+7*hz;
    commit_reads=0;
    static uint32_t guard[TB_LOAD_BT3_ARCHIVE_WORDS+2];
    uint32_t *out=guard+1;
    assert(!tb321fu_ipados27_load_history(out));
    for (unsigned t=5;t<=90;t+=5) {
        if (t==20) continue;
        uint32_t sum[64]={[2]=t,[3]=t*1000+7,[63]=0xa7000000u+t};
        struct tb_gov_window w={
            .seq=t==25 ? 0 : t<=15 ? 1 : t/5-2, .window_us=5000000, .ticks=120, .max_span_us=27,
            .excess_ticks=10, .paired_ticks=3, .max_lower_us=642, .max_lower_permille=15,
            .incomplete_ticks=11, .unavailable_mask=4, .regressed_mask=0x7b, .first_incomplete=10,
            .max_regressed_us=800, .excess_mask=0xe7, .max_excess_us=722, .outside_ticks=6,
            .outside_mask=0x60, .max_outside_us=701, .idle_pairs=t==35 ? 0 : 0x20412261u
        };
        const uint64_t age=t==30 ? (uint64_t)UINT32_MAX+1 : t==15 ? 5000001 : 1;
        progress_peaks.samples=t;
        progress_peaks.runs[0]=progress_peaks.runs[5]=t;
        unsigned before=reads;
        publish_load(sum,t==5 ? NULL : &w,age,start,start+t*hz,hz);
        publish_load(sum,NULL,0,start,start+t*hz,hz); // A retry must never overwrite published bytes.
        assert(reads==before+!!armed && accept_reads==(armed>=2 ? reads : 0));
        assert(commit_reads==(armed==3 && t>=10));
        memset(guard,0xad,sizeof guard);
        assert(tb321fu_ipados27_load_history(out)==size);
        assert(guard[0]==0xadadadadu && out[size/4]==0xadadadadu);
        for (unsigned i=t/5*TB_IDLE_WORDS;i<18*TB_IDLE_WORDS;++i) assert(!out[7992/4+i]);
    }
    assert(fwrite(out,1,size,stdout)==size);
    memset(guard,0xad,sizeof guard);
    if (armed) {
        assert(tb_load_archive_sized(&load_history,out,size/4-1)==10368);
        assert(out[10368/4]==0xadadadadu);
    }
}
int main(void) {
    gate();
    bits();
    for (unsigned level=0;level<=4;++level)
        for (unsigned detail=1;detail<=2;++detail) emit(detail,level);
}
'''


@unittest.skipUnless(shutil.which('clang'), 'clang required')
class IdlePairs(unittest.TestCase):
    def test_publication_and_compatibility(self):
        data = run_source(fixture() + TEST)
        for bt, size in enumerate((9144, 10368, 11088, 11160, 11232), -1):
            old, new, data = data[:size], data[size:2*size], data[2*size:]
            self.assertEqual(len(new), size)
            self.assertEqual(old[:7992] + old[9144:], new[:7992] + new[9144:])
            for i, t in enumerate(range(5, 91, 5)):
                for mode, buf in enumerate((old, new), 1):
                    row = buf[7992+64*i:8056+64*i]
                    if t == 20:
                        self.assertEqual(row, bytes(64))
                        continue
                    fields = [0] * 10
                    if t not in (5, 25, 30):
                        fields = [1 if t <= 15 else t//5-2, 4, 0x7b, 10, 800, 0xe7, 722, 6, 0x60, 701]
                        if mode == 2 and t != 35:
                            for j, mask in zip((1, 2, 5, 8), (0x61, 0x22, 0x41, 0x20)):
                                fields[j] |= mask << 8
                    expected = struct.pack('<8s13I', f'TBG2IDL{mode}'.encode(), t, t*1000+7,
                                           *fields, 0xa7000000+t)
                    self.assertEqual(row, expected + struct.pack('<I', zlib.crc32(expected)))
                if t == 20:
                    continue
                self.assertEqual(new[5760+64*i+8:5760+64*i+20], row[8:20])  # GOV1 time and seq.
                for offset, stride, magic in ((6912, 60, b'TBG2TMP1'), (9144, 68, b'TBG2THR1'),
                                              (10368, 4*(bt+9), f'TBG2BTT{bt}'.encode())):
                    if offset >= size:
                        continue
                    other = new[offset+i*stride:offset+(i+1)*stride]
                    self.assertEqual(other[:16], magic + row[8:16])
                    self.assertEqual(other[-8:], row[-8:-4] + struct.pack('<I', zlib.crc32(other[:-4])))
        self.assertFalse(data)
