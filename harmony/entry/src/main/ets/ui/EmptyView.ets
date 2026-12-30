import { Theme } from './theme';

/** 空状态 / 错误状态占位组件；actionText 非空时显示操作按钮 */
@Component
export struct EmptyView {
  @Prop icon: string = '◇';
  @Prop title: string = '暂无数据';
  @Prop desc: string = '';
  @Prop actionText: string = '';
  onAction: () => void = () => {
  };

  build() {
    Column({ space: 8 }) {
      if (this.icon === '!') {
        SymbolGlyph($r('sys.symbol.exclamationmark_triangle')).fontSize(24).fontColor([Theme.HIGH])
      }
      Text(this.title)
        .fontSize(16)
        .fontWeight(FontWeight.Medium)
        .fontColor(Theme.TEXT)
        .margin({ top: 6 })
      if (this.desc.length > 0) {
        Text(this.desc)
          .fontSize(13)
          .fontColor(Theme.TEXT3)
          .lineHeight(20)
          .textAlign(TextAlign.Center)
          .width('82%')
      }
      if (this.actionText.length > 0) {
        Button(this.actionText)
          .fontSize(15).fontWeight(FontWeight.Medium)
          .fontColor(Theme.CARD).backgroundColor(Theme.PRIMARY)
          .borderRadius(Theme.RADIUS_SM).height(44)
          .padding({ left: 22, right: 22 })
          .margin({ top: 10 })
          .onClick(() => {
            this.onAction();
          })
      }
    }
    .width('100%')
    .padding({ top: 24, bottom: 24, left: 16, right: 16 })
    .justifyContent(FlexAlign.Center)
  }
}
