import { Hazard, UserInfo, emptyUser } from '../../domain/models';
import { accountRoleLabel } from '../../domain/dictionary';
import { Theme } from '../../ui/theme';
import { getRepository } from '../../data/repository';
import { HazardQuery } from '../../data/HazardRepository';
import { HazardListPanel, FilterChip } from '../../ui/HazardListPanel';
import { TabBar } from '../../ui/TabBar';
import {
  ListFilter, countOf, filterOf, myReportsEmptyDesc, myReportsEmptyTitle, myReportFilters, resolveOpenId
} from './ListDefs';

/** 我的上报（管理角色可在本人上报/全部事件间切换）：分栏计数 + 合并卡片跳主事件 */
@Component
export struct MyReportsPage {
  @Prop user: UserInfo = emptyUser();
  @Prop unread: number = 0;
  /** 外壳通知快照派生的未读事件 id，避免列表与总角标各拉一次产生不一致 */
  @Prop unreadHazardIds: number[] = [];
  @Prop initialFilter: string = 'all';
  onOpenRisk: () => void = () => {};
  onTab: (tab: string) => void = () => {
  };
  onFilterChange: (filter: string) => void = () => {
  };
  onOpenDetail: (id: number) => void = () => {
  };
  onResubmit: (id: number) => void = () => {
  };
  /** 手动刷新列表时同时让外壳重取通知/角标 */
  onRefreshInbox: () => void = () => {
  };

  @State hazards: Hazard[] = [];
  @State loading: boolean = true;
  @State errorMsg: string = '';
  @State filter: string = 'all';
  /** all=事件工作台（管理角色全部事件）；mine=仅本人上报（含助手创建） */
  @State scope: string = 'all';
  private requestVersion: number = 0;

  aboutToAppear(): void {
    if (this.initialFilter.length > 0) {
      this.filter = this.initialFilter;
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
    const mineOnly: boolean = this.scope === 'mine' || this.user.role !== 'admin';
    const query: HazardQuery = new HazardQuery(this.user.id, mineOnly ? this.user.id : 0, 0, true);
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

  private chips(): FilterChip[] {
    const defs: ListFilter[] = myReportFilters(this.listRole());
    const out: FilterChip[] = [];
    for (let i = 0; i < defs.length; i++) {
      out.push(new FilterChip(defs[i].key, defs[i].label, countOf(this.listRole(), this.hazards, defs[i].key)));
    }
    return out;
  }

  private listRole(): string {
    return this.scope === 'mine' && this.user.role === 'admin' ? 'reporter' : this.user.role;
  }

  private switchScope(scope: string): void {
    if (this.scope === scope) {
      return;
    }
    this.scope = scope;
    this.filter = 'all';
    this.onFilterChange('all');
    this.load();
  }

  @Builder
  header() {
    Row() {
      Column({ space: 1 }) {
        Text(this.user.role === 'admin' && this.scope === 'all' ? '事件工作台' : '我的上报')
          .fontSize(22).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text(accountRoleLabel(this.user) + (this.user.dept.length > 0 ? ' · ' + this.user.dept : ''))
          .fontSize(12).fontColor(Theme.TEXT3).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
      }
      .alignItems(HorizontalAlign.Start).layoutWeight(1)
      if (this.user.role === 'admin') {
        Text(this.scope === 'mine' ? '我的上报' : '全部事件').fontSize(12).fontWeight(FontWeight.Medium)
          .fontColor(this.scope === 'mine' ? Theme.PRIMARY : Theme.TEXT3)
          .padding({ left: 8, right: 8, top: 5, bottom: 5 })
          .backgroundColor(this.scope === 'mine' ? Theme.PRIMARY_SOFT : Theme.FILL).borderRadius(8)
          .onClick(() => {
            this.switchScope(this.scope === 'mine' ? 'all' : 'mine');
          })
      }
      SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('刷新')
        .onClick(() => {
          this.refreshAll();
        })
    }
    .width('100%').constraintSize({ minHeight: 60 }).padding({ left: 16, right: 8, top: 8, bottom: 8 })
    .backgroundColor(Theme.CARD)
    .shadow({ radius: 10, color: Theme.SHADOW_CARD, offsetY: 2 })
    .zIndex(2)
  }

  build() {
    Column() {
      this.header()
      HazardListPanel({
        chips: this.chips(),
        selected: this.filter,
        hazards: filterOf(this.listRole(), this.hazards, this.filter),
        unreadHazardIds: this.unreadHazardIds,
        reporterView: this.user.role === 'reporter',
        groupByBuilding: this.user.role === 'admin' && this.scope === 'all',
        loading: this.loading,
        errorMsg: this.errorMsg,
        emptyTitle: myReportsEmptyTitle(this.listRole(), this.filter),
        emptyDesc: myReportsEmptyDesc(this.listRole(), this.filter),
        loadingText: '正在加载上报记录…',
        onSelect: (key: string) => {
          this.filter = key;
          this.onFilterChange(key);
        },
        onRefresh: () => {
          this.refreshAll();
        },
        onOpen: (h: Hazard) => {
          this.onOpenDetail(resolveOpenId(h));
        },
        onResubmit: (h: Hazard) => {
          this.onResubmit(h.id);
        }
      })
      TabBar({
        role: this.user.role, current: 'my', unread: this.unread,
        onSelect: (tab: string) => {
          this.onTab(tab);
        }
      })
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
