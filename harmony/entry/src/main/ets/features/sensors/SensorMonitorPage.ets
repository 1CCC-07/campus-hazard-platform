import { common } from '@kit.AbilityKit';
import { ReportDraft, SensorEvent, SensorRule, UserInfo, emptyUser } from '../../domain/models';
import { SENSOR_RULES } from '../../domain/sensorRules';
import { Theme } from '../../ui/theme';
import { showToast } from '../../ui/AppToast';
import { EmptyView } from '../../ui/EmptyView';
import { SensorHub } from '../../system/sensors/SensorHub';

/** 自动监测：设备能力、实时读数、阈值、开关、事件列表、转为上报 */
@Component
export struct SensorMonitorPage {
  @Prop user: UserInfo = emptyUser();
  onBack: () => void = () => {
  };
  onOpenReport: (draft: ReportDraft) => void = () => {
  };

  @State running: boolean = false;
  @State tick: number = 0;
  @State available: string[] = [];
  @State values: Record<string, number> = {};
  @State events: SensorEvent[] = [];
  private hub: SensorHub = new SensorHub();

  aboutToAppear(): void {
    this.hub.probe().then((names: string[]) => {
      this.available = names;
      this.tick = this.tick + 1;
    });
  }

  aboutToDisappear(): void {
    this.hub.stop();
    this.running = false;
  }

  private ctx(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private toggleRunning(next: boolean): void {
    if (next) {
      SensorHub.requestAccelerometer(this.ctx()).then((granted: boolean) => {
        if (!granted) {
          showToast(this.getUIContext(), '未获得加速度权限，该项监测已停用');
        }
        this.startHub();
      });
    } else {
      this.hub.stop();
      this.running = false;
    }
  }

  private startHub(): void {
    this.hub.start(
      (e: SensorEvent) => {
        this.events = this.hub.events.slice();
        this.tick = this.tick + 1;
      },
      (type: string, value: number) => {
        this.values = this.hub.snapshot();
        this.tick = this.tick + 1;
      }
    ).then(() => {
      this.available = this.hub.available.slice();
      this.values = this.hub.snapshot();
      this.running = true;
      if (this.available.length === 0) {
        showToast(this.getUIContext(), '当前设备不支持传感器监测');
      }
    });
  }

  private supportedCount(): number {
    let n: number = 0;
    for (let i = 0; i < SENSOR_RULES.length; i++) {
      if (this.available.indexOf(SENSOR_RULES[i].sensor) >= 0) {
        n = n + 1;
      }
    }
    return n;
  }

  private readingText(rule: SensorRule): string {
    const v: number | undefined = this.values[rule.type];
    if (v === undefined) {
      return '—';
    }
    return v.toFixed(1) + ' ' + rule.unit;
  }

  private thresholdText(rule: SensorRule): string {
    return (rule.above ? '> ' : '< ') + rule.threshold.toString() + ' ' + rule.unit;
  }

  @Builder
  header() {
    Row() {
      SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回')
        .onClick(() => {
          this.onBack();
        })
      Text('自动监测').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      Text('').width(40)
    }
    .width('100%').height(48).padding({ left: 8, right: 8 })
  }

  @Builder
  introCard() {
    Column({ space: 8 }) {
      Row() {
        Column({ space: 3 }) {
          Text('原生传感器实时预警').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
          Text('仅在本机处理，不上传任何传感器原始数据')
            .fontSize(12).fontColor(Theme.TEXT3)
        }
        .alignItems(HorizontalAlign.Start).layoutWeight(1)
        Toggle({ type: ToggleType.Switch, isOn: this.running })
          .onChange((isOn: boolean) => {
            this.toggleRunning(isOn);
          })
      }
      .width('100%')
      Divider().color(Theme.LINE)
      Row() {
        Text(this.running ? '正在监测' : '监测已关闭').fontSize(14).fontWeight(FontWeight.Medium)
          .fontColor(this.running ? Theme.LOW : Theme.TEXT2)
        Blank()
        Text('可用传感器 ' + this.supportedCount().toString() + ' / ' + SENSOR_RULES.length.toString())
          .fontSize(13).fontColor(Theme.PRIMARY)
      }.width('100%')
    }
    .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS).alignItems(HorizontalAlign.Start)
  }

  @Builder
  ruleRow(rule: SensorRule) {
    Column({ space: 4 }) {
      Row() {
        Text(rule.title).fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
        Blank()
        Text(this.readingText(rule)).fontSize(14).fontWeight(FontWeight.Bold).fontColor(Theme.PRIMARY)
      }
      .width('100%')
      Row() {
        Text('触发阈值 ' + this.thresholdText(rule)).fontSize(11.5).fontColor(Theme.TEXT3)
        Blank()
        Text(this.available.indexOf(rule.sensor) >= 0 ? '已就绪' : '不支持/未启用')
          .fontSize(11.5).fontColor(this.available.indexOf(rule.sensor) >= 0 ? Theme.LOW : Theme.TEXT3)
      }
      .width('100%')
    }
    .width('100%').padding({ top: 8, bottom: 8 }).border({ width: { bottom: 1 }, color: Theme.LINE })
  }

  @Builder
  eventRow(e: SensorEvent) {
    Column({ space: 3 }) {
      Row() {
        Text(e.title).fontSize(13.5).fontWeight(FontWeight.Medium).fontColor(Theme.HIGH)
        Blank()
        Text(e.value.toString() + ' ' + e.unit).fontSize(12).fontColor(Theme.TEXT3)
      }
      .width('100%')
      Text(e.description).fontSize(12).fontColor(Theme.TEXT2).lineHeight(18).width('100%')
      Row() {
        Text(e.at).fontSize(11).fontColor(Theme.TEXT3)
        Blank()
        Text('转为上报 ›').fontSize(12).fontColor(Theme.PRIMARY)
          .onClick(() => {
            this.onOpenReport(this.hub.toDraft(e));
          })
      }
      .width('100%')
    }
    .width('100%').padding({ top: 12, bottom: 12 }).border({ width: { top: 1 }, color: Theme.LINE })
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    Column() {
      this.header()
      Scroll() {
        Column({ space: 12 }) {
          this.introCard()
          Column() {
            Text('监测项与阈值').fontSize(14).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
              .width('100%').margin({ bottom: 4 })
            ForEach(SENSOR_RULES, (rule: SensorRule) => {
              this.ruleRow(rule)
            }, (rule: SensorRule) => rule.type)
          }
          .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
          .alignItems(HorizontalAlign.Start)

          Column() {
            Row() {
              Text('监测事件').fontSize(14).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
              Blank()
              Text('最多保留 20 条').fontSize(11.5).fontColor(Theme.TEXT3)
            }
            .width('100%').margin({ bottom: 8 })
            if (this.events.length === 0) {
              EmptyView({ icon: '◎', title: '暂无监测事件', desc: '开启监测后，读数超过阈值会在这里生成事件' })
            } else {
              ForEach(this.events, (e: SensorEvent) => {
                this.eventRow(e)
              }, (e: SensorEvent) => e.id.toString())
            }
          }
          .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
          .alignItems(HorizontalAlign.Start)
        }
        .width('100%').padding({ left: 16, right: 16, top: 4, bottom: 20 })
      }
      .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
