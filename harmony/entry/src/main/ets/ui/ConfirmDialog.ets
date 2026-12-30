import { Theme } from './theme';

/** 确认对话框遮罩：标题 / 内容 / 主次按钮 / 取消 */
@Component
export struct ConfirmDialog {
  @Prop title: string = '提示';
  @Prop content: string = '';
  @Prop primaryText: string = '确认';
  @Prop secondaryText: string = '';
  @Prop primaryDanger: boolean = false;
  onPrimary: () => void = () => {
  };
  onSecondary: () => void = () => {
  };
  onCancel: () => void = () => {
  };

  build() {
    Stack() {
      Column()
        .width('100%')
        .height('100%')
        .backgroundColor($r('app.color.scrim'))
        .onClick(() => {
          this.onCancel();
        })

      Column({ space: 10 }) {
        Text(this.title)
          .fontSize(17)
          .fontWeight(FontWeight.Bold)
          .fontColor(Theme.TEXT)
        Scroll() {
          Text(this.content).fontSize(15).fontColor(Theme.TEXT2).lineHeight(23).width('100%')
        }.width('100%').constraintSize({ maxHeight: '45%' }).scrollBar(BarState.Auto)
        Row({ space: 10 }) {
          if (this.secondaryText.length > 0) {
            Button(this.secondaryText)
              .layoutWeight(1)
              .height(44)
              .fontSize(15)
              .fontColor(Theme.TEXT2)
              .backgroundColor(Theme.FILL)
              .borderRadius(Theme.RADIUS_SM)
              .onClick(() => {
                this.onSecondary();
              })
          }
          Button(this.primaryText)
            .layoutWeight(1)
            .height(44)
            .fontSize(15)
            .fontWeight(FontWeight.Bold)
            .fontColor(Theme.CARD)
            .backgroundColor(this.primaryDanger ? Theme.HIGH : Theme.PRIMARY)
            .borderRadius(Theme.RADIUS_SM)
            .onClick(() => {
              this.onPrimary();
            })
        }
        .width('100%')
        .margin({ top: 6 })
      }
      .width('84%')
      .padding(18)
      .backgroundColor(Theme.CARD)
      .borderRadius(16)
      .alignItems(HorizontalAlign.Start)
    }
    .width('100%')
    .height('100%')
  }
}
