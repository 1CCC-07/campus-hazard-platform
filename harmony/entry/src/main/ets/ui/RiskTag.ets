import { riskColor, riskLabel, Theme } from './theme';
import { RiskAssessment, emptyRisk } from '../domain/models';

/** 风险等级标签：较大风险 · 72 分（可折叠依据） */
@Component
export struct RiskTag {
  @Prop risk: RiskAssessment = emptyRisk();
  @Prop fontSize: number = 13;
  @State expanded: boolean = false;

  build() {
    Column({ space: 6 }) {
      Row({ space: 6 }) {
        Text(riskLabel(this.risk.level) + ' · ' + this.risk.score.toString() + ' 分')
          .fontSize(this.fontSize + 1)
          .fontWeight(FontWeight.Bold)
          .fontColor(riskColor(this.risk.level))
        if (this.risk.basis.length > 0) {
          Text(this.expanded ? '收起依据' : '查看依据')
            .fontSize(this.fontSize)
            .fontColor(Theme.PRIMARY)
            .onClick(() => {
              this.expanded = !this.expanded;
            })
        }
      }
      .alignItems(VerticalAlign.Center)

      if (this.expanded && this.risk.basis.length > 0) {
        Column({ space: 3 }) {
          ForEach(this.risk.basis, (item: string, index: number) => {
            Text('· ' + item)
              .fontSize(this.fontSize)
              .fontColor($r('app.color.text2'))
              .lineHeight(18)
              .width('100%')
          }, (item: string, index: number) => index.toString() + item)
        }
        .width('100%')
      }
    }
    .alignItems(HorizontalAlign.Start)
  }
}
