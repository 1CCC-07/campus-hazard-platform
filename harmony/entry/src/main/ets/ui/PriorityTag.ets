import { effectivePriority, priorityColor, priorityLabel, prioritySoft } from '../domain/dictionary';

/** 事件优先级小胶囊：紧急（红）/ 高（橙）/ 普通（蓝）/ 低（灰）；未返回 priority 时按严重度推导 */
@Component
export struct PriorityTag {
  @Prop priority: string = '';
  @Prop severity: string = '';
  @Prop fontSize: number = 11;
  /** 是否带「优先级」前缀（详情信息卡用；列表卡片保持紧凑） */
  @Prop withPrefix: boolean = false;

  private effective(): string {
    return effectivePriority(this.priority, this.severity);
  }

  build() {
    Text((this.withPrefix ? '优先级 ' : '') + priorityLabel(this.effective()))
      .fontSize(this.fontSize)
      .fontWeight(FontWeight.Medium)
      .fontColor(priorityColor(this.effective()))
      .backgroundColor(prioritySoft(this.effective()))
      .padding({ left: 7, right: 7, top: 2, bottom: 2 })
      .borderRadius(8)
      .maxLines(1)
  }
}
