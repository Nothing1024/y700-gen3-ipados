// SPDX-License-Identifier: BSD-2-Clause-Patent
// These immutable blobs are taken from the pinned host package, embedded in
// __LASTDATA_CONST,__lpass and authenticated by the platform's normal PAS sequence.
#include <stdint.h>
#include <stddef.h>
#if defined(KERNEL)
#include <libkern/libkern.h>
#else
#include <string.h>
#endif
#include <sys/errno.h>
extern const uint8_t tb321fu_adsp[], tb321fu_adsp_dtb[];
extern const uint32_t tb321fu_adsp_bytes,tb321fu_adsp_dtb_bytes;

int sheng_fw_open(const char *name, void **handle, uint64_t *bytes);
int sheng_fw_read(void *handle, uint64_t offset, void *to,size_t length);
void sheng_fw_close(void *handle);

static unsigned firmware_size(const void *handle) {
    if(handle==tb321fu_adsp && tb321fu_adsp_bytes==0x17b4928)return tb321fu_adsp_bytes;
    if(handle==tb321fu_adsp_dtb && tb321fu_adsp_dtb_bytes==0xef38)return tb321fu_adsp_dtb_bytes;
    return 0;
}
int sheng_fw_open(const char *name, void **handle, uint64_t *bytes) {
    if(!name || !handle || !bytes)return EINVAL;
    *handle=NULL;*bytes=0;
    if(!strcmp(name,"ram:adsp"))*handle=(void *)tb321fu_adsp;
    if(!strcmp(name,"ram:adsp_dtb"))*handle=(void *)tb321fu_adsp_dtb;
    *bytes=firmware_size(*handle);
    return *bytes?0:ENOENT;
}
int sheng_fw_read(void *handle, uint64_t offset, void *to,size_t length) {
    unsigned bytes=firmware_size(handle);
    if(!to || !bytes || offset>bytes || length>bytes-offset)return EINVAL;
    memcpy(to,(const uint8_t *)handle+offset,length);
    return 0;
}
void sheng_fw_close(void *handle) {(void)handle;}
