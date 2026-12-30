// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional isolated codec run. No video, USB, playback or recording.
#pragma once
#include "Tb321fuAudioCodec.h"

static void tb_audio_emit(void *context,const char *line) {
    m2a_device_send_log_note((struct m2a_device *)context,line);
}
static void tb_audio_start(id<MTLDevice> device) {
    static dispatch_once_t once;
    dispatch_once(&once,^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,35000000000LL),
                       dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
            @autoreleasepool {
                struct m2a_plugin_device_state *st=m2a_plugin_device_state_for(device);
                if(!st || !st->core_dev || !st->init_hw_emitted)return;
                struct m2a_device *core=st->core_dev;
                tb_audio_emit(core,"M2A_TAS 1");
                tb_audio_codec_probe(tb_audio_emit,core);
                tb_audio_emit(core,"M2A_TAS 2");
            }
        });
    });
}
