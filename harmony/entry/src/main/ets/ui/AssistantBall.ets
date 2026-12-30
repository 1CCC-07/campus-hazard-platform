import { Theme } from './theme';

/** 球体直径（vp） */
const BALL_SIZE: number = Theme.BALL_SIZE;
/** 收起后贴边仅露出的宽度（vp，10-16 之间） */
const EDGE_PEEK: number = 16;
/** 停靠时与屏幕边缘的间隙（vp） */
const EDGE_MARGIN: number = 6;
/** 顶部安全留白（vp），避开状态栏/页面标题 */
const TOP_GUARD: number = 24;
/** 底部让开底部导航的高度（vp），避免遮挡 Tab 点击 */
const BOTTOM_GUARD: number = 98;
/** 停靠后空闲多久自动收起（ms） */
const IDLE_COLLAPSE_MS: number = 1800;
/** 判定为拖动的最小位移（vp） */
const DRAG_SLOP: number = 3;

/**
 * AI 助手悬浮球：覆盖在主界面之上的可拖动入口（由 AppShell 的 Stack 叠加）。
 * - 拖动：PanGesture 实时更新位置，松手后按水平中心吸附到左/右边缘；
 * - 停靠：靠边后完整显示，空闲 IDLE_COLLAPSE_MS 后自动收起，仅露出 EDGE_PEEK；
 * - 点击：展开并打开 AI 助手（父级 onOpen 切到 AiAssistantPage）；
 * - 边界：顶部/底部留安全距离，横竖屏或尺寸变化时按所在边重新约束；
 * - 命中：外层容器 HitTestMode.None，空白区域不拦截页面与底部导航的点击。
 */
@Component
export struct AssistantBall {
  onOpen: () => void = () => {
  };

  @State posX: number = 0;
  @State posY: number = 0;
  @State boxW: number = 0;
  @State boxH: number = 0;
  /** 停靠边：'left' | 'right' | 'none'（拖动中） */
  @State side: string = 'right';
  @State collapsed: boolean = false;
  @State dragging: boolean = false;
  @State placed: boolean = false;

  private startX: number = 0;
  private startY: number = 0;
  /** 最近一次拖动结束时间：拖动松手后的短窗口内忽略点击，避免误开助手 */
  private lastDragEndMs: number = 0;
  private idleTimer: number = -1;

  aboutToDisappear(): void {
    this.clearIdleTimer();
  }

  private clearIdleTimer(): void {
    if (this.idleTimer >= 0) {
      clearTimeout(this.idleTimer);
      this.idleTimer = -1;
    }
  }

  private clampX(x: number): number {
    const max: number = Math.max(this.boxW - BALL_SIZE, 0);
    return Math.min(Math.max(x, 0), max);
  }

  private clampY(y: number): number {
    const max: number = Math.max(this.boxH - BALL_SIZE - BOTTOM_GUARD, TOP_GUARD);
    return Math.min(Math.max(y, TOP_GUARD), max);
  }

  /** 停靠（完整可见）时的 X */
  private dockedX(side: string): number {
    return side === 'left' ? EDGE_MARGIN : Math.max(this.boxW - BALL_SIZE - EDGE_MARGIN, EDGE_MARGIN);
  }

  /** 收起（仅露一小条）时的 X */
  private peekX(side: string): number {
    return side === 'left' ? -(BALL_SIZE - EDGE_PEEK) : this.boxW - EDGE_PEEK;
  }

  private scheduleCollapse(delay: number): void {
    this.clearIdleTimer();
    this.idleTimer = setTimeout(() => {
      this.idleTimer = -1;
      this.collapseToEdge();
    }, delay);
  }

  /** 空闲自动贴边收起 */
  private collapseToEdge(): void {
    if (this.dragging || (this.side !== 'left' && this.side !== 'right')) {
      return;
    }
    const target: number = this.peekX(this.side);
    this.getUIContext().animateTo({ duration: 320, curve: Curve.Friction }, () => {
      this.posX = target;
      this.collapsed = true;
    });
  }

  /** 展开到停靠位置 */
  private expandAt(side: string, animate: boolean): void {
    if (side !== 'left' && side !== 'right') {
      return;
    }
    const target: number = this.dockedX(side);
    if (animate) {
      this.getUIContext().animateTo({ duration: 260, curve: Curve.Friction }, () => {
        this.posX = target;
        this.collapsed = false;
      });
    } else {
      this.posX = target;
      this.collapsed = false;
    }
  }

  /** 容器尺寸变化：首次落位到右边缘偏下；之后保持所在边并重新约束 */
  private onBoxChange(w: number, h: number): void {
    if (w <= 0 || h <= 0) {
      return;
    }
    const prevW: number = this.boxW;
    const prevH: number = this.boxH;
    this.boxW = w;
    this.boxH = h;
    if (!this.placed) {
      this.placed = true;
      this.side = 'right';
      this.collapsed = false;
      this.posY = this.clampY(h * 0.56);
      this.posX = this.dockedX('right');
      this.scheduleCollapse(IDLE_COLLAPSE_MS);
      return;
    }
    if (Math.abs(prevW - w) < 0.5 && Math.abs(prevH - h) < 0.5) {
      return;
    }
    this.posY = this.clampY(this.posY);
    if (this.side === 'left' || this.side === 'right') {
      this.posX = this.collapsed ? this.peekX(this.side) : this.dockedX(this.side);
    } else {
      this.posX = this.clampX(this.posX);
    }
  }

  private handleTap(): void {
    if (this.dragging || Date.now() - this.lastDragEndMs < 280) {
      return;
    }
    this.clearIdleTimer();
    if (this.collapsed) {
      this.expandAt(this.side, false);
    }
    this.onOpen();
  }

  private handleDragStart(): void {
    this.clearIdleTimer();
    if (this.collapsed && (this.side === 'left' || this.side === 'right')) {
      // 从边缘半露状态起拖：先弹回完整可见，再跟随手势
      this.posX = this.dockedX(this.side);
      this.collapsed = false;
    }
    this.dragging = true;
    this.side = 'none';
    this.startX = this.posX;
    this.startY = this.posY;
  }

  private handleDragUpdate(offsetX: number, offsetY: number): void {
    if (!this.dragging) {
      return;
    }
    this.posX = this.clampX(this.startX + offsetX);
    this.posY = this.clampY(this.startY + offsetY);
  }

  private handleDragEnd(): void {
    if (!this.dragging) {
      return;
    }
    this.dragging = false;
    this.lastDragEndMs = Date.now();
    const centerX: number = this.posX + BALL_SIZE / 2;
    const nearest: string = centerX < this.boxW / 2 ? 'left' : 'right';
    this.side = nearest;
    const targetX: number = this.dockedX(nearest);
    const targetY: number = this.clampY(this.posY);
    this.getUIContext().animateTo({ duration: 280, curve: Curve.Friction }, () => {
      this.posX = targetX;
      this.posY = targetY;
      this.collapsed = false;
    });
    this.scheduleCollapse(IDLE_COLLAPSE_MS);
  }

  build() {
    Stack({ alignContent: Alignment.TopStart }) {
      Stack({ alignContent: Alignment.Center }) {
        SymbolGlyph($r('sys.symbol.wand_and_stars_fill'))
          .fontSize(26)
          .fontColor([Theme.CARD])
      }
      .width(BALL_SIZE)
      .height(BALL_SIZE)
      .borderRadius(BALL_SIZE / 2)
      .linearGradient({
        angle: 145,
        colors: [[Theme.PRIMARY, 0.0], [Theme.PRIMARY_DEEP, 1.0]]
      })
      .border({ width: 1.5, color: Theme.TABBAR_BG })
      .shadow({ radius: 14, color: Theme.SHADOW_PRIMARY, offsetY: 5 })
      .scale({ x: this.dragging ? 1.08 : 1, y: this.dragging ? 1.08 : 1 })
      .translate({ x: this.posX, y: this.posY })
      .opacity(this.placed ? 1 : 0)
      .accessibilityText('AI 助手，点击打开，可拖动贴边')
      .onClick(() => {
        this.handleTap();
      })
      .gesture(
        PanGesture({ fingers: 1, direction: PanDirection.All, distance: DRAG_SLOP })
          .onActionStart(() => {
            this.handleDragStart();
          })
          .onActionUpdate((event: GestureEvent) => {
            this.handleDragUpdate(event.offsetX, event.offsetY);
          })
          .onActionEnd(() => {
            this.handleDragEnd();
          })
          .onActionCancel(() => {
            this.handleDragEnd();
          })
      )
    }
    .width('100%')
    .height('100%')
    .hitTestBehavior(HitTestMode.None)
    .onAreaChange((oldValue: Area, newValue: Area) => {
      this.onBoxChange(newValue.width as number, newValue.height as number);
    })
  }
}
