import { Theme } from './theme';

/**
 * 完善建议卡：规则/模型建议 + 整改要点清单（可逐条标记「已处理」，仅本地 UI 状态，不阻断提交）
 * + 「用模型生成」按钮位（loading 由父页面控制）。
 */
@Component
export struct GuidanceCard {
  @Prop suggestions: string[] = [];
  @Prop checklist: string[] = [];
  @Prop source: string = 'rule';
  @Prop modelLoading: boolean = false;
  @Prop hasReason: boolean = false;
  onUseModel: () => void = () => {
  };

  @State marked: boolean[] = [];

  aboutToAppear(): void {
    this.syncMarks();
  }

  private syncMarks(): void {
    const next: boolean[] = [];
    for (let i = 0; i < this.checklist.length; i++) {
      next.push(i < this.marked.length ? this.marked[i] : false);
    }
    this.marked = next;
  }

  private toggle(index: number): void {
    const next: boolean[] = this.marked.slice();
    while (next.length <= index) {
      next.push(false);
    }
    next[index] = !next[index];
    this.marked = next;
  }

  private isMarked(index: number): boolean {
    return index < this.marked.length && this.marked[index];
  }

  private doneCount(): number {
    let n: number = 0;
    for (let i = 0; i < this.marked.length; i++) {
      if (this.marked[i]) {
        n++;
      }
    }
    return n;
  }

  @Builder
  suggestionRows() {
    Column({ space: 7 }) {
      ForEach(this.suggestions, (text: string, index: number) => {
        Row({ space: 7 }) {
          Text((index + 1).toString()).fontSize(11).fontWeight(FontWeight.Bold).fontColor(Theme.PRIMARY)
            .width(18).height(18).textAlign(TextAlign.Center).backgroundColor(Theme.PRIMARY_SOFT).borderRadius(9)
          Text(text).fontSize(12.8).fontColor(Theme.TEXT2).lineHeight(19).layoutWeight(1)
        }
        .width('100%').alignItems(VerticalAlign.Top)
      }, (text: string, index: number) => 'sg' + index.toString() + '_' + text)
    }
    .width('100%').alignItems(HorizontalAlign.Start)
  }

  @Builder
  checklistRows() {
    Column({ space: 4 }) {
      ForEach(this.checklist, (text: string, index: number) => {
        Row({ space: 8 }) {
          SymbolGlyph(this.isMarked(index) ? $r('sys.symbol.checkmark_square') : $r('sys.symbol.square'))
            .fontSize(20).fontColor([this.isMarked(index) ? Theme.LOW : Theme.TEXT3])
          Text(text).fontSize(12.8).lineHeight(19).layoutWeight(1)
            .fontColor(this.isMarked(index) ? Theme.TEXT3 : Theme.TEXT2)
            .decoration({ type: this.isMarked(index) ? TextDecorationType.LineThrough : TextDecorationType.None })
          Text(this.isMarked(index) ? '已处理' : '标记')
            .fontSize(11).fontColor(this.isMarked(index) ? Theme.LOW : Theme.PRIMARY)
        }
        .width('100%').padding({ top: 6, bottom: 6, left: 4, right: 4 })
        .backgroundColor(this.isMarked(index) ? Theme.LOW_SOFT : Theme.FILL).borderRadius(9)
        .onClick(() => {
          this.toggle(index);
        })
      }, (text: string, index: number) => 'ck' + index.toString() + '_' + text)
    }
    .width('100%').alignItems(HorizontalAlign.Start)
  }

  build() {
    Column({ space: 10 }) {
      Row({ space: 6 }) {
        Text('完善建议').fontSize(14).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text(this.source === 'model' ? 'AI 生成' : '基于规则').fontSize(12).fontColor(Theme.TEXT3)
        Blank()
        if (this.checklist.length > 0) {
          Text(this.doneCount().toString() + '/' + this.checklist.length.toString())
            .fontSize(11.5).fontColor(Theme.TEXT3)
        }
      }
      .width('100%')

      if (this.suggestions.length > 0) {
        this.suggestionRows()
      }
      if (this.checklist.length > 0) {
        Divider().color(Theme.LINE).strokeWidth(1)
        Text('整改清单（选填）')
          .fontSize(11.5).fontColor(Theme.TEXT3).width('100%')
        this.checklistRows()
      }
      Button(this.modelLoading ? '生成中…' : '用 AI 生成建议')
        .height(40).fontSize(14).fontColor(this.modelLoading ? Theme.TEXT3 : Theme.PRIMARY)
        .backgroundColor(Theme.FILL).borderRadius(Theme.CARD_RADIUS)
        .enabled(!this.modelLoading)
        .onClick(() => {
          this.onUseModel();
        })
      if (this.hasReason) {
        Text('建议基于驳回/退回原因与类别处置方案生成；模型不可用时会保留当前规则建议。')
          .fontSize(11).fontColor(Theme.TEXT3).lineHeight(16).width('100%')
      }
    }
    .width('100%').padding(14).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE }).alignItems(HorizontalAlign.Start)
  }
}
