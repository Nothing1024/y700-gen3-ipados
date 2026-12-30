// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fake GENI register bank and KTZ8866. No physical I/O.
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuBacklightBus.h"

typedef struct {
    uint32_t reg[1024], sel, requests, aborts, writes, delays;
    uint8_t ktz[256];
    int fault, inconsistent;
    unsigned timingWrites;
} Fake;
static unsigned waits, pauses;
static void pause_ms(unsigned ms) {assert(ms == 150); ++pauses;}
static void delay(unsigned us) {assert(us == 10); ++waits;}
static uint32_t read_reg(void *ctx, uint32_t reg) {
    Fake *f = ctx;
    assert(reg < 4096 && !(reg & 3));
    if (reg == GENI_RX_FIFO) {
        f->reg[GENI_RX_FIFO_STATUS/4] = 0;
        return f->ktz[f->sel] ^ (f->inconsistent && f->requests == 5 ? 1u : 0u);
    }
    return f->reg[reg/4];
}
static void write_reg(void *ctx, uint32_t reg, uint32_t value) {
    Fake *f = ctx;
    assert(reg < 4096 && !(reg & 3));
    uint32_t *irq = &f->reg[GENI_M_IRQ_STATUS/4];
    if (reg == GENI_SCL_COUNTERS) {
        assert(value == 0x503018u && !f->reg[reg/4]);
        ++f->timingWrites;
        if (f->fault==4) return;
    }
    f->reg[reg/4] = value;
    if (reg == GENI_M_IRQ_CLEAR) *irq &= ~value;
    if (reg == GENI_M_CMD_CTRL) {
        assert(value == GENI_CMD_CTRL_CANCEL || value == GENI_CMD_CTRL_ABORT);
        ++f->aborts;
    }
    if (reg == GENI_M_CMD0) {
        assert(((value >> 9) & 0x7f) == 0x11);
        if ((value >> 27) == GENI_OP_WRITE) {
            ++f->requests;
            assert((f->reg[GENI_TX_LEN/4] == 1 && (value & GENI_STOP_STRETCH)) ||
                   (f->reg[GENI_TX_LEN/4] == 2 && !(value & GENI_STOP_STRETCH)));
            if (f->fault == 1) return;
            *irq = f->fault == 2 ? GENI_M_CMD_FAILURE | GENI_M_CMD_DONE : GENI_M_TX_WATERMARK;
        } else {
            assert((value >> 27) == GENI_OP_READ && f->reg[GENI_RX_LEN/4] == 1);
            f->reg[GENI_RX_FIFO_STATUS/4] = (f->fault == 3 ? 0 : 1);
            *irq = GENI_M_CMD_DONE;
        }
    }
    if (reg == GENI_TX_FIFO) {
        if (f->reg[GENI_TX_LEN/4] == 2) {
            unsigned address = value & 255, data = value >> 8;
            assert(address == 4 || address == 5);
            assert(data <= 255);
            if (address == 4) assert((data & ~7u) == (f->ktz[4] & ~7u));
            else assert(data != 0);
            f->ktz[address] = (uint8_t)data;
            ++f->writes;
        } else {
            assert(value == 4 || value == 5 || value == 8);
            f->sel = value;
        }
        *irq = GENI_M_CMD_DONE;
    }
}
static void reset(Fake *f, unsigned level) {
    memset(f, 0, sizeof(*f));
    f->reg[GENI_FW_REVISION/4] = GENI_PROTO_I2C << 8;
    f->reg[GENI_CLK_CFG/4] = 0x11;
    f->reg[GENI_SCL_COUNTERS/4] = 0x123456;
    f->ktz[8] = 0x4f;
    f->ktz[4] = (level & 7) | 0x38;
    f->ktz[5] = level >> 3;
    waits = 0;
}

static Fake *observed;
static unsigned timingPolls, late;
static void settle(unsigned ms) {
    assert(ms == 25u);
    if (++timingPolls==late) observed->reg[GENI_SCL_COUNTERS/4]=0x503018u;
}
static void setTimingCase(Fake *f) {
    reset(f, 1600); observed=f;
    timingPolls=late=0;
    f->reg[GENI_FW_REVISION/4]=0x304u;
    f->reg[GENI_CLK_CFG/4]=0x21u;
    f->reg[GENI_SCL_COUNTERS/4]=0u;
    f->reg[0x908/4]=3u;
}
int main(void) {
    assert(tb_bl_pin_ready(4, 4, 0x200, 2));
    assert(!tb_bl_pin_ready(0, 4, 0x200, 2));
    assert(!tb_bl_pin_ready(4, 4, 0x200, 0));
    Fake f;
    GeniIo io = {read_reg,write_reg,&f};
    TbBlBus b;
    uint8_t en = 0;
    unsigned actual = 0;
    for (int i=0; i<5; ++i) {
        reset(&f, 930);
        if (!i) f.reg[GENI_FW_REVISION/4] = 1 << 8;
        if (i == 1) f.reg[GENI_IF_DISABLE/4] = 1;
        if (i == 2) f.reg[TB_BL_STATUS/4] = 1;
        if (i == 3) f.reg[GENI_SCL_COUNTERS/4] = 0;
        if (i == 4) f.reg[GENI_RX_FIFO_STATUS/4] = 1;
        assert(tb_bl_prepare(&b, &io, delay));
        assert(tb_bl_initial(&b, &actual, &en) && !f.requests);
    }
    setTimingCase(&f);
    assert(tb_bl_timing(&io,settle)==2 && timingPolls==8u && f.timingWrites==1 && !f.requests);
    assert(tb_bl_timing(&io,settle)==0 && f.timingWrites==1);
    assert(!tb_bl_prepare(&b,&io,delay) && !tb_bl_initial(&b,&actual,&en) && actual==1600);
    setTimingCase(&f); late=4;
    assert(tb_bl_timing(&io,settle)==1 && timingPolls==4 && !f.timingWrites);
    for (unsigned i=0;i<9;i++) {
        setTimingCase(&f);
        if(i==0) f.reg[GENI_FW_REVISION/4]=0x303u;
        if(i==1) f.reg[GENI_CLK_CFG/4]=0x11u;
        if(i==2) f.reg[GENI_IF_DISABLE/4]=1u;
        if(i==3) f.reg[GENI_TX_FIFO_STATUS/4]=1u;
        if(i==4) f.reg[GENI_RX_FIFO_STATUS/4]=1u;
        if(i==5) f.reg[TB_BL_STATUS/4]=1u;
        if(i==6) f.reg[0x908/4]=1u;
        if(i==7) f.reg[0x908/4]=~0u;
        if(i==8) f.reg[GENI_SCL_COUNTERS/4]=0x123456u;
        assert(tb_bl_timing(&io,settle)<0 && !f.timingWrites && !f.requests);
    }
    setTimingCase(&f); f.fault=4;
    assert(tb_bl_timing(&io,settle)<0 && f.timingWrites==1 && !f.requests);
    puts("PASS inherited, delayed and absent SCL, busy bus, unknown controller, failed readback");
    for (unsigned i=0; i<2048; ++i) {
        reset(&f, i);
        assert(!tb_bl_prepare(&b,&io,delay));
        assert(tb_bl_read(&b, 2, &en) && !f.requests);
        int rc = tb_bl_initial(&b, &actual, &en);
        assert(i ? (rc == 0 && actual == i) : (rc != 0));
        assert(f.requests == 5 && b.completed == 5);
    }
    for (int i=1; i<=3; ++i) {
        reset(&f, 1000);
        f.fault = i;
        assert(!tb_bl_prepare(&b,&io,delay));
        assert(tb_bl_initial(&b, &actual, &en) && !b.allowed);
        assert(tb_bl_initial(&b, &actual, &en) && f.requests == 1);
        assert(i == 1 ? (waits == 6000 && f.aborts == 2) : !f.aborts);
    }
    reset(&f, 601);
    f.inconsistent = 1;
    assert(!tb_bl_prepare(&b,&io,delay) && tb_bl_initial(&b, &actual, &en));
    reset(&f, 600);
    f.ktz[8] = 0x0f;
    assert(!tb_bl_prepare(&b,&io,delay) && tb_bl_initial(&b, &actual, &en) && f.requests == 1);
    for (unsigned start=0; start<2048; ++start) {
        unsigned dim = 0, restored = 0;
        reset(&f, start);
        pauses = 0;
        assert(!tb_bl_prepare(&b,&io,delay));
        int rc = tb_bl_pulse(&b, start, &dim, &restored, pause_ms);
        if (start < 512) assert(rc && !f.writes && !f.requests);
        else {
            assert(!rc && start == restored && dim == start - 64 && f.writes == 2 && pauses == 2);
            assert(f.ktz[4] == ((start & 7) | 0x38) && f.ktz[8] == 0x4f);
        }
    }
    reset(&f, 1600);
    assert(!tb_bl_prepare(&b,&io,delay));
    assert(tb_bl_set(&b,0) && tb_bl_set(&b,2048) && !f.requests);
    assert(tb_bl_clamp(-1) == TB_BL_MIN && tb_bl_clamp(99999) == TB_BL_MAX);
    for (unsigned x=TB_BL_MIN; x<=TB_BL_MAX; ++x) {
        assert(!tb_bl_set(&b, x));
        assert((f.ktz[4] & 0xf8) == 0x38 && f.ktz[8] == 0x4f);
        assert((unsigned)((f.ktz[5]<<3) | (f.ktz[4]&7)) == x);
    }
    unsigned rising=TB_BL_MIN, falling=TB_BL_MAX;
    for (unsigned k=0; k<=313; ++k) {
        unsigned a=tb_bl_fade(TB_BL_MIN,TB_BL_MAX,k,313);
        unsigned z=tb_bl_fade(TB_BL_MAX,TB_BL_MIN,k,313);
        assert(a>=rising && z<=falling && a<=TB_BL_MAX && z>=TB_BL_MIN);
        rising=a; falling=z;
    }
    assert(rising==TB_BL_MAX && falling==TB_BL_MIN);
    puts("PASS 1984 visible levels, readback, reserved bits, fade and bounds");
    puts("PASS bounded backlight step, restore and readback");
    puts("PASS backlight register reads, 2048 levels, pin/firmware/FIFO checks, timeout, NACK, empty RX, inconsistent levels, disabled lamp");
}
