/* SPDX-License-Identifier: GPL-2.0-only */
/* Real staged state machine with the upstream host kernel/device stand-ins. */
#include "standins.h"
extern "C" {
volatile int32_t opd2404_video_stats[24];
volatile uint32_t opd2404_video_smmu_fault;
volatile int opd2404_vtpv_attach_rc;
volatile uint32_t vt_paravirt_stage, vt_paravirt_dropped;
volatile uint32_t vt_host_sessions, vt_host_errors;
int qcom_iris_encoder_set_format(qcom_iris_session *, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) { return 0; }
int qcom_iris_encoder_start_input(qcom_iris_session *s) { return qcom_iris_decoder_start_input(s); }
int qcom_iris_encoder_start_output(qcom_iris_session *s) { return qcom_iris_decoder_start_output(s, 0, 0); }
int qcom_iris_encoder_resume(qcom_iris_session *s) { return qcom_iris_decoder_resume(s); }
int qcom_iris_encoder_drain(qcom_iris_session *s) { return qcom_iris_decoder_drain(s); }
int qcom_iris_encoder_request_sync_frame(qcom_iris_session *) { return 0; }
}
#include "IrisMedia.cpp"

static uint32_t values[24];
void checkDisabled(unsigned trace, unsigned timer) {
    tb321fu_ipados27_iris_begin(trace, timer);
    tb_iris27::done(false, 100, false, false);
    tb_iris27::add(true, tb_iris27::InputQueued);
    memset(values, 0xa5, sizeof values);
    CHECK(!tb321fu_ipados27_iris_stats(values));
    for (auto v: values) CHECK(!v);
}

void runDirection(unsigned device) {
    const bool encoder = device == IrisMediaEncoder;
    auto *v = values + (encoder ? 18 : 12);
    uint32_t id = 0;
    CHECK(iris_media_open(device, &id) == 0);
    Media *m = find(id);
    CHECK(m && m->encoder == encoder);
    m->inSize = m->outSize = m->info.output_size = 4096;
    m->inCount = m->outCount = 1;
    m->inputOn = m->haveInfo = m->opened = true;
    IOMemoryDescriptor memory;
    memory.length = 4096;
    V4l2Buffer b = {};
    b.type = TypeOutputMplane;
    b.plane.length = 4096;
    b.plane.bytesused = 8192;
    CHECK(iris_media_qbuf(device, id, &b, &memory) != 0);  // too large
    b.plane.bytesused = 512;
    failQueue = true;
    CHECK(iris_media_qbuf(device, id, &b, &memory) != 0);
    failQueue = false;
    CHECK(iris_media_qbuf(device, id, &b, &memory) == 0);
    CHECK(iris_media_qbuf(device, id, &b, &memory) != 0);  // duplicate
    b.type = TypeCaptureMplane;
    b.plane.bytesused = 0;
    CHECK(iris_media_qbuf(device, id, &b, &memory) == 0);  // held
    CHECK(tb321fu_ipados27_iris_stats(values) && v[0] == 1 && v[1] == 0);
    CHECK(streamOn(m, TypeCaptureMplane) == 0);
    CHECK(tb321fu_ipados27_iris_stats(values) && v[1] == 1);
    qcom_iris_frame f = {};
    f.index = 1;
    f.data_size = 512;
    outputDone(nullptr, &m->iris, &f);
    CHECK(tb321fu_ipados27_iris_stats(values) && !v[2]);  // out of range
    f.index = 0;
    outputDone(nullptr, &m->iris, &f);
    CHECK(tb321fu_ipados27_iris_stats(values) && v[2] == 1);
    m->iris.sub_state |= QcomIrisSubOutputPause;
    CHECK(iris_media_qbuf(device, id, &b, &memory) == 0);  // held
    CHECK(tb321fu_ipados27_iris_stats(values) && v[1] == 1);
    const uint32_t start[] = {0};
    CHECK((encoder ? encoderCommand(m, start) : decoderCommand(m, start)) == 0);
    CHECK(tb321fu_ipados27_iris_stats(values) && v[1] == 2);
    f.error = true;
    outputDone(nullptr, &m->iris, &f);  // nonempty error
    CHECK(tb321fu_ipados27_iris_stats(values) && v[2] == 1 && v[4] == 1);
    failQueue = true;
    CHECK(iris_media_qbuf(device, id, &b, &memory) != 0);
    failQueue = false;
    CHECK(tb321fu_ipados27_iris_stats(values) && v[1] == 2);
    auto produce = [&](uint32_t bytes, bool error, bool last) {
        CHECK(iris_media_qbuf(device, id, &b, &memory) == 0);
        f.error = error; f.last = last; f.data_size = bytes;
        outputDone(nullptr, &m->iris, &f);
    };
    produce(0, true, true);
    produce(0, false, false);
    produce(512, false, true);
    if (encoder) produce(512, false, false);
    m->draining = true;
    produce(0, false, true);
    CHECK(!m->draining && !m->eos);
    CHECK(tb321fu_ipados27_iris_stats(values));
    CHECK(v[0] == 1 && v[1] == (encoder ? 7u : 6u) && v[2] == (encoder ? 3u : 2u));
    CHECK(v[3] == 1 && v[4] == 2 && v[5] == 1);
    CHECK(v[1] == v[2] + v[3] + v[4] + v[5]);
    CHECK(iris_media_close(device, id) == 0);
}

int main() {
    CHECK(!tb321fu_ipados27_iris_stats(nullptr));
    checkDisabled(0, 0);
    checkDisabled(0, 105);
    checkDisabled(1, 105);
    checkDisabled(2, 0);
    checkDisabled(2, 15);
    checkDisabled(2, 91);
    checkDisabled(2, 185);
    checkDisabled(3, 105);
    tb321fu_ipados27_iris_begin(2, 135);
    CHECK(tb321fu_ipados27_iris_stats(values));
    for (auto v: values) CHECK(!v);
    opd2404_video_stats[0] = -3;
    opd2404_video_stats[1] = -12;
    opd2404_video_stats[10] = -22;
    opd2404_video_smmu_fault = 13;
    opd2404_vtpv_attach_rc = -1;
    vt_paravirt_stage = 1;
    CHECK(tb321fu_ipados27_iris_stats(values));
    CHECK(int32_t(values[0]) == -3 && int32_t(values[1]) == -12 && int32_t(values[2]) == -22);
    CHECK(values[3] == 13 && int32_t(values[4]) == -1 && values[5] == 1);
    opd2404_video_stats[0] = 6;
    opd2404_vtpv_attach_rc = 1;
    vt_paravirt_stage = 2;
    vt_host_sessions = 8; vt_host_errors = 4;
    iris_media_stats[6] = 2; iris_media_stats[4] = 7; iris_media_stats[13] = 123;
    vt_paravirt_dropped = 3;
    CHECK(tb321fu_ipados27_iris_stats(values));
    CHECK(values[0] == 6 && values[4] == 1 && values[5] == 2 && values[6] == 8 && values[7] == 4);
    CHECK(values[8] == 2 && values[9] == 7 && values[10] == 123 && values[11] == 3);
    for (unsigned i = 12; i < 24; ++i) CHECK(!values[i]);
    runDirection(IrisMediaDecoder);
    for (unsigned i = 18; i < 24; ++i) CHECK(!values[i]);
    runDirection(IrisMediaEncoder);
    CHECK(values[14] == 2 && values[20] == 3);
    CHECK(iris_media_stats[9] == 2 && iris_media_stats[10] == 13);
    CHECK(iris_media_stats[11] == 7 && iris_media_stats[12] == 4);
    CHECK(!deviceLock.held);
    puts("PASS gated Iris33 stats, independent queues, resume, callbacks, errors, empty LAST, raw counters");
}
