import { RiskAlert, RiskAlertData, RiskPushResult, UserInfo, emptyUser } from '../../domain/models';
import { Theme } from '../../ui/theme';
import { showToast } from '../../ui/AppToast';
import { AdminApi } from '../../data/AdminApi';

/** 潜在危险预警：规则预测（超期/迫近时限/高危未闭环/待派单积压/同类复发/上升趋势） */
@Component
export struct RiskAlertPage {
  @Prop user: UserInfo = emptyUser();
  onBack: () => void = () => {
  };
  onOpenHazard: (id: number) => void = () => {
  };
  @State alerts: RiskAlert[] = [];
  @State total: number = 0;
  @State loading: boolean = true;
  @State errorMsg: string = '';
  @State pushing: boolean = false;

  aboutToAppear(): void {
    this.load();
  }

  private push(): void {
    if (this.pushing) {
      return;
    }
    this.pushing = true;
    AdminApi.riskAlertsNotify(this.user.id).then((res: RiskPushResult) => {
      this.pushing = false;
      if (res.alerts === 0) {
        showToast(this.getUIContext(), '暂无可推送的高/中风险预警');
      } else {
        showToast(this.getUIContext(), '已推送给 ' + res.recipients.toString() + ' 位主管');
      }
    }).catch((err: Error) => {
      this.pushing = false;
      showToast(this.getUIContext(), err.message);
    });
  }

  private load(): void {
    this.loading = true;
    this.errorMsg = '';
    AdminApi.riskAlerts(this.user.id).then((data: RiskAlertData) => {
      this.alerts = data.alerts;
      this.total = data.total;
      this.loading = false;
    }).catch((err: Error) => {
      this.errorMsg = err.message;
      this.loading = false;
    });
  }

  private levelColor(level: string): Resource {
    if (level === 'high') {
      return Theme.HIGH;
    }
    if (level === 'medium') {
      return Theme.MEDIUM;
    }
    return Theme.TEXT2;
  }

  private levelLabel(level: string): string {
    if (level === 'high') {
      return '高风险';
    }
    if (level === 'medium') {
      return '中风险';
    }
    return '关注';
  }

  @Builder
  alertCard(a: RiskAlert) {
    Column({ space: 8 }) {
      Row({ space: 8 }) {
        Text(this.levelLabel(a.level)).fontSize(13).fontWeight(FontWeight.Medium).fontColor(this.levelColor(a.level))
        Text(a.title).fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).layoutWeight(1)
        if (a.hazard_ids.length > 0) {
          SymbolGlyph($r('sys.symbol.chevron_right')).fontSize(16).fontColor([Theme.PRIMARY])
        }
      }
      .width('100%')
      Text(a.detail).fontSize(15).fontColor(Theme.TEXT2).lineHeight(22).width('100%')
      Divider().color(Theme.LINE).margin({ top: 4, bottom: 4 })
      Row({ space: 6 }) {
        Text('建议').fontSize(11).fontColor(Theme.PRIMARY).backgroundColor(Theme.PRIMARY_SOFT)
          .padding({ left: 6, right: 6, top: 2, bottom: 2 }).borderRadius(6)
        Text(a.suggestion).fontSize(12).fontColor(Theme.TEXT3).layoutWeight(1)
      }
      .width('100%').alignItems(VerticalAlign.Top)
    }
    .width('100%').padding(16).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .alignItems(HorizontalAlign.Start)
    .onClick(() => {
      if (a.hazard_ids.length > 0) {
        this.onOpenHazard(a.hazard_ids[0]);
      }
    })
  }

  build() {
    Column() {
      Row({ space: 8 }) {
        SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回').onClick(() => {
          this.onBack();
        })
        Text('潜在危险预警').fontSize(18).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        if (this.total > 0) {
          Text(this.total.toString()).fontSize(11).fontColor(Theme.CARD).backgroundColor(Theme.HIGH)
            .padding({ left: 7, right: 7, top: 1, bottom: 1 }).borderRadius(9)
        }
        Blank()
        SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('刷新')
          .onClick(() => {
            this.load();
          })
      }
      .width('100%').height(52).padding({ left: 8, right: 10 })

      if (this.loading) {
        Column({ space: 10 }) {
          LoadingProgress().width(30).height(30).color(Theme.PRIMARY)
          Text('正在分析潜在风险…').fontSize(13).fontColor(Theme.TEXT3)
        }
        .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
      } else if (this.errorMsg.length > 0) {
        Text(this.errorMsg).fontSize(13).fontColor(Theme.HIGH).margin({ top: 16 })
      } else if (this.alerts.length === 0) {
        Column({ space: 8 }) {
          SymbolGlyph($r('sys.symbol.checkmark_circle')).fontSize(34).fontColor([Theme.LOW])
          Text('暂无明显潜在危险预警').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT2)
          Text('系统会持续监测超期、迫近时限、高危未闭环与同类复发等情况').fontSize(12).fontColor(Theme.TEXT3)
        }
        .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center).padding({ left: 30, right: 30 })
      } else {
        Scroll() {
          Column({ space: 10 }) {
            Button(this.pushing ? '推送中…' : '推送高风险预警到主管消息中心')
              .width('100%').height(40).borderRadius(10).fontSize(13)
              .backgroundColor(Theme.PRIMARY_SOFT).fontColor(Theme.PRIMARY).enabled(!this.pushing)
              .onClick(() => {
                this.push();
              })
            ForEach(this.alerts, (a: RiskAlert) => {
              this.alertCard(a)
            }, (a: RiskAlert, idx: number) => a.kind + idx.toString() + a.title)
            Text('以上预警由规则引擎基于历史数据生成，仅供参考，请以现场核实为准。')
              .fontSize(11).fontColor(Theme.TEXT3).margin({ top: 4 })
          }
          .width('100%').padding({ left: 14, right: 14, top: 10, bottom: 20 })
        }
        .layoutWeight(1).width('100%').scrollBar(BarState.Off).align(Alignment.Top)
      }
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
