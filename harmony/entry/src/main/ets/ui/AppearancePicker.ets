import { applyAppearance, APPEARANCE_KEY } from '../app/Appearance';
import { Theme } from './theme';

@Component
export struct AppearancePicker {
  @StorageProp(APPEARANCE_KEY) mode: string = 'system';

  @Builder
  option(key: string, label: string) {
    Text(label).fontSize(14).fontWeight(this.mode === key ? FontWeight.Medium : FontWeight.Regular)
      .fontColor(this.mode === key ? Theme.PRIMARY : Theme.TEXT2)
      .backgroundColor(this.mode === key ? Theme.CARD : Color.Transparent)
      .borderRadius(9).height(40).layoutWeight(1).textAlign(TextAlign.Center)
      .accessibilityText(label + (this.mode === key ? '，已选中' : ''))
      .onClick(() => {
        const host = this.getUIContext().getHostContext();
        if (host && this.mode !== key) {
          applyAppearance(host, key);
        }
      })
  }

  build() {
    Row() {
      this.option('system', '跟随系统')
      this.option('light', '浅色')
      this.option('dark', '深色')
    }.width('100%').padding(4).backgroundColor(Theme.FILL).borderRadius(12)
  }
}
