import { Theme } from '../../ui/theme';

/** 详情页底部操作栏：验收通过/驳回、退回补充、人工派单/改派、接单、整改、撤回、重新上报 */
@Component
export struct DetailActionBar {
  @Prop canReview: boolean = false;
  @Prop canDispatch: boolean = false;
  @Prop canAccept: boolean = false;
  @Prop canRectify: boolean = false;
  @Prop canReturn: boolean = false;
  @Prop canWithdraw: boolean = false;
  /** 本人上报不能撤回时的提示（已接单/多人主单等），仅展示不阻断其他操作 */
  @Prop withdrawHint: string = '';
  @Prop canResubmit: boolean = false;
  @Prop canContinueRectify: boolean = false;
  @Prop isDispatched: boolean = false;
  @Prop busy: boolean = false;
  onReject: () => void = () => {
  };
  onPass: () => void = () => {
  };
  onDispatch: () => void = () => {
  };
  onAccept: () => void = () => {
  };
  onRectify: () => void = () => {
  };
  onReturn: () => void = () => {
  };
  onWithdraw: () => void = () => {
  };
  onResubmit: () => void = () => {
  };

  build() {
    Column({ space: 9 }) {
      if (this.withdrawHint.length > 0) {
        Text(this.withdrawHint).fontSize(12).fontColor(Theme.TEXT3).width('100%').lineHeight(18)
      }
      if (this.canReview) {
        Row({ space: 10 }) {
          Button('驳回整改').layoutWeight(1).height(46).fontSize(15).fontWeight(FontWeight.Medium)
            .fontColor(Theme.HIGH).backgroundColor(Theme.HIGH_SOFT).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
            .onClick(() => {
              this.onReject();
            })
          Button('验收通过').layoutWeight(1).height(46).fontSize(15).fontWeight(FontWeight.Bold)
            .fontColor(Theme.CARD).backgroundColor(Theme.LOW).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
            .onClick(() => {
              this.onPass();
            })
        }
        .width('100%')
      } else if (this.canResubmit) {
        Row({ space: 10 }) {
          if (this.canWithdraw) {
            Button('撤回上报').layoutWeight(1).height(46).fontSize(15).fontWeight(FontWeight.Medium)
              .fontColor(Theme.HIGH).backgroundColor(Theme.HIGH_SOFT).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
              .onClick(() => {
                this.onWithdraw();
              })
          }
          Button('重新上报（带出原文）')
            .layoutWeight(1).height(46).fontSize(15.5).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
            .backgroundColor(Theme.PRIMARY).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
            .onClick(() => {
              this.onResubmit();
            })
        }
        .width('100%')
      } else if (this.canWithdraw) {
        Button('撤回上报')
          .width('100%').height(46).fontSize(15.5).fontWeight(FontWeight.Medium).fontColor(Theme.HIGH)
          .backgroundColor(Theme.HIGH_SOFT).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
          .onClick(() => {
            this.onWithdraw();
          })
      } else if (this.canDispatch) {
        Row({ space: 10 }) {
          if (this.canReturn) {
            Button('退回补充').layoutWeight(1).height(46).fontSize(15).fontWeight(FontWeight.Medium)
              .fontColor(Theme.HIGH).backgroundColor(Theme.HIGH_SOFT).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
              .onClick(() => {
              this.onReturn();
            })
          }
          if (this.canWithdraw) {
            Button('撤回上报').layoutWeight(1).height(46).fontSize(15).fontWeight(FontWeight.Medium)
              .fontColor(Theme.HIGH).backgroundColor(Theme.HIGH_SOFT).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
              .onClick(() => {
                this.onWithdraw();
              })
          }
          Button(this.isDispatched ? '人工改派' : '人工派单')
            .layoutWeight(1).height(46).fontSize(15.5).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
            .backgroundColor(Theme.PRIMARY).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
            .onClick(() => {
              this.onDispatch();
            })
        }
        .width('100%')
      } else if (this.canAccept) {
        Button(this.busy ? '处理中…' : '接单 · 开始处理')
          .width('100%').height(46).fontSize(15.5).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
          .backgroundColor(Theme.PRIMARY).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
          .onClick(() => {
            this.onAccept();
          })
      } else if (this.canRectify) {
        if (this.canContinueRectify) {
          Button('继续上次整改（已预填说明与照片）')
            .width('100%').height(42).fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
            .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
            .onClick(() => {
              this.onRectify();
            })
        }
        Button('上传照片并提交整改')
          .width('100%').height(46).fontSize(15.5).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
          .backgroundColor(Theme.PRIMARY).borderRadius(Theme.RADIUS_SM).enabled(!this.busy)
          .onClick(() => {
            this.onRectify();
          })
      }
    }
    .width('100%').padding({ left: 16, right: 16, top: 10, bottom: 14 })
    .backgroundColor(Theme.CARD).border({ width: { top: 1 }, color: Theme.LINE })
    .shadow({ radius: 20, color: Theme.SHADOW_STRONG, offsetY: -3 })
  }
}
