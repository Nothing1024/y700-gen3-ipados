// SPDX-License-Identifier: BSD-2-Clause-Patent
// Methods of TBPreviewScreen. All UIKit operations belong to the owner thread.
- (UIView *)createTiles {
    NSMutableArray<UIButton *> *buttons=[NSMutableArray arrayWithCapacity:8];
    NSMutableArray<UIStackView *> *groups=[NSMutableArray arrayWithCapacity:2];
    for (unsigned row=0;row<2;++row) {
        UIStackView *group=[UIStackView new];
        group.axis=UILayoutConstraintAxisHorizontal;
        group.distribution=UIStackViewDistributionFillEqually;
        group.spacing=6;
        for (unsigned column=0;column<4;++column) {
            const unsigned slot=4*row+column;
            UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem];
            button.tag=slot;
            button.clipsToBounds=YES;
            button.layer.cornerRadius=8;
            button.imageView.contentMode=UIViewContentModeScaleAspectFit;
            button.accessibilityLabel=[NSString stringWithFormat:@"查看第 %u 帧",TBTimelinePositions[slot]+1];
            [button addTarget:self action:@selector(selectTile:) forControlEvents:UIControlEventTouchUpInside];
            NSLayoutConstraint *height=[button.heightAnchor constraintGreaterThanOrEqualToConstant:44];
            height.priority=999;
            height.active=YES;
            [group addArrangedSubview:button];
            [buttons addObject:button];
        }
        [groups addObject:group];
    }
    self.tiles=buttons;
    UIStackView *rows=[[UIStackView alloc] initWithArrangedSubviews:groups];
    rows.axis=UILayoutConstraintAxisVertical;
    rows.spacing=6;
    rows.hidden=YES;
    self.tileRows=rows;
    return rows;
}
- (void)clearTimeline {
    [self.timeline cancel];
    self.timeline=nil;
    for (UIButton *button in self.tiles) [button setImage:nil forState:UIControlStateNormal];
    self.tileRows.hidden=YES;
}
- (void)selectTile:(UIButton *)sender {
    if (!self.active || self.auditing || self.timeline || self.tileRows.hidden ||
        sender.tag<0 || sender.tag>=8 || self.tiles[(NSUInteger)sender.tag]!=sender) return;
    self.position.value=(float)TBTimelinePositions[sender.tag];
    [self drag];
}
- (void)makeTimeline {
    if (!self.active || self.auditing || self.saving) return;
    if (self.timeline) {
        [self resetEngine];
        self.notice.text=@"时间轴已停止，没有保存这次记录。";
        [self sourceChanged];
        return;
    }
    [self resetEngine];
    const unsigned movie=(unsigned)(2*self.size.selectedSegmentIndex+self.codec.selectedSegmentIndex);
    self.timeline=[[TBVideoTimeline alloc] initWithMovie:movie];
    if (!self.timeline) {
        self.notice.text=@"无法开始生成时间轴。";
        [self sourceChanged];
        return;
    }
    self.selected.text=@"正在核对时间轴 0 / 8";
    self.notice.text=@"八处全部通过后可点按缩图。报告将保存在应用内。";
    [self startPolling];
    [self controls];
}
- (void)collectTimeline {
    TBVideoTimeline *timeline=self.timeline;
    const unsigned before=timeline.tileCount;
    const unsigned state=[timeline poll];
    if (state==TB_SCRUB_WAIT) {
        if (before!=timeline.tileCount)
            self.selected.text=[NSString stringWithFormat:@"正在核对时间轴 %u / 8",timeline.tileCount];
        return;
    }
    [self stopPolling];
    self.timeline=nil;
    if (state==TB_SCRUB_READY && timeline.engine) {
        self.engine=timeline.engine;
        for (unsigned i=0;i<8;++i) {
            UIImage *tile=[UIImage imageWithCGImage:[timeline imageAtSlot:i]];
            tile=[tile imageWithRenderingMode:UIImageRenderingModeAlwaysOriginal];
            [self.tiles[i] setImage:tile forState:UIControlStateNormal];
            self.tiles[i].imageView.contentMode=UIViewContentModeScaleAspectFit;
        }
        self.tileRows.hidden=NO;
        self.requestedFrame=TBTimelinePositions[7];
        self.position.value=(float)self.requestedFrame;
        self.image.image=[UIImage imageWithCGImage:[timeline imageAtSlot:7]];
        self.selected.text=@"选择第 30 帧，共 30 帧";
        self.position.accessibilityValue=self.selected.text;
        self.shown.text=[NSString stringWithFormat:@"八处预览通过 · %.1f 毫秒\n点按缩图或拖动查看其他位置",
            [timeline.report[@"elapsed_us"] doubleValue]/1000.0];
        self.image.accessibilityValue=self.shown.text;
    } else {
        self.selected.text=[NSString stringWithFormat:@"时间轴停止，步骤 %u。",timeline.stage];
        self.shown.text=@"时间轴未生成。可单独点选位置。";
        self.image.image=nil;
        self.image.accessibilityValue=nil;
    }
    if (timeline.report) [self save:timeline.report];
    [self controls];
}
