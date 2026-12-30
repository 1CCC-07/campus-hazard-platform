import { Theme } from './theme';

/** 通用分区卡片：标题 + 可选右侧信息 + 内容插槽 */
@Component
export struct SectionCard {
  @Prop title: string = '';
  @Prop trailing: string = '';
  @Prop pad: number = 15;
  @Prop bordered: boolean = false;
  @BuilderParam content: () => void = this.emptyContent;

  @Builder
  emptyContent() {
  }

  build() {
    Column({ space: 0 }) {
      if (this.title.length > 0) {
        Row({ space: 8 }) {
          Text(this.title)
            .fontSize(Theme.FONT_LG)
            .fontWeight(FontWeight.Bold)
            .fontColor(Theme.TEXT)
          Blank()
          if (this.trailing.length > 0) {
            Text(this.trailing)
              .fontSize(12)
              .fontColor(Theme.TEXT3)
          }
        }
        .width('100%')
        .margin({ bottom: 10 })
      }
      this.content()
    }
    .width('100%')
    .padding(this.pad)
    .backgroundColor(Theme.CARD)
    .borderRadius(Theme.CARD_RADIUS)
    .border(this.bordered ? { width: 1, color: Theme.LINE } : { width: 0 })
    .alignItems(HorizontalAlign.Start)
  }
}
