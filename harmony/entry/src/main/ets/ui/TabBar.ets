import { Theme } from './theme';

/** 选中气泡与胶囊边缘的间距（vp） */
const PILL_GAP: number = 10;
/** 选中气泡高度（vp）：胶囊 62 高，上下各留 8 */
const PILL_HEIGHT: number = 46;
/** 跨页面切换时记录上一次选中的 Tab 索引，用于把气泡从旧位置滑到新位置 */
const LAST_INDEX_KEY: string = 'tabbarPillIndex';

class TabDef {
  key: string;
  label: string;
  icon: Resource;

  constructor(key: string, label: string, icon: Resource) {
    this.key = key;
    this.label = label;
    this.icon = icon;
  }
}

/**
 * 底部导航：悬浮玻璃胶囊 + 阴影 + 选中气泡丝滑滑动。
 * - 由 role 决定 Tab 组合；AI 助手入口已迁移到悬浮球，不再占用 Tab；
 * - 选中气泡按「当前 Tab 索引 × 实测单项宽度」定位，切换时用 animateTo 平滑滑动；
 * - 各页面各自持有 TabBar 实例（切 Tab 即换页），因此用 AppStorage 记录上一次选中索引：
 *   新实例先落在旧位置，再滑到当前 Tab，跨页面切换同样有滑动效果；
 * - onSelect 回调参数保持不变，兼容 ReportPage / MyReportsPage / TaskListPage / MessagePage / ProfilePage。
 */
@Component
export struct TabBar {
  @Prop @Watch('onTabChanged') role: string = 'reporter';
  @Prop @Watch('onTabChanged') current: string = 'report';
  @Prop unread: number = 0;
  onSelect: (tab: string) => void = () => {
  };

  /** 胶囊内部实测宽度（vp），由 onAreaChange 写入 */
  @State barW: number = 0;
  @State pillX: number = 0;
  @State pillW: number = 0;

  private slideTimer: number = -1;

  aboutToDisappear(): void {
    this.clearSlideTimer();
  }

  /** Tab 定义：按角色精简，不再包含「助手」 */
  private getTabs(): TabDef[] {
    const list: TabDef[] = [];
    if (this.role === 'agent') {
      list.push(new TabDef('tasks', '任务', $r('sys.symbol.checkmark_circle')));
    } else if (this.role === 'admin') {
      list.push(new TabDef('my', '工作台', $r('sys.symbol.list_bullet')));
      list.push(new TabDef('report', '上报', $r('sys.symbol.camera')));
    } else {
      list.push(new TabDef('report', '上报', $r('sys.symbol.camera')));
      list.push(new TabDef('my', '记录', $r('sys.symbol.list_bullet')));
    }
    list.push(new TabDef('messages', '消息', $r('sys.symbol.bell')));
    list.push(new TabDef('profile', '我的', $r('sys.symbol.person')));
    return list;
  }

  private clearSlideTimer(): void {
    if (this.slideTimer >= 0) {
      clearTimeout(this.slideTimer);
      this.slideTimer = -1;
    }
  }

  private indexOf(list: TabDef[]): number {
    for (let i = 0; i < list.length; i++) {
      if (list[i].key === this.current) {
        return i;
      }
    }
    return 0;
  }

  /** 角色或当前 Tab 变化：重算选中气泡并滑动过去 */
  onTabChanged(): void {
    this.syncPill(true);
  }

  private syncPill(animate: boolean): void {
    const list: TabDef[] = this.getTabs();
    if (list.length === 0 || this.barW <= 0) {
      return;
    }
    const index: number = this.indexOf(list);
    const itemW: number = this.barW / list.length;
    const targetW: number = Math.max(itemW - PILL_GAP * 2, 0);
    const targetX: number = index * itemW + PILL_GAP;
    AppStorage.setOrCreate<number>(LAST_INDEX_KEY, index);
    if (animate) {
      this.getUIContext().animateTo({ duration: 320, curve: Curve.Friction }, () => {
        this.pillX = targetX;
        this.pillW = targetW;
      });
    } else {
      this.pillX = targetX;
      this.pillW = targetW;
    }
  }

  /**
   * 首次拿到宽度：若上一个 TabBar 实例停在别的 Tab，先把气泡放到旧位置，
   * 下一帧再滑到当前 Tab；否则直接就位（不播放动画）。
   */
  private placeOnFirstLayout(): void {
    const list: TabDef[] = this.getTabs();
    if (list.length === 0 || this.barW <= 0) {
      return;
    }
    const index: number = this.indexOf(list);
    const itemW: number = this.barW / list.length;
    const targetW: number = Math.max(itemW - PILL_GAP * 2, 0);
    const prev: number | undefined = AppStorage.get<number>(LAST_INDEX_KEY);
    AppStorage.setOrCreate<number>(LAST_INDEX_KEY, index);
    if (prev === undefined || prev < 0 || prev >= list.length || prev === index) {
      this.pillX = index * itemW + PILL_GAP;
      this.pillW = targetW;
      return;
    }
    this.pillX = prev * itemW + PILL_GAP;
    this.pillW = targetW;
    this.clearSlideTimer();
    this.slideTimer = setTimeout(() => {
      this.slideTimer = -1;
      if (this.barW > 0) {
        this.syncPill(true);
      }
    }, 20);
  }

  build() {
    Column() {
      Stack({ alignContent: Alignment.TopStart }) {
        // 选中气泡：主色渐变胶囊 + 投影，随当前 Tab 滑动
        Row() {
        }
          .width(this.pillW)
          .height(PILL_HEIGHT)
          .borderRadius(PILL_HEIGHT / 2)
          .backgroundColor(Theme.PRIMARY)
          .translate({ x: this.pillX, y: (Theme.TABBAR_HEIGHT - PILL_HEIGHT) / 2 })
          .opacity(this.pillW > 0 ? 1 : 0)

        Row() {
          ForEach(this.getTabs(), (tab: TabDef) => {
            Column({ space: 2 }) {
              Stack({ alignContent: Alignment.TopEnd }) {
                SymbolGlyph(tab.icon)
                  .fontSize(21)
                  .fontColor([this.current === tab.key ? Theme.CARD : Theme.TEXT3])
                  .padding({ left: 12, right: 12, top: 2, bottom: 2 })
                if (tab.key === 'messages' && this.unread > 0) {
                  Text(this.unread > 99 ? '99+' : this.unread.toString())
                    .fontSize(9)
                    .fontWeight(FontWeight.Bold)
                    .fontColor(Theme.CARD)
                    .backgroundColor(Theme.HIGH)
                    .constraintSize({ minWidth: 15 })
                    .height(15)
                    .textAlign(TextAlign.Center)
                    .padding({ left: 3, right: 3 })
                    .borderRadius(8)
                    .border({ width: 1.5, color: Theme.CARD })
                }
              }

              Text(tab.label)
                .fontSize(11)
                .maxLines(1)
                .minFontSize(9)
                .maxFontSize(11)
                .fontWeight(this.current === tab.key ? FontWeight.Bold : FontWeight.Medium)
                .fontColor(this.current === tab.key ? Theme.CARD : Theme.TEXT3)
            }
            .layoutWeight(1)
            .height('100%')
            .justifyContent(FlexAlign.Center)
            .onClick(() => {
              this.onSelect(tab.key);
            })
            .accessibilityText(tab.key === 'messages' && this.unread > 0 ?
              tab.label + '，' + this.unread.toString() + ' 条未读' : tab.label)
          }, (tab: TabDef) => tab.key)
        }
        .width('100%')
        .height('100%')
      }
      .width('100%')
      .height(Theme.TABBAR_HEIGHT)
      .backgroundColor(Theme.TABBAR_BG)
      .borderRadius(Theme.TABBAR_HEIGHT / 2)
      .border({ width: 1, color: Theme.TABBAR_STROKE })
      .shadow({ radius: 22, color: Theme.SHADOW_STRONG, offsetY: 6 })
      .onAreaChange((oldValue: Area, newValue: Area) => {
        const w: number = newValue.width as number;
        if (w > 0 && Math.abs(w - this.barW) > 0.5) {
          const first: boolean = this.barW <= 0;
          this.barW = w;
          if (first) {
            this.placeOnFirstLayout();
          } else {
            this.syncPill(true);
          }
        }
      })
    }
    .width('100%')
    .padding({ left: Theme.TABBAR_INSET, right: Theme.TABBAR_INSET, top: 4, bottom: 8 })
  }
}
