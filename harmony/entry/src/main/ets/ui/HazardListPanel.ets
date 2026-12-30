import { Hazard } from '../domain/models';
import { Theme } from './theme';
import { HazardCard } from './HazardCard';
import { EmptyView } from './EmptyView';

/** 分栏配置：key 用于筛选，label 展示，count 为角标计数 */
export class FilterChip {
  key: string;
  label: string;
  count: number;

  constructor(key: string, label: string, count: number) {
    this.key = key;
    this.label = label;
    this.count = count;
  }
}

/** 楼栋分组（保持列表首次出现顺序） */
export class BuildingGroup {
  name: string;
  hazards: Hazard[];

  constructor(name: string, hazards: Hazard[]) {
    this.name = name;
    this.hazards = hazards;
  }
}

/** 通用隐患列表面板：chips + 加载/错误/空态 + 卡片列表 */
@Component
export struct HazardListPanel {
  @Prop chips: FilterChip[] = [];
  @Prop selected: string = 'all';
  @Prop hazards: Hazard[] = [];
  /** 有未读通知的事件 id（按 hazard_id 聚合），命中时卡片显示未读提示 */
  @Prop unreadHazardIds: number[] = [];
  /** 上报人精简视图：仅上报人本人列表启用，管理工作台保持完整信息 */
  @Prop reporterView: boolean = false;
  /** 管理员事件工作台：按 building_name 分组展示 */
  @Prop groupByBuilding: boolean = false;
  @Prop loading: boolean = false;
  @Prop errorMsg: string = '';
  @Prop emptyTitle: string = '暂无数据';
  @Prop emptyDesc: string = '';
  @Prop loadingText: string = '正在加载…';
  onSelect: (key: string) => void = () => {
  };
  onRefresh: () => void = () => {
  };
  onOpen: (hazard: Hazard) => void = () => {
  };
  onResubmit: (hazard: Hazard) => void = () => {
  };

  private isUnread(hazardId: number): boolean {
    return this.unreadHazardIds.indexOf(hazardId) >= 0;
  }

  private itemKey(h: Hazard): string {
    return h.id.toString() + '_' + h.status + '_' + h.report_count.toString() + '_' +
      (h.rectify_rejected === true ? '1' : '0') + '_' + (this.isUnread(h.id) ? '1' : '0') + '_' +
      (this.reporterView ? '1' : '0');
  }

  private grouped(): BuildingGroup[] {
    const groups: BuildingGroup[] = [];
    for (let i = 0; i < this.hazards.length; i++) {
      const h: Hazard = this.hazards[i];
      const name: string = h.building_name.length > 0 ? h.building_name : '未标注楼栋';
      let found: BuildingGroup | null = null;
      for (let j = 0; j < groups.length; j++) {
        if (groups[j].name === name) {
          found = groups[j];
          break;
        }
      }
      if (found === null) {
        const created: BuildingGroup = new BuildingGroup(name, []);
        groups.push(created);
        found = created;
      }
      if (found !== null) {
        found.hazards.push(h);
      }
    }
    return groups;
  }

  private groupKey(g: BuildingGroup): string {
    let key: string = g.name + ':' + g.hazards.length.toString();
    for (let i = 0; i < g.hazards.length; i++) {
      key += '|' + this.itemKey(g.hazards[i]);
    }
    return key;
  }

  @Builder
  chipsRow() {
    Scroll() {
      Row({ space: 8 }) {
        ForEach(this.chips, (f: FilterChip) => {
          Column({ space: 4 }) {
            Text(this.loading || this.errorMsg.length > 0 ? '–' : f.count.toString()).fontSize(23)
              .fontWeight(FontWeight.Medium).fontColor(this.selected === f.key ? Theme.PRIMARY :
              f.key === 'overdue' && f.count > 0 ? Theme.HIGH : Theme.TEXT)
            Text(f.label).fontSize(13).fontColor(this.selected === f.key ? Theme.PRIMARY : Theme.TEXT3)
          }.constraintSize({ minWidth: 54 }).height(74).justifyContent(FlexAlign.Center)
            .border({ width: { bottom: 2 }, color: this.selected === f.key ? Theme.PRIMARY : Color.Transparent })
            .onClick(() => {
              this.onSelect(f.key);
            })
        }, (f: FilterChip) => f.key + ':' + f.count.toString() + ':' + (this.selected === f.key ? '1' : '0') + ':' +
          (this.loading ? '1' : '0') + ':' + (this.errorMsg.length > 0 ? '1' : '0'))
      }
      .padding({ left: 10, right: 10 })
    }
    .width('100%')
    .scrollable(ScrollDirection.Horizontal)
    .scrollBar(BarState.Off)
    .align(Alignment.Start)
  }

  @Builder
  groupHeader(g: BuildingGroup) {
    Row({ space: 8 }) {
      Column().width(3).height(14).borderRadius(2).backgroundColor(Theme.PRIMARY)
      Text(g.name).fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).layoutWeight(1)
        .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
      Text(g.hazards.length.toString() + ' 条').fontSize(12).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
        .padding({ left: 8, right: 8, top: 3, bottom: 3 })
        .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(10)
    }
    .width('100%').padding({ top: 12, bottom: 8 })
  }

  @Builder
  cardItem(h: Hazard) {
    HazardCard({
      hazard: h,
      reporterView: this.reporterView,
      unread: this.isUnread(h.id),
      onCardClick: () => {
        this.onOpen(h);
      },
      onResubmit: () => {
        this.onResubmit(h);
      }
    })
  }

  @Builder
  listBlock() {
    if (this.loading) {
      Column({ space: 10 }) {
        LoadingProgress().width(32).height(32).color(Theme.PRIMARY)
        Text(this.loadingText).fontSize(13).fontColor(Theme.TEXT3)
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else if (this.errorMsg.length > 0) {
      Column() {
        EmptyView({
          icon: '!', title: '加载失败', desc: this.errorMsg, actionText: '重新加载',
          onAction: () => {
            this.onRefresh();
          }
        })
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else if (this.hazards.length === 0) {
      Column() {
        EmptyView({ icon: '◇', title: this.emptyTitle, desc: this.emptyDesc })
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else {
      Scroll() {
        Column() {
          if (this.groupByBuilding) {
            ForEach(this.grouped(), (g: BuildingGroup) => {
              Column() {
                this.groupHeader(g)
                ForEach(g.hazards, (h: Hazard) => {
                  this.cardItem(h)
                }, (h: Hazard) => this.itemKey(h))
              }.width('100%')
            }, (g: BuildingGroup) => this.groupKey(g))
          } else {
            ForEach(this.hazards, (h: Hazard) => {
              this.cardItem(h)
            }, (h: Hazard) => this.itemKey(h))
          }
        }
        .width('100%')
        .padding({ left: 16, right: 16, top: 4, bottom: 16 }).backgroundColor(Theme.BG)
      }
      .layoutWeight(1)
      .scrollBar(BarState.Off)
      .align(Alignment.Top)
    }
  }

  build() {
    Column() {
      this.chipsRow()
      this.listBlock()
    }
    .width('100%')
    .layoutWeight(1)
  }
}
