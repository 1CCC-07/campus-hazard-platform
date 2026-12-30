import { UIContext } from '@kit.ArkUI';

/** 显示 Toast（内部 try/catch，失败不影响主流程） */
export function showToast(ui: UIContext, message: string): void {
  try {
    ui.getPromptAction().showToast({
      message: message, duration: 2200, backgroundColor: $r('app.color.text'), textColor: $r('app.color.card')
    });
  } catch (err) {
  }
}

/** 兜底组件：挂载即显示一次 Toast（用于无 UIContext 的场景） */
@Component
export struct AppToast {
  @Prop message: string = '';

  aboutToAppear(): void {
    if (this.message.length > 0) {
      showToast(this.getUIContext(), this.message);
    }
  }

  build() {
    Column()
      .width(0)
      .height(0)
  }
}
