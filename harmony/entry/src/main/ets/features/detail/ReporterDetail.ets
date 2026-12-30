import {
  Hazard, HazardDetail, HazardImage, TempGuide, TimelineEvent, UserInfo, emptyAi, emptyHazard, emptyHazardDetail,
  ReviewItem, emptyTempGuide, emptyUser, tempGuideOf
} from '../../domain/models';
import { canResubmit, canWithdraw, isOpenStatus, withdrawBlockReason } from '../../domain/status';
import { statusColor, statusSoft } from '../../domain/dictionary';
import { SafetyGuide } from '../../ui/AiCard';
import { reporterStatusLabel, reporterTitle } from '../../ui/HazardCard';
import { PhotoGrid } from '../../ui/PhotoGrid';
import { formatTime } from '../../ui/format';
import { Theme } from '../../ui/theme';
import { CommentComposer } from './CommentComposer';
import { DetailActionBar } from './DetailActionBar';

// 进度只取动作与时间。新动作必须显式加入白名单，不能回退到原文或操作人。
const REPORT_PROGRESS: Map<string, string> = new Map<string, string>([
  ['created', '已收到上报'],
  ['resubmitted', '已重新上报'],
  ['dispatched', '已安排处理'],
  ['accepted', '已开始处理'],
  ['submitted', '处理完成，等待验收'],
  ['rejected', '正在继续处理'],
  ['closed', '已验收归档'],
  ['returned', '已退回，待补充'],
  ['withdrawn', '已撤回上报'],
  ['merged', '已合并相同上报']
]);

function ownsReport(userId: number, hazard: Hazard): boolean {
  return userId > 0 && hazard.reporter_id === userId;
}

function progressLabel(action: string): string {
  const label: string | undefined = REPORT_PROGRESS.get(action);
  return label !== undefined ? label : '';
}

/** 详情与提交回执共用。进入他人的合并主事件时，摘要只显示状态。 */
@Component
export struct ReporterSummary {
  @Prop hazard: Hazard = emptyHazard();
  @Prop userId: number = 0;
  @Prop guide: TempGuide = emptyTempGuide();
  @Prop returnReason: string = '';

  @Builder
  ownReport() {
    Column({ space: 9 }) {
      Row({ space: 8 }) {
        Text(reporterStatusLabel(this.hazard.status)).fontSize(14).fontWeight(FontWeight.Medium)
          .fontColor(statusColor(this.hazard.status)).backgroundColor(statusSoft(this.hazard.status))
          .padding({ left: 8, right: 8, top: 3, bottom: 3 }).borderRadius(6).maxLines(1)
        Text(formatTime(this.hazard.created_at)).fontSize(12).fontColor(Theme.TEXT3)
          .layoutWeight(1).textAlign(TextAlign.End)
      }.width('100%')
      Text(reporterTitle(this.hazard)).fontSize(19).fontWeight(FontWeight.Bold)
        .fontColor(Theme.TEXT).lineHeight(27).width('100%')
      if (this.hazard.description.trim().length > 0 && this.hazard.description.trim() !== reporterTitle(this.hazard)) {
        Text(this.hazard.description.trim()).fontSize(15).lineHeight(22).fontColor(Theme.TEXT2).width('100%')
      }
      Text(this.hazard.building_name + (this.hazard.location_detail.length > 0 ? ' · ' + this.hazard.location_detail : ''))
        .fontSize(14).fontColor(Theme.TEXT2).width('100%')
      Text('编号 ' + this.hazard.code).fontSize(12).fontColor(Theme.TEXT3)
      if (this.hazard.status === 'returned' && this.returnReason.length > 0) {
        Text('退回原因：' + this.returnReason).fontSize(14).lineHeight(21).fontColor(Theme.HIGH).width('100%')
          .padding(10).backgroundColor(Theme.HIGH_SOFT).borderRadius(Theme.RADIUS_SM)
      }
    }
    .width('100%').alignItems(HorizontalAlign.Start).padding(Theme.CARD_PAD)
    .backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS).border({ width: 1, color: Theme.LINE })
  }

  build() {
    Column({ space: 12 }) {
      if (ownsReport(this.userId, this.hazard)) {
        this.ownReport()
        if ((this.hazard.status === 'pending' || this.hazard.status === 'dispatched') &&
          (this.guide.items.length > 0 || this.guide.note.length > 0)) {
          SafetyGuide({ guide: this.guide })
        }
      } else {
        Row() {
          Text('主事件状态').fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).layoutWeight(1)
          Text(reporterStatusLabel(this.hazard.status)).fontSize(14).fontWeight(FontWeight.Medium)
            .fontColor(statusColor(this.hazard.status)).backgroundColor(statusSoft(this.hazard.status))
            .padding({ left: 8, right: 8, top: 3, bottom: 3 }).borderRadius(6).maxLines(1)
        }.width('100%').padding(Theme.CARD_PAD).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
      }
    }.width('100%')
  }
}

@Component
export struct ReporterDetail {
  @Prop user: UserInfo = emptyUser();
  @Prop detail: HazardDetail = emptyHazardDetail();
  @Prop version: number = 0;
  @Prop busy: boolean = false;
  @Prop pendingReviews: ReviewItem[] = [];
  onWithdrawReview: (reviewId: number) => void = () => {
  };
  @State expanded: boolean = false;
  onPreview: (path: string, caption: string) => void = () => {};
  onOpenDetail: (id: number) => void = () => {};
  onWithdraw: () => void = () => {};
  onResubmit: () => void = () => {};
  onSend: (content: string) => void = () => {};

  private isMine(): boolean {
    return ownsReport(this.user.id, this.detail.hazard);
  }

  private canComment(): boolean {
    const status: string = this.detail.hazard.status;
    return this.isMine() && isOpenStatus(status);
  }

  private photos(): HazardImage[] {
    return this.detail.images.filter((image: HazardImage) =>
      image.hazard_id === this.detail.hazard.id && image.kind === 'before');
  }

  private afterPhotos(): HazardImage[] {
    return this.detail.images.filter((image: HazardImage) =>
      image.hazard_id === this.detail.hazard.id && image.kind === 'after');
  }

  // 后端与 Mock 均按时间正序返回；退回补充和整改验收驳回是两种不同的动作。
  private returnReason(): string {
    if (!this.isMine() || this.detail.hazard.status !== 'returned') {
      return '';
    }
    for (let i = this.detail.timeline.length - 1; i >= 0; i--) {
      const event: TimelineEvent = this.detail.timeline[i];
      if (event.hazard_id === this.detail.hazard.id && event.action === 'returned') {
        const prefix: string = '退回补充：';
        return event.content.startsWith(prefix) ? event.content.substring(prefix.length).trim() : event.content.trim();
      }
    }
    return '';
  }

  private progress(): TimelineEvent[] {
    const mergedNow: boolean = this.detail.hazard.status === 'merged';
    return this.detail.timeline.filter((event: TimelineEvent) =>
      event.hazard_id === this.detail.hazard.id && REPORT_PROGRESS.has(event.action) &&
        (event.action !== 'merged' || mergedNow)).reverse();
  }

  private comments(): TimelineEvent[] {
    return this.detail.timeline.filter((event: TimelineEvent) =>
      event.hazard_id === this.detail.hazard.id && event.action === 'comment' && event.actor_id !== null);
  }

  private showCommunication(): boolean {
    if (!this.isMine()) {
      return false;
    }
    if (this.canComment()) {
      return true;
    }
    return this.detail.hazard.status !== 'returned' && this.comments().length > 0;
  }

  @Builder
  progressCard(events: TimelineEvent[]) {
    Column({ space: 12 }) {
      Text('处理进度').fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      if (events.length === 0) {
        Text('暂无进度更新').fontSize(13).fontColor(Theme.TEXT3)
      } else {
        ForEach(events, (event: TimelineEvent, index: number) => {
          Row({ space: 8 }) {
            Row().width(7).height(7).borderRadius(4).backgroundColor(index === 0 ? Theme.PRIMARY : Theme.LINE)
            Text(progressLabel(event.action)).fontSize(14)
              .fontColor(index === 0 ? Theme.PRIMARY : Theme.TEXT2).layoutWeight(1)
            Text(formatTime(event.created_at)).fontSize(12).fontColor(Theme.TEXT3)
          }.width('100%')
        }, (event: TimelineEvent, index: number) => event.id.toString() + ':' + index.toString())
      }
    }
    .width('100%').alignItems(HorizontalAlign.Start).padding(Theme.CARD_PAD)
    .backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
  }

  @Builder
  communication(events: TimelineEvent[]) {
    Column() {
      Row({ space: 8 }) {
        Text(this.canComment() ? '补充说明' : '沟通记录').fontSize(15).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
        if (events.length > 0) {
          Text(events.length.toString() + ' 条').fontSize(12).fontColor(Theme.TEXT3)
        }
        Blank()
        Text(this.expanded ? '收起' : '展开').fontSize(14).fontColor(Theme.PRIMARY)
      }.width('100%').padding(Theme.CARD_PAD).onClick(() => {
        this.expanded = !this.expanded;
      })
      if (this.expanded) {
        ForEach(events, (event: TimelineEvent) => {
          Column({ space: 4 }) {
            Text((event.actor_id === this.user.id ? '我' : '回复') + ' · ' + formatTime(event.created_at))
              .fontSize(12).fontColor(Theme.TEXT3)
            Text(event.content).fontSize(14).fontColor(Theme.TEXT).lineHeight(21).width('100%')
          }.width('100%').alignItems(HorizontalAlign.Start).padding({ left: 16, right: 16, bottom: 10 })
        }, (event: TimelineEvent) => event.id.toString())
        if (this.canComment()) {
          CommentComposer({ busy: this.busy, onSend: (text: string) => { this.onSend(text); } })
        }
      }
    }.width('100%').backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
  }

  build() {
    Column() {
      Scroll() {
        Column({ space: 12 }) {
          ReporterSummary({
            hazard: this.detail.hazard, userId: this.user.id,
            guide: tempGuideOf(this.detail.ai_result ?? emptyAi()), returnReason: this.returnReason()
          })
          if (this.isMine() && (this.detail.hazard.merged_into_id ?? 0) > 0) {
            Button('查看主事件进度 ›').height(44).width('100%').fontSize(15)
              .backgroundColor(Theme.PRIMARY_SOFT).fontColor(Theme.PRIMARY).borderRadius(Theme.RADIUS_MD)
              .onClick(() => { this.onOpenDetail(this.detail.hazard.merged_into_id ?? 0); })
          }
          if (this.isMine() && this.photos().length > 0) {
            Column() {
              PhotoGrid({
                label: '现场照片', images: this.photos(), version: this.version,
                onPreview: (path: string, caption: string) => { this.onPreview(path, caption); }
              })
            }.width('100%').padding(Theme.CARD_PAD).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
          }
          if (this.isMine() && this.detail.hazard.status === 'closed' && this.afterPhotos().length > 0) {
            Column({ space: 8 }) {
              Text('处理结果').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
              PhotoGrid({
                label: '整改后', images: this.afterPhotos(), version: this.version,
                widthPx: 120, heightPx: 90,
                onPreview: (path: string, caption: string) => { this.onPreview(path, caption); }
              })
            }.width('100%').padding(Theme.CARD_PAD).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
          }
          this.progressCard(this.progress())
          if (this.isMine() && this.pendingReviews.length > 0) {
            Column({ space: 8 }) {
              Text('人工复核申请').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
                .width('100%')
              ForEach(this.pendingReviews, (review: ReviewItem) => {
                Column({ space: 6 }) {
                  Text(review.reason.length > 0 ? review.reason : '对事件研判或处置结论申请人工复核')
                    .fontSize(13).fontColor(Theme.TEXT2).lineHeight(20).width('100%')
                  Button('撤回复核申请').height(38).width('100%').fontSize(13).fontWeight(FontWeight.Medium)
                    .fontColor(Theme.HIGH).backgroundColor(Theme.HIGH_SOFT).borderRadius(10).enabled(!this.busy)
                    .onClick(() => {
                      this.onWithdrawReview(review.id);
                    })
                }.width('100%').alignItems(HorizontalAlign.Start)
              }, (review: ReviewItem) => review.id.toString() + '_' + review.status)
            }.width('100%').padding(Theme.CARD_PAD).backgroundColor(Theme.CARD)
              .borderRadius(Theme.CARD_RADIUS).alignItems(HorizontalAlign.Start)
          }
          if (this.showCommunication()) {
            this.communication(this.comments())
          }
        }.width('100%').padding({ left: 16, right: 16, top: 12, bottom: 20 })
      }.layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
      if (this.isMine() && (canWithdraw(this.user, this.detail.hazard) || canResubmit(this.user, this.detail.hazard) ||
        withdrawBlockReason(this.user, this.detail.hazard).length > 0)) {
        DetailActionBar({
          canWithdraw: canWithdraw(this.user, this.detail.hazard),
          canResubmit: canResubmit(this.user, this.detail.hazard),
          withdrawHint: withdrawBlockReason(this.user, this.detail.hazard),
          busy: this.busy,
          onWithdraw: () => { this.onWithdraw(); },
          onResubmit: () => { this.onResubmit(); }
        })
      }
    }.width('100%').layoutWeight(1)
  }
}
