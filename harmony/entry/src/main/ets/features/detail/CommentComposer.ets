import { Theme } from '../../ui/theme';

/** 补充说明输入卡：输入框 + 发送 */
@Component
export struct CommentComposer {
  @Prop busy: boolean = false;
  onSend: (content: string) => void = () => {
  };

  @State text: string = '';

  build() {
    Column({ space: 8 }) {
      Row() {
        Text('补充说明').fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        Text(this.text.length.toString() + '/200').fontSize(13).fontColor(Theme.TEXT3)
      }.width('100%')
      Row({ space: 8 }) {
        TextInput({ placeholder: '补充现场最新情况或处置说明…', text: this.text }).caretColor(Theme.PRIMARY)
          .maxLength(200).fontSize(15).placeholderColor(Theme.TEXT3).height(44).backgroundColor(Theme.FILL)
          .fontColor(Theme.TEXT).borderRadius(Theme.RADIUS_SM).border({ width: 1, color: Theme.LINE }).layoutWeight(1)
          .onChange((value: string) => {
            this.text = value;
          })
        Button('发送').height(42).fontSize(14).fontColor(Theme.CARD).backgroundColor(Theme.PRIMARY)
          .borderRadius(11).enabled(!this.busy)
          .onClick(() => {
            const content: string = this.text.trim();
            if (content.length > 0) {
              this.onSend(content);
              this.text = '';
            }
          })
      }
      .width('100%')
    }
    .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS).alignItems(HorizontalAlign.Start)
  }
}
