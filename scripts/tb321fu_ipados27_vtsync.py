# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Observe four existing cache operations in lab-only staged copies of the Iris drivers."""


def _replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected Iris sync site: {old[:72]}")
    return text.replace(old, new)


def _include(text):
    header = '#include "Tb321fuVtSync271.h"'
    if header in text:
        raise ValueError("Iris sync observation already staged")
    memory = '#include <IOKit/IOMemoryDescriptor.h>'
    return _replace(text, memory, memory + "\n" + header)


def stage_media(text):
    text = _include(text)
    text = _replace(text, "if (!input) cacheSync(memory, need);",
                    "if (!input) tb_sync271::media(memory, need, m->encoder, tb_sync271::Mapped);")
    return _replace(text, "(cacheSync(memory, b->plane.bytesused), false)",
                    "(tb_sync271::media(memory, b->plane.bytesused, m->encoder, tb_sync271::Input), false)")


def stage_host(text):
    text = _include(text)
    text = _replace(text, "memory->performOperation(kIOMemoryIncoherentIOFlush, 0, m.length);",
                    "tb_sync271::note(tb_sync271::Pool, tb_sync271::flush(memory, m.length));")
    text = _replace(text, "if (buffer.memory) buffer.memory->performOperation(kIOMemoryIncoherentIOFlush, 0, buffer.length);",
                    "const auto flushResult = tb_sync271::flush(buffer.memory, buffer.length);")
    # Associate the outcome only with this successful sendDemt. No slot or frame
    # identifier leaves emitFrame. A rejected guest reply is still a sent message.
    sent = "delivery::note(delivery::DirectSent);"
    return _replace(text, sent, sent + "\n            tb_sync271::note(tb_sync271::Sent, flushResult);")
