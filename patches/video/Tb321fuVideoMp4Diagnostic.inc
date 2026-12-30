// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only used in an isolated copy. Stage 22: local preflight details, not OSStatus.
static unsigned tb_mp4_preflight(struct tb_mp4_result *result,int32_t status) {
    if (result) result->status=status;
    return 22;
}

unsigned tb_mp4_read(unsigned index, CFStringRef pixel_key,
                     int (*consume)(void *, CVImageBufferRef, CMTime),
                     void *context, struct tb_mp4_result *result) {
    if (result) *result=(struct tb_mp4_result){0};
    if (!pixel_key || !result || !consume || !context ||
        index >= sizeof tb_mp4_files / sizeof *tb_mp4_files) return tb_mp4_preflight(result,-2201);
    const struct tb_mp4_file file = tb_mp4_files[index];
    if (!file.bytes || !file.length || file.length > 8192) return tb_mp4_preflight(result,-2202);
    @autoreleasepool {
        @try {
            const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            const struct tb_mp4_api *api = tb_mp4_open();
            if (!api) return tb_mp4_preflight(result,-2203);
            TB321fuVideoMp4Source *source = [TB321fuVideoMp4Source new];
            if (!source) return tb_mp4_preflight(result,-2204);
            source.data = [NSData dataWithBytes:file.bytes length:file.length];
            if (source.data.length!=file.length) return tb_mp4_preflight(result,-2205);
            source.url = [NSURL URLWithString:[NSString stringWithFormat:@"tb321fu-fixture://clip/%u.mp4", index]];
            if (!source.url || source.url.isFileURL) return tb_mp4_preflight(result,-2206);
            Class assetClass = NSClassFromString(@"AVURLAsset");
            if (!assetClass) return tb_mp4_preflight(result,-2207);
            AVURLAsset *asset = [(AVURLAsset *)[assetClass alloc] initWithURL:source.url options:nil];
            if (!asset) return tb_mp4_preflight(result,-2208);
            AVAssetResourceLoader *loader = asset.resourceLoader;
            if (!loader) return tb_mp4_preflight(result,-2209);
            dispatch_queue_t queue = dispatch_queue_create("tb321fu.fixture", DISPATCH_QUEUE_SERIAL);
            if (!queue) return tb_mp4_preflight(result,-2210);
            unsigned stage=0;
            @try {
                [loader setDelegate:source queue:queue];
                stage=tb_mp4_decode(api, asset, pixel_key, consume, context, result, start);
            } @finally {
                [loader setDelegate:nil queue:nil];
                result->delivered=source.delivered;
                result->requests=source.requests;
            }
            if (!stage && (!source.requests || source.delivered < file.length)) return 29;
            return stage;
        } @catch (NSException *exception) {
            (void)exception;
            return 30;
        }
    }
}
