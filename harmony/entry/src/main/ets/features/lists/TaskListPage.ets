import { Hazard, UserInfo, emptyUser } from '../../domain/models';
import { accountRoleLabel } from '../../domain/dictionary';
import { Theme } from '../../ui/theme';
import { getRepository } from '../../data/repository';
import { HazardQuery } from '../../data/HazardRepository';
import { HazardCard } from '../../ui/HazardCard';
import { EmptyView } from '../../ui/EmptyView';
import { TabBar } from '../../ui/TabBar';
import { TASK_TABS, TaskTab, matchesTaskTab, resolveOpenId, taskTabOf } from './ListDefs';

/** 我的任务：按状态分栏展示指派给当前用户的隐患 */
@Component
export struct TaskListPage {
  @Prop user: UserInfo = emptyUser();
  @Prop unread: number = 0;
  /** 外壳通知快照派生的未读事件 id，避免列表与总角标各拉一次产生不一致 */
  @Prop unreadHazardIds: number[] = [];
  @Prop initialTab: string = 'dispatched';
  onTab: (tab: string) => void = () => {
  };
  onTaskTabChange: (tab: string) => void = () => {
  };
  onOpenDetail: (id: number) => void = () => {
  };
  /** 手动刷新列表时同时让外壳重取通知/角标 */
  onRefreshInbox: () => void = () => {
  };

  @State hazards: Hazard[] = [];
  @State loading: boolean = true;
  @State errorMsg: string = '';
  @State taskTab: string = 'dispatched';
  private requestVersion: number = 0;

  aboutToAppear(): void {
    if (this.initialTab.length > 0) {
      this.taskTab = this.initialTab;
    }
    this.load();
  }

  aboutToDisappear(): void {
    // 页面离开/账号切换后，旧列表响应不得再写入界面
    this.requestVersion++;
  }

  private load(): void {
    const version: number = ++this.requestVersion;
    this.loading = true;
    this.errorMsg = '';
    const query: HazardQuery = new HazardQuery(this.user.id, 0, this.user.id, false);
    getRepository().listHazards(query).then((data) => {
      if (version !== this.requestVersion) {
        return;
      }
      this.hazards = data.list;
      this.loading = false;
    }).catch((err: Error) => {
      if (version !== this.requestVersion) {
        return;
      }
      this.errorMsg = err.message;
      this.loading = false;
    });
  }

  private refreshAll(): void {
    this.load();
    this.onRefreshInbox();
  }

  private isUnread(hazardId: number): boolean {
    return this.unreadHazardIds.indexOf(hazardId) >= 0;
  }

  private countOf(key: string): number {
    return this.hazards.filter((h: Hazard) => matchesTaskTab(h, key)).length;
  }

  private filtered(): Hazard[] {
    return this.hazards.filter((h: Hazard) => matchesTaskTab(h, this.taskTab));
  }

  @Builder
  header() {
    Column() {
      Row() {
        Column({ space: 1 }) {
          Text('处置任务').fontSize(22).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
          Text(this.user.name + ' · ' + accountRoleLabel(this.user) +
            (this.user.dept.length > 0 ? ' · ' + this.user.dept : ''))
            .fontSize(13).fontColor(Theme.TEXT3).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        }
        .alignItems(HorizontalAlign.Start).layoutWeight(1)
        SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('刷新')
          .onClick(() => {
            this.refreshAll();
          })
      }
      .width('100%').constraintSize({ minHeight: 60 }).padding({ left: 16, right: 8, top: 8, bottom: 8 })
      this.statusTabs()
    }
    .width('100%')
    .backgroundColor(Theme.CARD)
    .shadow({ radius: 10, color: Theme.SHADOW_CARD, offsetY: 2 })
    .zIndex(2)
  }

  @Builder
  statusTabs() {
    Row() {
      ForEach(TASK_TABS, (t: TaskTab) => {
        Column({ space: 4 }) {
          Text(this.loading || this.errorMsg.length > 0 ? '–' : this.countOf(t.key).toString())
            .fontSize(25).fontWeight(FontWeight.Medium).fontColor(this.taskTab === t.key ? Theme.PRIMARY : Theme.TEXT)
          Text(t.label).fontSize(14).maxLines(1).minFontSize(11).maxFontSize(14)
            .fontWeight(this.taskTab === t.key ? FontWeight.Bold : FontWeight.Regular)
            .fontColor(this.taskTab === t.key ? Theme.PRIMARY : Theme.TEXT2)
        }
        .layoutWeight(1).height(74).justifyContent(FlexAlign.Center)
        .border({ width: { bottom: 2 }, color: this.taskTab === t.key ? Theme.PRIMARY : Color.Transparent })
        .onClick(() => {
          this.taskTab = t.key;
          this.onTaskTabChange(t.key);
        })
      }, (t: TaskTab) => t.key + ':' + this.countOf(t.key).toString() + ':' + this.taskTab + ':' +
        (this.loading ? '1' : '0') + ':' + (this.errorMsg.length > 0 ? '1' : '0'))
    }
    .width('100%').backgroundColor(Theme.CARD)
  }

  @Builder
  listBlock() {
    if (this.loading) {
      Column({ space: 10 }) {
        LoadingProgress().width(32).height(32).color(Theme.PRIMARY)
        Text('正在加载任务…').fontSize(13).fontColor(Theme.TEXT3)
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else if (this.errorMsg.length > 0) {
      Column() {
        EmptyView({
          icon: '!', title: '加载失败', desc: this.errorMsg, actionText: '重新加载',
          onAction: () => {
            this.refreshAll();
          }
        })
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else if (this.filtered().length === 0) {
      Column() {
        EmptyView({
          icon: '◇', title: taskTabOf(this.taskTab).emptyTitle, desc: taskTabOf(this.taskTab).emptyDesc
        })
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else {
      Scroll() {
        Column() {
          ForEach(this.filtered(), (h: Hazard) => {
            HazardCard({
              hazard: h,
              unread: this.isUnread(h.id),
              onCardClick: () => {
                this.onOpenDetail(resolveOpenId(h));
              }
            })
          }, (h: Hazard) => h.id.toString() + '_' + h.status + '_' + h.report_count.toString() + '_' +
            (h.rectify_rejected === true ? '1' : '0') + '_' + (this.isUnread(h.id) ? '1' : '0'))
        }
        .width('100%').padding({ left: 16, right: 16, top: 10, bottom: 16 }).backgroundColor(Theme.BG)
      }
      .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
    }
  }

  build() {
    Column() {
      this.header()
      this.listBlock()
      TabBar({
        role: this.user.role, current: 'tasks', unread: this.unread,
        onSelect: (tab: string) => {
          this.onTab(tab);
        }
      })
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
