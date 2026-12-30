// SPDX-License-Identifier: BSD-2-Clause-Patent
// Methods of TBPreviewScreen. A drag or a source change abandons a still.
- (unsigned)currentMovie {
    return (unsigned)(2*self.size.selectedSegmentIndex+self.codec.selectedSegmentIndex);
}
- (BOOL)stillReady {
    NSArray<NSNumber *> *row=self.engine.last;
    return self.active && !self.auditing && !self.timeline && !self.saving &&
        self.engine && !self.engine.failed && !self.engine.pending && row.count==8 &&
        row[0].unsignedIntValue==self.currentMovie && row[1].unsignedIntValue==self.requestedFrame &&
        !row[2].unsignedIntValue && !row[3].intValue && row[7].unsignedIntValue==1 && self.image.image;
}
- (void)cancelStill {
    if (!self.still) return;
    [self.still cancel];
    self.still=nil;
    self.notice.text=@"已取消清晰取图，没有保存本次报告。";
}
- (void)stillPressed {
    if (self.still) {
        [self cancelStill];
        [self controls];
        return;
    }
    if (![self stillReady]) return;
    unsigned movie=self.currentMovie,frame=self.requestedFrame;
    TBFullRequest *request=[TBFullRequest new];
    __weak TBPreviewScreen *weakSelf=self;
    BOOL started=[request startMovie:movie position:frame completion:^(NSDictionary *record,CGImageRef cg) {
        TBPreviewScreen *owner=weakSelf;
        if (owner.still!=request) return;
        owner.still=nil;
        if (![owner stillReady] || owner.currentMovie!=movie || owner.requestedFrame!=frame) {
            [owner controls];
            return;
        }
        if (cg) {
            owner.image.image=[UIImage imageWithCGImage:cg];
            owner.shown.text=[NSString stringWithFormat:@"第 %u 帧 · %@ × %@ · %.2f 毫秒\n"
                @"保留原图尺寸，按窗口大小显示。",frame+1,record[@"width"],record[@"height"],
                [record[@"elapsed_us"] doubleValue]/1000.0];
            owner.image.accessibilityValue=owner.shown.text;
        } else {
            owner.shown.text=[NSString stringWithFormat:@"保留上一张画面。清晰取图停止，步骤 %@，返回 %@。",
                record[@"stage"],record[@"status"]];
        }
        [owner save:record];
    }];
    if (!started) {
        self.notice.text=@"上一次取图仍在释放资源，请稍后重试。";
        return;
    }
    self.still=request;
    self.notice.text=@"正在取清晰画面，拖动会取消本次取图。";
    [self controls];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,2250*NSEC_PER_MSEC),dispatch_get_main_queue(),^{
        TBPreviewScreen *owner=weakSelf;
        if (owner.still==request) {
            [owner cancelStill];
            owner.notice.text=@"取图超时，保留上一张画面。没有保存本次报告。";
            [owner controls];
        }
    });
}
