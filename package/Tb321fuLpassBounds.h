// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU ZUX 1.5.10.184. No target other than the two reserved ranges.
#ifndef TB321FU_LPASS_BOUNDS_H
#define TB321FU_LPASS_BOUNDS_H
#include "QcomMdt.h"

static inline int tb321fu_lpass_valid(const QcomMdtImage *m, uint64_t base, uint64_t capacity) {
    const int is_dtb=base==0x9de80000u && capacity==0x80000u;
    if (!is_dtb && !(base==0x9df00000u && capacity==0x4080000u)) return 0;
    if (!m || m->elf64 || !m->relocatable || m->count!=(is_dtb?3u:56u) ||
        m->hash!=(int)m->count-1 || m->min_address!=base || m->max_address!=(is_dtb?0x9de8dd40u:0xa1f80000u) ||
        m->file_size!=(is_dtb?0xef38u:0x17b4928u) || m->header_size!=52u+32u*m->count ||
        m->segment[m->hash].file_size!=(is_dtb?4044u:8284u)-m->header_size ||
        qcom_mdt_span(m)>capacity) return 0;
    if (m->segment[0].load || m->segment[m->hash].load) return 0;
    for (unsigned i=1;i<m->count-1;++i) {
        const QcomMdtSegment *s=m->segment+i;
        uint64_t at=0;
        if (!s->load || !(s->flags&QCOM_MDT_RELOCATABLE) || !s->memory_size ||
            s->file_size>s->memory_size || qcom_mdt_place(m,i,base,capacity,&at) ||
            at+base!=s->address || s->address+s->memory_size>m->max_address) return 0;
        for (unsigned j=1;j<i;++j) {
            const QcomMdtSegment *p=m->segment+j;
            if (p->address<s->address+s->memory_size && s->address<p->address+p->memory_size) return 0;
        }
    }
    return 1;
}
#endif
