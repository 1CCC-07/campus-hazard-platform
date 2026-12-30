import { severityColor, severityLabel, Theme } from './theme';

/** 隐患等级标签：高危 / 中危 / 低危 */
@Component
export struct SeverityTag {
  @Prop severity: string = 'medium';
  @Prop fontSize: number = 13;

  build() {
    Text(severityLabel(this.severity))
      .fontSize(this.fontSize)
      .fontWeight(FontWeight.Medium)
      .fontColor(this.severity === 'low' ? Theme.TEXT3 : severityColor(this.severity))
  }
}
