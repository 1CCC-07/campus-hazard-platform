import { CreateHazardResult, Hazard, UserInfo, emptyAi, emptyCreateResult, emptyUser, tempGuideOf } from '../../domain/models';
import { categoryLabel } from '../../domain/dictionary';
import { Theme } from '../../ui/theme';
import { formatTime } from '../../ui/format';
import { getRepository } from '../../data/repository';
import { AiCard } from '../../ui/AiCard';
import { SeverityTag } from '../../ui/SeverityTag';
import { StatusTag } from '../../ui/StatusTag';
import { ReporterSummary } from '../detail/ReporterDetail';

/** 上报结果页：上报人只看提交回执与安全提示；其余角色保留原有决策卡。 */
@Component
export struct ResultPage {
  @Prop result: CreateHazardResult = emptyCreateResult();
  @Prop user: UserInfo = emptyUser();
  onBack: () => void = () => {
  };
  onOpenDetail: (id: number) => void = () => {
  };
  onAgain: () => void = () => {
  };

  @State mainHazard: Hazard | null = null;
  @State mainLoading: boolean = false;
  @State mainError: string = '';

  aboutToAppear(): void {
    const dup: number | null = this.result.duplicate_of;
    if (this.user.role !== 'reporter' && dup !== null) {
      this.loadMain(dup);
    }
  }

  private loadMain(mainId: number): void {
    this.mainLoading = true;
    this.mainError = '';
    getRepository().getDetail(this.user.id, mainId).then((data) => {
      this.mainHazard = data.hazard;
      this.mainLoading = false;
    }).catch((err: Error) => {
      this.mainError = err.message;
      this.mainLoading = false;
    });
  }

  private isMerged(): boolean {
    return this.result.duplicate_of !== null;
  }

  private isDispatched(): boolean {
    return this.result.hazard.assignee_name !== null && this.result.hazard.assignee_name !== undefined;
  }

  private reportCount(): number {
    return this.mainHazard !== null ? this.mainHazard.report_count : this.result.hazard.report_count;
  }

  private mainCode(): string {
    if (this.mainHazard !== null) {
      return this.mainHazard.code;
    }
    if (this.result.duplicate_of !== null) {
      return '#' + this.result.duplicate_of.toString();
    }
    return '—';
  }

  private targetId(): number {
    return this.result.duplicate_of !== null ? this.result.duplicate_of : this.result.hazard.id;
  }

  @Builder
  header() {
    Row() {
      SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回')
        .onClick(() => {
          this.onBack();
        })
      Text('上报结果').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      Text('').width(40)
    }
    .width('100%').height(48).padding({ left: 8, right: 8 })
  }

  @Builder
  reporterReceipt() {
    Row({ space: 10 }) {
      SymbolGlyph($r('sys.symbol.checkmark_circle')).fontSize(24).fontColor([Theme.LOW])
      Text(this.isMerged() ? '上报成功，已合并到已有事件' : '上报成功')
        .fontSize(18).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).layoutWeight(1)
    }.width('100%').padding({ top: 12, bottom: 6 })
    ReporterSummary({
      hazard: this.result.hazard, userId: this.user.id,
      guide: tempGuideOf(this.result.ai_result ?? emptyAi())
    })
  }

  @Builder
  mergedBanner() {
    Row({ space: 12 }) {
      Column({ space: 6 }) {
        Text('已合并到已有事件').fontSize(18).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text('共 ' + this.reportCount().toString() + ' 人上报').fontSize(14).fontColor(Theme.TEXT2)
        Text('主事件 ' + this.mainCode()).fontSize(14).fontColor(Theme.PRIMARY)
      }.alignItems(HorizontalAlign.Start).layoutWeight(1)
      SymbolGlyph($r('sys.symbol.chevron_right')).fontSize(16).fontColor([Theme.TEXT3])
    }.width('100%').padding({ top: 12, bottom: 12 })
    .onClick(() => {
      this.onOpenDetail(this.targetId());
    })
  }

  @Builder
  successBanner() {
    Row({ space: 12 }) {
      SymbolGlyph($r('sys.symbol.checkmark_circle')).fontSize(24).fontColor([Theme.LOW])
      Column({ space: 6 }) {
        Text('上报成功').fontSize(18).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        if (this.isDispatched()) {
          Text('已派给 ' + (this.result.hazard.department ?? '') + ' · ' + (this.result.hazard.assignee_name ?? ''))
            .fontSize(15).fontColor(Theme.TEXT2)
          Text('时限 ' + this.result.hazard.deadline_hours.toString() + ' 小时 · 截止 ' +
            formatTime(this.result.hazard.deadline_at)).fontSize(13).fontColor(Theme.TEXT3)
        } else {
          Text('等待管理员派单').fontSize(14).fontColor(Theme.TEXT2)
        }
      }.alignItems(HorizontalAlign.Start).layoutWeight(1)
    }.width('100%').alignItems(VerticalAlign.Top).padding({ top: 12, bottom: 12 })
  }

  @Builder
  eventCard() {
    Column({ space: 8 }) {
      Row() {
        Text(this.result.hazard.code).fontSize(13).fontColor(Theme.TEXT3).layoutWeight(1)
        Blank()
        Text(formatTime(this.result.hazard.created_at)).fontSize(11.5).fontColor(Theme.TEXT3)
      }
      .width('100%')
      Row({ space: 6 }) {
        SeverityTag({ severity: this.result.hazard.severity })
        Text(categoryLabel(this.result.hazard.category)).fontSize(11).fontWeight(FontWeight.Medium)
          .fontColor(Theme.TEXT2).backgroundColor(Theme.GRAY_SOFT)
          .padding({ left: 8, right: 8, top: 4, bottom: 4 }).borderRadius(6)
        StatusTag({ status: this.result.hazard.status })
      }
      .width('100%')
      Text(this.result.hazard.title).fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).width('100%')
      Text(this.result.hazard.description).fontSize(13.5).fontColor(Theme.TEXT2).lineHeight(20).width('100%')
      Row({ space: 6 }) {
        Text('位置').fontSize(12).fontColor(Theme.TEXT3)
        Text(this.result.hazard.building_name +
          (this.result.hazard.location_detail.length > 0 ? ' · ' + this.result.hazard.location_detail : ''))
          .fontSize(12.5).fontColor(Theme.TEXT2).layoutWeight(1)
      }
      .width('100%').margin({ top: 2 })
    }
    .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    Column() {
      this.header()
      Scroll() {
        Column({ space: 12 }) {
          if (this.user.role === 'reporter') {
            this.reporterReceipt()
          } else if (this.isMerged()) {
            this.mergedBanner()
            if (this.mainLoading) {
              Row({ space: 8 }) {
                LoadingProgress().width(16).height(16).color(Theme.PRIMARY)
                Text('正在加载主事件信息…').fontSize(12).fontColor(Theme.TEXT3)
              }
              .width('100%').padding({ left: 4 })
            } else if (this.mainError.length > 0) {
              Row({ space: 8 }) {
                Text('主事件信息加载失败，不影响合并结果').fontSize(12).fontColor(Theme.TEXT3)
                Text('点击重试').fontSize(12).fontColor(Theme.PRIMARY)
                  .onClick(() => {
                    if (this.result.duplicate_of !== null) {
                      this.loadMain(this.result.duplicate_of);
                    }
                  })
              }
              .width('100%').padding({ left: 4 })
            }
          } else {
            this.successBanner()
          }
          if (this.user.role !== 'reporter') {
            this.eventCard()
            AiCard({
              ai: this.result.ai_result !== null ? this.result.ai_result : emptyAi(),
              hazard: this.result.hazard,
              ruleText: this.result.dispatch.rule_matched,
              showTempGuide: true
            })
          }
          Button(this.isMerged() ? '查看主事件 ›' : '查看事件详情 ›')
            .width('100%').height(48).fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
            .backgroundColor(Theme.PRIMARY).borderRadius(13)
            .onClick(() => {
              this.onOpenDetail(this.targetId());
            })
          Button('继续上报其他隐患')
            .width('100%').height(46).fontSize(15).fontColor(Theme.PRIMARY)
            .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(13)
            .onClick(() => {
              this.onAgain();
            })
        }
        .width('100%').padding({ left: 16, right: 16, top: 4, bottom: 24 })
      }
      .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
