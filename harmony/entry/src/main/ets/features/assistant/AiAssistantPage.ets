import {
  AssistantAction, AssistantChatData, AssistantExecuteData, AssistantMessage, UserInfo, emptyAssistantAction,
  emptyUser
} from '../../domain/models';
import { getRepository } from '../../data/repository';
import { Theme } from '../../ui/theme';
import { isManager } from '../../domain/status';

/** 页面内消息条目（会话消息，仅当前会话内存；不落库） */
class AssistantChatItem {
  id: number;
  role: string; // user / assistant
  text: string;
  degraded: boolean;
  error: boolean;

  constructor(id: number, role: string, text: string, degraded: boolean, error: boolean) {
    this.id = id;
    this.role = role;
    this.text = text;
    this.degraded = degraded;
    this.error = error;
  }
}

/**
 * 三端统一 AI 助手（鸿蒙端）：接入后端 /assistant/chat 与 /assistant/execute。
 * - 问答：LLM 优先，未配置/失败自动降级规则并标识「规则兜底」；
 * - 多轮：当前会话内收集 history 随请求携带，重进页面/切换账号清空；
 * - 写操作：create_report / dispatch 先展示确认卡片，确认后携带 request_id 幂等执行。
 */
@Component
export struct AiAssistantPage {
  @Prop user: UserInfo = emptyUser();
  onBack: () => void = () => {
  };
  onExecutionChange: (busy: boolean) => void = () => {};
  onChanged: () => void = () => {};
  @State items: AssistantChatItem[] = [];
  @State input: string = '';
  @State sending: boolean = false;
  @State pendingAction: AssistantAction | null = null;
  @State executing: boolean = false;
  private history: AssistantMessage[] = [];
  private requestId: string = '';
  private itemSeq: number = 0;
  private scroller: Scroller = new Scroller();
  private active: boolean = false;

  aboutToAppear(): void {
    this.active = true;
    this.resetSession();
  }

  aboutToDisappear(): void {
    this.active = false;
  }

  /** 开启新会话：清空消息、历史与待确认动作（重进/切换账号后不沿用旧上下文） */
  private resetSession(): void {
    this.items = [];
    this.history = [];
    this.pendingAction = null;
    this.requestId = '';
    this.sending = false;
    this.executing = false;
    this.input = '';
    this.itemSeq = 0;
    this.pushMessage('assistant',
      isManager(this.user) ? '仅查询你有权限查看的事件。上报或派单前，会请你确认。' :
        '仅查询你有权限查看的事件。提交上报前，会请你确认。',
      false, false);
  }

  private scrollBottom(): void {
    setTimeout(() => {
      if (this.active) {
        this.scroller.scrollEdge(Edge.Bottom);
      }
    }, 60);
  }

  private pushMessage(role: string, text: string, degraded: boolean, error: boolean): void {
    this.itemSeq = this.itemSeq + 1;
    this.items.push(new AssistantChatItem(this.itemSeq, role, text, degraded, error));
    this.scrollBottom();
  }

  private snapshotHistory(): AssistantMessage[] {
    const out: AssistantMessage[] = [];
    for (let i = 0; i < this.history.length; i++) {
      out.push(this.history[i]);
    }
    return out;
  }

  private pushHistory(role: string, text: string): void {
    const msg: AssistantMessage = { role: role, text: text.slice(0, 2000) };
    this.history.push(msg);
    while (this.history.length > 20) {
      this.history.shift();
    }
  }

  private dropLastUserHistory(): void {
    for (let i = this.history.length - 1; i >= 0; i--) {
      if (this.history[i].role === 'user') {
        this.history.splice(i, 1);
        return;
      }
    }
  }

  private newRequestId(): string {
    return 'req-' + Date.now().toString() + '-' + Math.floor(Math.random() * 1000000).toString();
  }

  private validAction(action: AssistantAction): boolean {
    if (typeof action.summary !== 'string' || !action.summary.trim()) {
      return false;
    }
    if (action.type === 'create_report') {
      return Number.isInteger(action.building_id) && action.building_id > 0 &&
        typeof action.building_name === 'string' && action.building_name.trim().length > 0 &&
        typeof action.description === 'string' && action.description.trim().length > 0 &&
        typeof action.location_detail === 'string';
    }
    return action.type === 'dispatch' && isManager(this.user) &&
      Number.isInteger(action.hazard_id) && action.hazard_id > 0 &&
      typeof action.hazard_code === 'string' && action.hazard_code.trim().length > 0 &&
      Number.isInteger(action.assignee_id) && action.assignee_id > 0 &&
      typeof action.assignee_name === 'string' && action.assignee_name.trim().length > 0 &&
      typeof action.department === 'string' && typeof action.remark === 'string' &&
      Number.isInteger(action.deadline_hours) && action.deadline_hours > 0 && action.deadline_hours <= 720;
  }

  private sendText(raw: string): void {
    const text: string = raw.trim();
    if (text.length === 0 || this.sending || this.executing) {
      return;
    }
    // 新一轮即作废上一张确认卡，即使请求失败或本轮仅返回普通问答也不恢复旧操作。
    this.pendingAction = null;
    this.requestId = '';
    this.input = '';
    this.pushMessage('user', text, false, false);
    const prior: AssistantMessage[] = this.snapshotHistory();
    this.pushHistory('user', text);
    this.sending = true;
    getRepository().assistantChat(this.user.id, text, prior)
      .then((data: AssistantChatData) => {
        if (!this.active) {
          return;
        }
        if (!data || typeof data.reply !== 'string' || !data.reply.trim() ||
          (data.action !== null && data.action !== undefined && !this.validAction(data.action))) {
          throw new Error('助手返回内容不完整，请重新描述');
        }
        this.sending = false;
        const reply: string = data.reply;
        this.pushMessage('assistant', reply, data.degraded, false);
        this.pushHistory('assistant', reply);
        if (data.action !== null && data.action !== undefined) {
          this.pendingAction = data.action;
          this.requestId = this.newRequestId();
          this.scrollBottom();
        }
      })
      .catch((err: Error) => {
        if (!this.active) {
          return;
        }
        this.sending = false;
        this.dropLastUserHistory();
        if (!this.input) {
          this.input = text;
        }
        this.pushMessage('assistant', '请求失败：' + err.message + '（可重试）', false, true);
      });
  }

  private confirmAction(): void {
    const action: AssistantAction | null = this.pendingAction;
    if (action === null || this.executing || this.sending || !this.requestId || !this.validAction(action)) {
      return;
    }
    this.executing = true;
    this.onExecutionChange(true);
    getRepository().assistantExecute(this.user.id, action.type, this.requestId, action)
      .then((data: AssistantExecuteData) => {
        if (!this.active) {
          return;
        }
        if (!data || data.type !== action.type || typeof data.message !== 'string' || !data.message.trim() ||
          !data.hazard || !Number.isInteger(data.hazard.id) || data.hazard.id <= 0 ||
          (action.type === 'dispatch' && (data.hazard.id !== action.hazard_id ||
            data.hazard.assignee_id !== action.assignee_id || data.hazard.status !== 'dispatched')) ||
          (action.type === 'create_report' && (data.hazard.reporter_id !== this.user.id ||
            data.hazard.building_id !== action.building_id))) {
          throw new Error('执行回执异常，请先核对事件记录');
        }
        this.executing = false;
        this.onExecutionChange(false);
        this.pendingAction = null;
        this.requestId = '';
        const msg: string = data.message;
        this.pushMessage('assistant', msg, false, false);
        this.pushHistory('assistant', msg);
        this.onChanged();
      })
      .catch((err: Error) => {
        if (!this.active) {
          return;
        }
        this.executing = false;
        this.onExecutionChange(false);
        this.pushMessage('assistant', '未能确认执行结果：' + err.message + '（可用原确认卡重试）', false, true);
      });
  }

  private cancelAction(): void {
    if (this.pendingAction === null || this.executing) {
      return;
    }
    this.pendingAction = null;
    this.requestId = '';
    this.pushMessage('assistant', '已取消本次待确认操作。', false, false);
    this.pushHistory('assistant', '已取消本次待确认操作。');
  }

  private currentAction(): AssistantAction {
    const a: AssistantAction | null = this.pendingAction;
    return a !== null ? a : emptyAssistantAction();
  }

  @Builder
  bubble(item: AssistantChatItem) {
    Row() {
      if (item.role === 'user') {
        Blank()
      }
      Column({ space: 4 }) {
        if (item.role === 'assistant' && item.degraded) {
          Text('基于规则回答').fontSize(12).fontColor(Theme.TEXT3)
        }
        Text(item.text).fontSize(15).lineHeight(23)
          .fontColor(item.error ? Theme.HIGH : Theme.TEXT)
          .backgroundColor(item.role === 'user' ? Theme.PRIMARY_SOFT : Theme.CARD)
          .padding({ left: 12, right: 12, top: 10, bottom: 10 })
          .borderRadius(Theme.CARD_RADIUS).constraintSize({ maxWidth: '95%' })
      }
      .alignItems(item.role === 'user' ? HorizontalAlign.End : HorizontalAlign.Start)
      .constraintSize({ maxWidth: '88%' })
      if (item.role === 'assistant') {
        Blank()
      }
    }
    .width('100%')
  }

  @Builder
  pendingCard() {
    Column({ space: 8 }) {
      Row({ space: 6 }) {
        Text('待确认操作').fontSize(13).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text(this.currentAction().type === 'create_report' ? '创建上报' : '派单/改派')
          .fontSize(10).fontColor(Theme.PRIMARY).backgroundColor(Theme.PRIMARY_SOFT)
          .padding({ left: 6, right: 6, top: 2, bottom: 2 }).borderRadius(8)
        Blank()
      }
      .width('100%')

      Text(this.currentAction().summary).fontSize(13).fontColor(Theme.TEXT).lineHeight(19)
      Text('操作人：' + this.user.name).fontSize(12).fontColor(Theme.TEXT2)

      if (this.currentAction().type === 'create_report') {
        Text('楼栋：' + this.currentAction().building_name).fontSize(12).fontColor(Theme.TEXT2)
        Text('描述：' + this.currentAction().description).fontSize(12).fontColor(Theme.TEXT2)
        if (this.currentAction().location_detail.length > 0) {
          Text('位置补充：' + this.currentAction().location_detail).fontSize(12).fontColor(Theme.TEXT2)
        }
        Text('助手创建上报暂不支持配图，如需配图请前往上报页手动上报。')
          .fontSize(11).fontColor(Theme.TEXT3)
      }

      if (this.currentAction().type === 'dispatch') {
        Text('事件：' + this.currentAction().hazard_code).fontSize(12).fontColor(Theme.TEXT2)
        Text('处置人：' + this.currentAction().assignee_name + '（' + this.currentAction().department + '）')
          .fontSize(12).fontColor(Theme.TEXT2)
        Text('时限：' + this.currentAction().deadline_hours.toString() + ' 小时').fontSize(12).fontColor(Theme.TEXT2)
        if (this.currentAction().remark.length > 0) {
          Text('备注：' + this.currentAction().remark).fontSize(12).fontColor(Theme.TEXT2)
        }
      }

      Row({ space: 8 }) {
        Button('取消').layoutWeight(1).height(44).fontSize(15).fontColor(Theme.TEXT2)
          .backgroundColor(Theme.GRAY_SOFT).borderRadius(10)
          .enabled(!this.executing)
          .onClick(() => {
            this.cancelAction();
          })
        Button(this.executing ? '执行中…' : '确认执行').layoutWeight(1).height(44).fontSize(15)
          .fontColor(Theme.CARD).backgroundColor(Theme.PRIMARY).borderRadius(10)
          .enabled(!this.executing)
          .onClick(() => {
            this.confirmAction();
          })
      }
      .width('100%')
    }
    .width('100%').padding(12).backgroundColor(Theme.CARD).borderRadius(12)
    .border({ width: 1, color: Theme.PRIMARY }).alignItems(HorizontalAlign.Start)
  }

  @Builder
  chip(text: string) {
    Text(text).fontSize(14).fontColor(Theme.PRIMARY)
      .padding({ left: 8, right: 8, top: 10, bottom: 10 }).margin({ right: 4 })
      .onClick(() => {
        this.sendText(text);
      })
  }

  build() {
    Column() {
      Row({ space: 8 }) {
        SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回').onClick(() => {
          if (!this.executing) {
            this.onBack();
          }
        })
        Text('校园助手').fontSize(18).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        Text(this.user.name).fontSize(14).fontColor(Theme.TEXT3).maxLines(1).constraintSize({ maxWidth: '40%' })
      }
      .width('100%').height(52).padding({ left: 8, right: 16 }).backgroundColor(Theme.CARD)
      .border({ width: { bottom: 1 }, color: Theme.LINE })
      .shadow({ radius: 20, color: Theme.SHADOW_STRONG, offsetY: 4 })
      .zIndex(1)

      Scroll(this.scroller) {
        Column({ space: 12 }) {
          ForEach(this.items, (m: AssistantChatItem, idx: number) => {
            this.bubble(m)
          }, (m: AssistantChatItem, idx: number) => m.id.toString())
          if (this.pendingAction !== null) {
            this.pendingCard()
          }
          if (this.sending) {
            Text('助手思考中…').fontSize(12).fontColor(Theme.TEXT3).width('100%')
          }
        }
        .width('100%').padding({ left: 14, right: 14, top: 10, bottom: 10 })
      }
      .layoutWeight(1).width('100%').scrollBar(BarState.Off).align(Alignment.Top)

      Scroll() {
        Row() {
          this.chip('待处理有多少')
          this.chip('高危事件')
          this.chip('最近超期情况')
          this.chip('体育馆隐患')
        }
      }
      .scrollable(ScrollDirection.Horizontal).scrollBar(BarState.Off)
      .width('100%').padding({ left: 14, right: 14, bottom: 8 })

      Row({ space: 8 }) {
        TextInput({ text: this.input, placeholder: '输入问题，或描述要办理的操作…' }).caretColor(Theme.PRIMARY)
          .layoutWeight(1).height(46).backgroundColor(Theme.FILL).borderRadius(Theme.RADIUS_SM)
          .fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3).border({ width: 1, color: Theme.LINE })
          .maxLength(500).enabled(!this.executing).enterKeyType(EnterKeyType.Send)
          .onChange((v: string) => {
            this.input = v;
          })
          .onSubmit(() => {
            this.sendText(this.input);
          })
        Button(this.sending ? '…' : '发送').height(44).width(88).borderRadius(10).fontSize(14)
          .fontWeight(FontWeight.Medium)
          .backgroundColor(Theme.PRIMARY).fontColor(Theme.CARD)
          .enabled(!this.sending && !this.executing)
          .onClick(() => {
            this.sendText(this.input);
          })
      }
      .width('100%').padding({ left: 16, right: 16, top: 12, bottom: 16 })
      .backgroundColor(Theme.CARD).border({ width: { top: 1 }, color: Theme.LINE })
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
