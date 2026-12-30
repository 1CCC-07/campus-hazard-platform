import {
  AiResult, AssignmentRecommendation, Hazard, PlanStep, TempGuide, emptyAi, emptyHazard, emptyTempGuide, adviceOf, planOf,
  recommendationOf, riskOf, tempGuideOf
} from '../domain/models';
import { formatTime } from './format';
import { Theme } from './theme';
import { RiskTag } from './RiskTag';

/** AI 处置决策卡片：摘要 + 风险 + 方案 + 建议 + 建议分配 + 临时应对（按条件） */
@Component
export struct AiCard {
  @Prop ai: AiResult = emptyAi();
  @Prop hazard: Hazard = emptyHazard();
  @Prop ruleText: string = '';
  @Prop showTempGuide: boolean = false;

  @Builder
  sectionTitle(text: string) {
    Row({ space: 6 }) {
      Row()
        .width(2.5)
        .height(12)
        .backgroundColor(Theme.PRIMARY)
        .borderRadius(2)
      Text(text)
        .fontSize(12.5)
        .fontWeight(FontWeight.Medium)
        .fontColor(Theme.TEXT2)
    }
    .width('100%')
    .alignItems(VerticalAlign.Center)
    .margin({ top: 14, bottom: 7 })
  }

  @Builder
  bullets(items: string[]) {
    Column({ space: 4 }) {
      ForEach(items, (item: string, index: number) => {
        Text('• ' + item)
          .fontSize(13)
          .fontColor(Theme.TEXT2)
          .lineHeight(21)
          .width('100%')
      }, (item: string, index: number) => index.toString() + item)
    }
    .width('100%')
  }

  @Builder
  riskBlock() {
    Column({ space: 6 }) {
      this.sectionTitle('风险等级评估')
      RiskTag({ risk: riskOf(this.ai) })
      Text('影响范围：' + riskOf(this.ai).impact)
        .fontSize(12.5)
        .fontColor(Theme.TEXT2)
        .lineHeight(19)
        .width('100%')
        .margin({ top: 4 })
      if (riskOf(this.ai).factors.length > 0) {
        Text('计分依据：' + riskOf(this.ai).factors.join('；'))
          .fontSize(12)
          .fontColor(Theme.TEXT3)
          .lineHeight(18)
          .width('100%')
      }
    }
    .width('100%')
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  planBlock() {
    Column({ space: 7 }) {
      this.sectionTitle('推荐处置方案')
      ForEach(planOf(this.ai).steps, (s: PlanStep, index: number) => {
        Row({ space: 8 }) {
          Text(s.order.toString())
            .fontSize(11)
            .fontWeight(FontWeight.Bold)
            .fontColor(Theme.PRIMARY)
            .width(19)
            .height(19)
            .textAlign(TextAlign.Center)
            .backgroundColor(Theme.PRIMARY_SOFT)
            .borderRadius(10)
            .margin({ top: 1 })
          Column({ space: 2 }) {
            Text(s.action)
              .fontSize(13)
              .fontColor(Theme.TEXT2)
              .lineHeight(20)
              .width('100%')
            Text(s.owner_role + ' · 预计 ' + s.eta_hours.toString() + 'h · 交付：' + s.deliverable)
              .fontSize(11)
              .fontColor(Theme.TEXT3)
              .width('100%')
          }
          .layoutWeight(1)
          .alignItems(HorizontalAlign.Start)
        }
        .width('100%')
        .alignItems(VerticalAlign.Top)
      }, (s: PlanStep, index: number) => index.toString() + s.action)
      if (planOf(this.ai).accept_points.length > 0) {
        Text('验收要点：' + planOf(this.ai).accept_points.join('；'))
          .fontSize(12)
          .fontColor(Theme.TEXT3)
          .lineHeight(18)
          .width('100%')
          .margin({ top: 4 })
      }
    }
    .width('100%')
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  adviceBlock() {
    Column({ space: 6 }) {
      this.sectionTitle('处置建议')
      if (adviceOf(this.ai).immediate.length > 0) {
        Text('现场管控')
          .fontSize(12)
          .fontWeight(FontWeight.Medium)
          .fontColor(Theme.TEXT)
          .width('100%')
        this.bullets(adviceOf(this.ai).immediate)
      }
      if (adviceOf(this.ai).protection.length > 0) {
        Text('人员防护')
          .fontSize(12)
          .fontWeight(FontWeight.Medium)
          .fontColor(Theme.TEXT)
          .width('100%')
        this.bullets(adviceOf(this.ai).protection)
      }
      if (adviceOf(this.ai).interim.length > 0) {
        Text('临时措施')
          .fontSize(12)
          .fontWeight(FontWeight.Medium)
          .fontColor(Theme.TEXT)
          .width('100%')
        this.bullets(adviceOf(this.ai).interim)
      }
      if (adviceOf(this.ai).longterm.length > 0) {
        Text('长期整改')
          .fontSize(12)
          .fontWeight(FontWeight.Medium)
          .fontColor(Theme.TEXT)
          .width('100%')
        this.bullets(adviceOf(this.ai).longterm)
      }
    }
    .width('100%')
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  recommendBlock() {
    Column({ space: 5 }) {
      this.sectionTitle('建议分配')
      this.recommendLine('责任部门', recommendationOf(this.ai).department);
      this.recommendLine('建议处置人',
        recommendationOf(this.ai).assignee_name !== null ? recommendationOf(this.ai).assignee_name as string : '暂无（建议人工派单）');
      this.recommendLine('建议时限', recommendationOf(this.ai).deadline_hours.toString() + ' 小时');
      this.recommendLine('命中规则', recommendationOf(this.ai).rule);
      Text(recommendationOf(this.ai).rationale)
        .fontSize(12)
        .fontColor(Theme.TEXT3)
        .lineHeight(18)
        .width('100%')
      if (recommendationOf(this.ai).alternatives.length > 0) {
        Text('备选：' + altText(recommendationOf(this.ai)))
          .fontSize(12)
          .fontColor(Theme.TEXT3)
          .lineHeight(18)
          .width('100%')
      }
    }
    .width('100%')
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  recommendLine(label: string, value: string) {
    Row({ space: 8 }) {
      Text(label)
        .fontSize(12)
        .fontColor(Theme.TEXT3)
        .width(64)
      Text(value)
        .fontSize(12.5)
        .fontColor(Theme.TEXT2)
        .layoutWeight(1)
    }
    .width('100%')
    .alignItems(VerticalAlign.Top)
  }

  build() {
    Column() {
      Row({ space: 8 }) {
        Row()
          .width(4)
          .height(18)
          .backgroundColor(Theme.PRIMARY)
          .borderRadius(2)
        Text('AI 研判与决策').fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        Text(this.hazard.ai_mode === 'fallback' ? '基于规则' : 'AI 研判')
          .fontSize(11.5)
          .fontColor(this.hazard.ai_mode === 'fallback' ? Theme.MEDIUM : Theme.PRIMARY)
          .backgroundColor(this.hazard.ai_mode === 'fallback' ? Theme.MEDIUM_SOFT : Theme.PRIMARY_SOFT)
          .padding({ left: 8, right: 8, top: 3, bottom: 3 })
          .borderRadius(9)
      }
      .width('100%')
      .alignItems(VerticalAlign.Center)
      .margin({ bottom: 10 })

      if (this.showTempGuide && tempGuideOf(this.ai).items.length > 0) {
        SafetyGuide({ guide: tempGuideOf(this.ai) })
      }

      Text(this.ai.summary)
        .fontSize(14)
        .fontColor(Theme.TEXT)
        .lineHeight(23)
        .width('100%')

      this.riskBlock()

      if (this.ai.hazards.length > 0) {
        this.sectionTitle('风险点')
        this.bullets(this.ai.hazards)
      }

      if (this.ai.actions.length > 0) {
        this.sectionTitle('处置动作')
        this.bullets(this.ai.actions)
      }

      this.planBlock()
      this.adviceBlock()
      this.recommendBlock()

      if (this.ai.guideline_refs.length > 0) {
        Row({ space: 6 }) {
          ForEach(this.ai.guideline_refs, (ref: string) => {
            Text('依据预案 ' + ref)
              .fontSize(12)
              .fontWeight(FontWeight.Medium)
              .fontColor(Theme.PRIMARY)
              .backgroundColor(Theme.PRIMARY_SOFT)
              .padding({ left: 10, right: 10, top: 4, bottom: 4 })
              .borderRadius(12)
          }, (ref: string) => ref)
        }
        .width('100%')
        .margin({ top: 11 })
      }

      Divider().color(Theme.LINE).strokeWidth(1).margin({ top: 12, bottom: 10 })

      Row() {
        Text('责任部门 ' + (this.hazard.department === null ? '待定' : this.hazard.department))
          .fontSize(12).fontColor(Theme.TEXT2).layoutWeight(1)
        Text('处置时限 ' + this.hazard.deadline_hours.toString() + 'h')
          .fontSize(12).fontColor(Theme.TEXT2).layoutWeight(1)
        Text('截止 ' + formatTime(this.hazard.deadline_at))
          .fontSize(12).fontColor(Theme.TEXT2)
      }
      .width('100%')

      if (this.ruleText.length > 0) {
        Row({ space: 6 }) {
          Text('匹配规则').fontSize(12).fontColor(Theme.TEXT3)
          Text(this.ruleText).fontSize(12).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT).layoutWeight(1)
        }
        .width('100%')
        .margin({ top: 7 })
      }

      if (this.hazard.ai_mode === 'fallback') {
        Row({ space: 6 }) {
          Text('!')
            .fontSize(12).fontWeight(FontWeight.Bold).fontColor(Theme.MEDIUM)
            .width(18).height(18).textAlign(TextAlign.Center).backgroundColor(Theme.MEDIUM_SOFT).borderRadius(9)
          Text('AI 大模型服务暂不可用，当前结论由规则引擎兜底生成，仅供参照，请人工复核。')
            .fontSize(12).fontColor(Theme.MEDIUM).lineHeight(19).layoutWeight(1)
        }
        .width('100%')
        .padding(10)
        .backgroundColor(Theme.MEDIUM_SOFT)
        .borderRadius(10)
        .border({ width: 1, color: Theme.MEDIUM_SOFT })
        .margin({ top: 11 })
        .alignItems(VerticalAlign.Top)
      }
    }
    .width('100%')
    .padding(16)
    .backgroundColor(Theme.CARD)
    .borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 3 })
    .alignItems(HorizontalAlign.Start)
  }
}

/** 独立安全提示：只接收临时应对建议，供上报人视图单独使用。 */
@Component
export struct SafetyGuide {
  @Prop guide: TempGuide = emptyTempGuide();

  build() {
    Column({ space: 6 }) {
      Row({ space: 6 }) {
        SymbolGlyph($r('sys.symbol.exclamationmark_triangle')).fontSize(18).fontColor([Theme.MEDIUM])
        Text(this.guide.title || '安全提示')
          .fontSize(14)
          .fontWeight(FontWeight.Bold)
          .fontColor(Theme.MEDIUM)
      }
      .width('100%')

      ForEach(this.guide.items, (item: string, index: number) => {
        Text((index + 1).toString() + '. ' + item)
          .fontSize(13)
          .fontColor(Theme.MEDIUM)
          .lineHeight(20)
          .width('100%')
      }, (item: string, index: number) => index.toString() + item)

      Text(this.guide.note)
        .fontSize(11.5)
        .fontColor(Theme.MEDIUM)
        .lineHeight(17)
        .width('100%')
        .margin({ top: 2 })
    }
    .width('100%')
    .padding(12)
    .backgroundColor(Theme.MEDIUM_SOFT)
    .borderRadius(12)
    .border({ width: 1, color: Theme.MEDIUM_SOFT })
    .alignItems(HorizontalAlign.Start)
    .margin({ bottom: 4 })
  }
}

function altText(rec: AssignmentRecommendation): string {
  const parts: string[] = [];
  for (let i = 0; i < rec.alternatives.length; i++) {
    const a = rec.alternatives[i];
    parts.push(a.assignee_name + '（在办 ' + a.load.toString() + '）');
  }
  return parts.join('、');
}
