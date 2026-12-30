import { statusColor, statusLabel, statusSoft } from './theme';

@Component
export struct StatusTag {
  @Prop status: string = 'pending';
  /** 处理中且上次整改被验收驳回：界面显示为红色「已驳回」 */
  @Prop rectifyRejected: boolean = false;
  @Prop fontSize: number = 13;

  private effectiveStatus(): string {
    if (this.status === 'processing' && this.rectifyRejected) {
      return 'rejected';
    }
    return this.status;
  }

  build() {
    Text(statusLabel(this.effectiveStatus())).fontSize(this.fontSize).fontWeight(FontWeight.Medium)
      .fontColor(statusColor(this.effectiveStatus()))
      .backgroundColor(statusSoft(this.effectiveStatus()))
      .padding({ left: 8, right: 8, top: 3, bottom: 3 })
      .borderRadius(6)
      .maxLines(1)
  }
}
