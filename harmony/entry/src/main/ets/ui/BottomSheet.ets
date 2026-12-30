import { Theme } from './theme';

/** 底部弹层：标题 / 说明 / 内容插槽 / 主次按钮 */
@Component
export struct BottomSheet {
  @Prop title: string = '';
  @Prop desc: string = '';
  @Prop primaryText: string = '确认';
  @Prop secondaryText: string = '取消';
  @Prop primaryDanger: boolean = false;
  @Prop busy: boolean = false;
  @BuilderParam content: () => void = this.emptyContent;
  onPrimary: () => void = () => {
  };
  onCancel: () => void = () => {
  };

  @Builder
  emptyContent() {
  }

  build() {
    Stack({ alignContent: Alignment.Bottom }) {
      Column()
        .width('100%')
        .height('100%')
        .backgroundColor($r('app.color.scrim'))
        .onClick(() => {
          this.onCancel();
        })

      Scroll() {
        Column({ space: 10 }) {
        Text(this.title)
          .fontSize(17)
          .fontWeight(FontWeight.Bold)
          .fontColor(Theme.TEXT)
        if (this.desc.length > 0) {
          Text(this.desc)
            .fontSize(12.5)
            .fontColor(Theme.TEXT3)
            .width('100%')
        }
        this.content()
        Row({ space: 10 }) {
          Button(this.secondaryText)
            .layoutWeight(1)
            .height(44)
            .fontSize(15)
            .fontColor(Theme.TEXT2)
            .backgroundColor(Theme.FILL)
            .borderRadius(Theme.RADIUS_SM)
            .onClick(() => {
              this.onCancel();
            })
          Button(this.primaryText)
            .layoutWeight(1)
            .height(44)
            .fontSize(15)
            .fontWeight(FontWeight.Bold)
            .fontColor(Theme.CARD)
            .backgroundColor(this.primaryDanger ? Theme.HIGH : Theme.PRIMARY)
            .borderRadius(Theme.RADIUS_SM)
            .enabled(!this.busy)
            .onClick(() => {
              this.onPrimary();
            })
        }
        .width('100%')
        .margin({ top: 2 })
      }
      .width('100%')
      .padding({ left: 16, right: 16, top: 18, bottom: 22 })
      .backgroundColor(Theme.CARD)
      .alignItems(HorizontalAlign.Start)
      }.width('100%').constraintSize({ maxHeight: '92%' }).scrollBar(BarState.Auto)
        .borderRadius({ topLeft: 14, topRight: 14 }).clip(true).backgroundColor(Theme.CARD)
    }
    .width('100%')
    .height('100%')
  }
}
