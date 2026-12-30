import { TimelineEvent, emptyTimelineEvent } from '../domain/models';
import { actionLabel } from '../domain/dictionary';
import { formatTime } from './format';
import { Theme } from './theme';

/** 处置时间轴单项：左侧圆点 + 连接线，右侧 操作人 / 动作 / 时间 / 内容 */
@Component
export struct TimelineItem {
  @Prop event: TimelineEvent = emptyTimelineEvent();
  @Prop isLast: boolean = false;

  build() {
    Stack({ alignContent: Alignment.TopStart }) {
      Column({ space: 4 }) {
        Row({ space: 6 }) {
          Text(this.event.actor_name)
            .fontSize(14)
            .fontWeight(FontWeight.Medium)
            .fontColor(Theme.TEXT)
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .layoutWeight(1)
          Text(actionLabel(this.event.action)).fontSize(13).fontColor(Theme.TEXT2)
          Text(formatTime(this.event.created_at))
            .fontSize(11)
            .fontColor(Theme.TEXT3)
        }
        .width('100%')

        Text(this.event.content)
          .fontSize(14)
          .fontColor(Theme.TEXT2)
          .lineHeight(20)
          .width('100%')
      }
      .width('100%')
      .alignItems(HorizontalAlign.Start)
      .padding({ left: 21, bottom: this.isLast ? 0 : 16 })
      .border({ width: { left: this.isLast ? 0 : 2 }, color: Theme.LINE })

      Column()
        .width(10)
        .height(10)
        .borderRadius(5)
        .backgroundColor(this.event.action === 'rejected' || this.event.action === 'returned' ? Theme.HIGH : Theme.TEXT3)
        .margin({ top: 4 })
    }
    .width('100%')
  }
}
