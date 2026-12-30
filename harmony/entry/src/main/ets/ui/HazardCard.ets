import { Hazard, emptyHazard } from '../domain/models';
import { categoryLabel, severityColor, severityLabel, statusColor, statusLabel, statusSoft } from '../domain/dictionary';
import { isOpenStatus, isOverdue } from '../domain/status';
import { formatTime } from './format';
import { Theme } from './theme';
import { StatusTag } from './StatusTag';
import { PriorityTag } from './PriorityTag';

/** 合并记录的标题取自主事件，不能当作本人的标题展示。 */
export function reporterTitle(hazard: Hazard): string {
  if (hazard.status === 'merged' || (hazard.merged_into_id ?? 0) > 0) {
    return hazard.description.trim() || '已合并的上报';
  }
  return hazard.title.trim() || hazard.description.trim() || '未填写描述';
}

/** 上报人对外状态短句：与 Web 上报人视图保持一致，不暴露内部流转名称。 */
export function reporterStatusLabel(status: string): string {
  if (status === 'pending') {
    return '已收到';
  }
  if (status === 'dispatched') {
    return '已安排处理';
  }
  if (status === 'processing') {
    return '处理中';
  }
  if (status === 'reviewing') {
    return '处理完成，等待验收';
  }
  if (status === 'closed') {
    return '已验收归档';
  }
  if (status === 'merged') {
    return '已合并';
  }
  if (status === 'returned') {
    return '已退回';
  }
  if (status === 'withdrawn') {
    return '已撤回';
  }
  return statusLabel(status);
}

/** 隐患事件卡片：列表页通用 */
@Component
export struct HazardCard {
  @Prop hazard: Hazard = emptyHazard();
  @Prop reporterView: boolean = false;
  /** 当前用户对该事件有未读通知：显示未读小圆点 + 未读标记 */
  @Prop unread: boolean = false;
  onCardClick: () => void = () => {
  };
  onResubmit: () => void = () => {
  };

  build() {
    Column({ space: 8 }) {
      Row({ space: 8 }) {
        Column().width(3).height(14).borderRadius(2)
          .backgroundColor(this.reporterView ? Theme.PRIMARY : severityColor(this.hazard.severity))
        Text(this.hazard.building_name + (this.hazard.location_detail.length > 0 ? ' · ' + this.hazard.location_detail : ''))
          .fontSize(13).fontColor(Theme.TEXT2).layoutWeight(1).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        if (this.unread) {
          Row({ space: 3 }) {
            Column().width(6).height(6).borderRadius(3).backgroundColor(Theme.PRIMARY)
            Text('未读').fontSize(11).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
          }
          .padding({ left: 6, right: 6, top: 2, bottom: 2 })
          .backgroundColor(Theme.PRIMARY_SOFT)
          .borderRadius(8)
        }
        if (this.reporterView) {
          Text(reporterStatusLabel(this.hazard.status)).fontSize(13).fontWeight(FontWeight.Medium)
            .fontColor(statusColor(this.hazard.status)).backgroundColor(statusSoft(this.hazard.status))
            .padding({ left: 8, right: 8, top: 3, bottom: 3 }).borderRadius(6).maxLines(1)
        } else {
          StatusTag({ status: this.hazard.status, rectifyRejected: this.hazard.rectify_rejected === true })
        }
      }.width('100%')
      Text(this.reporterView ? reporterTitle(this.hazard) : this.hazard.title || this.hazard.description)
        .fontSize(16).lineHeight(24).fontWeight(FontWeight.Medium)
        .fontColor(Theme.TEXT).maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis }).width('100%')

      if (!this.reporterView && this.hazard.status === 'merged' && this.hazard.merged_into_id !== null) {
        Text('主事件 #' + (this.hazard.merged_into_id ?? 0).toString())
          .fontSize(14).fontColor(Theme.PRIMARY).width('100%')
      }

      if (this.hazard.status === 'returned') {
        Row() {
          Text('补充后重新上报').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
            .padding({ left: 10, right: 10, top: 6, bottom: 6 })
            .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(8)
            .onClick(() => { this.onResubmit(); })
        }.width('100%')
      }
      if (this.reporterView && this.hazard.status === 'merged') {
        Text('已合并，点击查看处理进度').fontSize(12).fontColor(Theme.PRIMARY).width('100%')
      }

      Row({ space: 8 }) {
        if (this.reporterView) {
          Text(this.hazard.code).fontSize(12).fontColor(Theme.TEXT3).layoutWeight(1)
          Text(formatTime(this.hazard.created_at)).fontSize(12).fontColor(Theme.TEXT3)
        } else {
          Text(severityLabel(this.hazard.severity) + ' · ' + categoryLabel(this.hazard.category))
            .fontSize(13).fontColor(Theme.TEXT3)
          PriorityTag({
            priority: this.hazard.priority ?? '',
            severity: this.hazard.severity,
            fontSize: 11
          })
          if (isOverdue(this.hazard)) {
            Text('已超时').fontSize(11).fontColor(Theme.HIGH)
              .padding({ left: 6, right: 6, top: 2, bottom: 2 })
              .backgroundColor(Theme.HIGH_SOFT).borderRadius(6)
          }
          Text(this.hazard.deadline_at.length > 0 && isOpenStatus(this.hazard.status) ?
            '截止 ' + formatTime(this.hazard.deadline_at) : formatTime(this.hazard.created_at))
            .fontSize(12).fontColor(Theme.TEXT3).layoutWeight(1).textAlign(TextAlign.End)
        }
      }.width('100%').margin({ top: 3 })
    }
    .width('100%').padding(14)
    .backgroundColor(Theme.CARD)
    .borderRadius(Theme.RADIUS_MD)
    .border({ width: 1, color: Theme.LINE })
    .margin({ bottom: 10 })
    .onClick(() => {
      this.onCardClick();
    })
  }
}
