import { common } from '@kit.AbilityKit';
import {
  CreateHazardResult, HazardDetail, LocalDraft, LoginResult, NotificationItem, ReportDraft, StoredSession,
  UserInfo, emptyCreateResult, emptyUser
} from '../domain/models';
import { Theme } from '../ui/theme';
import { showToast } from '../ui/AppToast';
import { getRepository } from '../data/repository';
import { mergeRelatedHazardIds, timelineMergedChildIds } from '../data/HazardRepository';
import { clearAuthToken, setAuthToken, setUnauthorizedHandler } from '../data/HttpClient';
import { SessionStore } from './SessionStore';
import { DeepLink } from './DeepLink';
import { defaultTabOf } from './AppRoutes';
import { LoginPage } from '../features/login/LoginPage';
import { ReportPage } from '../features/report/ReportPage';
import { ResultPage } from '../features/result/ResultPage';
import { MyReportsPage } from '../features/lists/MyReportsPage';
import { TaskListPage } from '../features/lists/TaskListPage';
import { MessagePage } from '../features/messages/MessagePage';
import { ProfilePage } from '../features/profile/ProfilePage';
import { HazardDetailPage } from '../features/detail/HazardDetailPage';
import { RectifyPage } from '../features/rectify/RectifyPage';
import { DraftBoxPage } from '../features/lists/DraftBoxPage';
import { SensorMonitorPage } from '../features/sensors/SensorMonitorPage';
import { AiAssistantPage } from '../features/assistant/AiAssistantPage';
import { RiskAlertPage } from '../features/risk/RiskAlertPage';
import { AssistantBall } from '../ui/AssistantBall';

const PAGE_MAIN: string = 'main';
const PAGE_RESULT: string = 'result';
const PAGE_DETAIL: string = 'detail';
const PAGE_RECTIFY: string = 'rectify';

/** 应用根页面：单页状态机（登录 / 主界面 Tab / 结果 / 详情 / 整改 / 自动监测） */
@Entry
@Component
struct AppShell {
  @State booting: boolean = true;
  @State loggedIn: boolean = false;
  @State user: UserInfo = emptyUser();
  @State mainTab: string = 'report';
  @State page: string = PAGE_MAIN;
  /** 全屏照片优先消费系统返回，不能让返回手势退出正在填写的表单。 */
  @State previewPath: string = '';
  @State detailId: number = 0;
  @State rectifyId: number = 0;
  @State detailFrom: string = PAGE_MAIN;
  @State agentTaskTab: string = 'dispatched';
  @State myReportsFilter: string = 'all';
  @State result: CreateHazardResult = emptyCreateResult();
  @State unread: number = 0;
  /** 外壳维护的唯一通知快照：TabBar、消息页、任务/我的上报卡片都从此派生 */
  @State notificationItems: NotificationItem[] = [];
  @State inboxLoading: boolean = false;
  @State inboxError: string = '';
  @State showSensors: boolean = false;
  @State showAssistant: boolean = false;
  private assistantExecuting: boolean = false;
  @State showRisk: boolean = false;
  @State showDrafts: boolean = false;
  @State reportDraft: ReportDraft | null = null;
  @State resubmitId: number = 0;
  @State localDraftId: string = '';
  @StorageLink('pending_uri') pendingUri: string = '';
  @StorageLink('pending_tab') pendingTab: string = '';
  private authExpiredHandling: boolean = false;
  /** 仅接受最新一次通知拉取的响应（账号、刷新先后均以序号隔离） */
  private refreshVersion: number = 0;
  private sessionEpoch: number = 0;
  private lastAccountId: number = 0;
  private snapshotUserId: number = 0;

  aboutToAppear(): void {
    setUnauthorizedHandler(() => {
      this.handleAuthExpired();
    });
    this.restoreLogin();
  }

  onPageShow(): void {
    this.consumePending();
    if (this.loggedIn && this.user.id > 0) {
      this.refreshInbox();
    }
  }

  /** 系统返回键/手势：在应用内单页状态机中回退，而非直接退出应用。 */
  onBackPress(): boolean {
    if (!this.loggedIn) {
      return false;
    }
    if (this.previewPath.length > 0) {
      this.previewPath = '';
      return true;
    }
    if (this.showSensors) {
      this.showSensors = false;
      return true;
    }
    if (this.showAssistant) {
      if (this.assistantExecuting) {
        showToast(this.getUIContext(), '操作正在执行，请稍候');
        return true;
      }
      this.showAssistant = false;
      this.refreshInbox();
      return true;
    }
    if (this.showRisk) {
      this.showRisk = false;
      return true;
    }
    if (this.showDrafts) {
      this.showDrafts = false;
      return true;
    }
    if (this.page === PAGE_RECTIFY) {
      this.page = PAGE_DETAIL;
      return true;
    }
    if (this.page === PAGE_DETAIL) {
      this.handleBackFromDetail();
      return true;
    }
    if (this.page === PAGE_RESULT) {
      this.handleBackFromResult();
      return true;
    }
    if (this.page === PAGE_MAIN) {
      const homeTab: string = defaultTabOf(this.user.role);
      if (this.mainTab !== homeTab) {
        this.mainTab = homeTab;
        this.reportDraft = null;
        this.refreshInbox();
        return true;
      }
    }
    return false;
  }

  private ctx(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private async restoreLogin(): Promise<void> {
    const session: StoredSession | null = await SessionStore.loadSession(this.ctx());
    if (session !== null) {
      setAuthToken(session.token);
      try {
        const me: UserInfo = await getRepository().me();
        this.user = me;
        this.loggedIn = true;
        this.bindAccount(me.id);
        this.mainTab = defaultTabOf(me.role);
        this.refreshInbox();
      } catch (err) {
        clearAuthToken();
        await SessionStore.clear(this.ctx());
        this.loggedIn = false;
        this.user = emptyUser();
      }
    }
    this.booting = false;
    this.consumePending();
  }

  private consumePending(): void {
    if (!this.loggedIn) {
      return;
    }
    if (this.pendingTab.length > 0) {
      this.mainTab = this.pendingTab;
      this.page = PAGE_MAIN;
      this.pendingTab = '';
    }
    if (this.pendingUri.length > 0) {
      const draft: ReportDraft | null = DeepLink.parse(this.pendingUri);
      if (draft !== null) {
        this.reportDraft = draft;
        this.mainTab = 'report';
        this.page = PAGE_MAIN;
      }
      this.pendingUri = '';
    }
  }

  /** 账号切换后清理旧会话的一切在途响应与快照，避免角标/列表串号 */
  private bindAccount(userId: number): void {
    if (userId === this.lastAccountId) {
      return;
    }
    this.lastAccountId = userId;
    this.sessionEpoch++;
    this.refreshVersion++;
    this.snapshotUserId = userId;
    this.notificationItems = [];
    this.unread = 0;
    this.inboxLoading = false;
    this.inboxError = '';
  }

  private countUnread(items: NotificationItem[]): number {
    let count: number = 0;
    for (let i = 0; i < items.length; i++) {
      if (items[i].is_read === 0) {
        count++;
      }
    }
    return count;
  }

  /** 按事件聚合未读通知 id，供列表卡片未读提示 */
  private unreadHazardIds(): number[] {
    const ids: number[] = [];
    for (let i = 0; i < this.notificationItems.length; i++) {
      const n: NotificationItem = this.notificationItems[i];
      if (n.is_read === 0 && n.hazard_id > 0 && ids.indexOf(n.hazard_id) < 0) {
        ids.push(n.hazard_id);
      }
    }
    return ids;
  }

  /** 通知快照为唯一来源：未读角标 + 列表聚合未读 + 消息页条目同时更新 */
  private applyNotifications(items: NotificationItem[], userId: number): void {
    if (userId !== this.user.id || this.snapshotUserId !== userId) {
      return;
    }
    this.notificationItems = items;
    this.unread = this.countUnread(items);
  }

  /** 取最新通知并覆盖外壳快照；失败保持旧值（不假读、不归零） */
  private refreshInbox(): void {
    const userId: number = this.user.id;
    if (userId <= 0 || !this.loggedIn) {
      this.unread = 0;
      this.notificationItems = [];
      this.inboxLoading = false;
      this.inboxError = '';
      return;
    }
    if (this.snapshotUserId !== userId) {
      this.bindAccount(userId);
    }
    const version: number = ++this.refreshVersion;
    const epoch: number = this.sessionEpoch;
    this.inboxError = '';
    if (this.notificationItems.length === 0) {
      this.inboxLoading = true;
    }
    getRepository().getNotifications(userId).then((list: NotificationItem[]) => {
      if (version !== this.refreshVersion || epoch !== this.sessionEpoch || userId !== this.user.id) {
        return;
      }
      this.inboxLoading = false;
      this.inboxError = '';
      this.applyNotifications(list, userId);
    }).catch((err: Error) => {
      if (version !== this.refreshVersion || epoch !== this.sessionEpoch || userId !== this.user.id) {
        return;
      }
      this.inboxLoading = false;
      this.inboxError = err.message;
    });
  }

  /** 详情成功加载后的唯一入口（由 HazardDetailPage 的 onLoaded 触发） */
  private onDetailLoaded(detail: HazardDetail): void {
    const userId: number = this.user.id;
    const epoch: number = this.sessionEpoch;
    if (!this.loggedIn || userId <= 0 || this.page !== PAGE_DETAIL || detail.hazard.id !== this.detailId) {
      return;
    }
    this.markHazardRead(userId, detail.hazard.id, detail, epoch);
  }

  /** 只在接口成功后才更新快照；失败保持原未读状态并提示重试 */
  private markHazardRead(userId: number, hazardId: number, detail: HazardDetail, epoch: number): void {
    const targets: number[] = mergeRelatedHazardIds(hazardId, timelineMergedChildIds(detail));
    // 固定请求前的旧快照 ID：成功后只更新这些条目，期间新到的通知保持未读。
    const oldUnreadIds: number[] = [];
    for (let i = 0; i < this.notificationItems.length; i++) {
      const cur: NotificationItem = this.notificationItems[i];
      if (cur.user_id === userId && cur.is_read === 0 && targets.indexOf(cur.hazard_id) >= 0) {
        oldUnreadIds.push(cur.id);
      }
    }
    // 详情已带时间轴，回退旧接口时不再额外 GET 详情。
    getRepository().readHazardNotifications(userId, hazardId, detail).then((count: number) => {
      if (epoch !== this.sessionEpoch || userId !== this.user.id) {
        return;
      }
      if (count > 0) {
        this.markSnapshotRead(userId, oldUnreadIds);
      }
      this.refreshInbox();
    }).catch(() => {
      if (epoch !== this.sessionEpoch || userId !== this.user.id) {
        return;
      }
      showToast(this.getUIContext(), '标记已读失败，请稍后重试');
    });
  }

  /** 仅把请求前已确认的旧快照未读通知置为已读，不触碰其他/后续新通知 */
  private markSnapshotRead(userId: number, notificationIds: number[]): void {
    if (userId !== this.user.id || notificationIds.length === 0) {
      return;
    }
    const next: NotificationItem[] = [];
    for (let i = 0; i < this.notificationItems.length; i++) {
      const cur: NotificationItem = this.notificationItems[i];
      if (cur.user_id === userId && cur.is_read === 0 && notificationIds.indexOf(cur.id) >= 0) {
        next.push({
          id: cur.id, user_id: cur.user_id, hazard_id: cur.hazard_id, type: cur.type,
          content: cur.content, is_read: 1, created_at: cur.created_at
        });
      } else {
        next.push(cur);
      }
    }
    this.applyNotifications(next, userId);
  }

  private handleLogin(result: LoginResult): void {
    const u: UserInfo = result.user;
    setAuthToken(result.token);
    this.user = u;
    this.loggedIn = true;
    this.page = PAGE_MAIN;
    this.showSensors = false;
    this.showAssistant = false;
    this.showRisk = false;
    this.showDrafts = false;
    this.mainTab = defaultTabOf(u.role);
    this.bindAccount(u.id);
    this.notificationItems = [];
    this.unread = 0;
    this.refreshInbox();
    SessionStore.save(this.ctx(), u, result.token, result.expires_at);
    this.consumePending();
  }

  private handleLogout(): void {
    // 先以当前令牌发起服务端吊销，再清除本机登录态（rawRequest 同步构建请求头）
    getRepository().logout().catch(() => {
    });
    this.clearLocalSession();
  }

  private handleAuthExpired(): void {
    if (!this.loggedIn || this.authExpiredHandling) {
      return;
    }
    this.authExpiredHandling = true;
    this.clearLocalSession();
    showToast(this.getUIContext(), '登录已失效，请重新登录');
    this.authExpiredHandling = false;
  }

  private clearLocalSession(): void {
    clearAuthToken();
    this.previewPath = '';
    this.assistantExecuting = false;
    this.loggedIn = false;
    this.user = emptyUser();
    this.page = PAGE_MAIN;
    this.showSensors = false;
    this.showAssistant = false;
    this.showRisk = false;
    this.showDrafts = false;
    this.mainTab = 'report';
    this.unread = 0;
    this.notificationItems = [];
    this.inboxLoading = false;
    this.inboxError = '';
    this.myReportsFilter = 'all';
    this.agentTaskTab = 'dispatched';
    this.detailId = 0;
    this.lastAccountId = 0;
    this.snapshotUserId = 0;
    this.sessionEpoch++;
    this.refreshVersion++;
    this.rectifyId = 0;
    this.reportDraft = null;
    this.resubmitId = 0;
    this.localDraftId = '';
    SessionStore.clear(this.ctx());
  }

  private handleTab(tab: string): void {
    this.page = PAGE_MAIN;
    this.showSensors = false;
    this.showAssistant = false;
    this.showRisk = false;
    this.mainTab = tab;
    if (tab !== 'report') {
      this.reportDraft = null;
      this.resubmitId = 0;
      this.localDraftId = '';
    }
    this.refreshInbox();
  }

  private handleOpenResult(res: CreateHazardResult): void {
    this.result = res;
    this.page = PAGE_RESULT;
    this.resubmitId = 0;
    this.localDraftId = '';
    this.refreshInbox();
  }

  /** 已退回事件「重新上报」：进入上报页并预填原文（复用同一事件 id） */
  private handleResubmit(id: number): void {
    this.resubmitId = id;
    this.localDraftId = '';
    this.reportDraft = null;
    this.showSensors = false;
    this.showAssistant = false;
    this.showRisk = false;
    this.page = PAGE_MAIN;
    this.mainTab = 'report';
  }

  private handleOpenDetail(id: number, from: string): void {
    this.detailId = id;
    this.detailFrom = from;
    this.showSensors = false;
    this.showAssistant = false;
    this.showRisk = false;
    this.page = PAGE_DETAIL;
    this.refreshInbox();
  }

  private handleBackFromResult(): void {
    this.page = PAGE_MAIN;
    this.mainTab = this.user.role === 'agent' ? 'tasks' : 'my';
    this.reportDraft = null;
    this.resubmitId = 0;
    this.localDraftId = '';
    this.refreshInbox();
  }

  private handleAgain(): void {
    this.page = PAGE_MAIN;
    this.mainTab = 'report';
    this.reportDraft = null;
    this.resubmitId = 0;
    this.localDraftId = '';
  }

  private handleBackFromDetail(): void {
    if (this.detailFrom === PAGE_RESULT) {
      this.page = PAGE_RESULT;
    } else {
      this.page = PAGE_MAIN;
      this.refreshInbox();
    }
  }

  private handleOpenRectify(id: number): void {
    this.rectifyId = id;
    this.page = PAGE_RECTIFY;
  }

  @Builder
  mainScreen() {
    if (this.mainTab === 'messages') {
      MessagePage({
        user: this.user, unread: this.unread, items: this.notificationItems,
        loading: this.inboxLoading, errorMsg: this.inboxError,
        onTab: (tab: string) => {
          this.handleTab(tab);
        },
        onOpenDetail: (id: number) => {
          this.handleOpenDetail(id, PAGE_MAIN);
        },
        onRetry: () => {
          this.refreshInbox();
        }
      })
    } else if (this.mainTab === 'profile') {
        ProfilePage({
          user: this.user, unread: this.unread,
          onTab: (tab: string) => {
            this.handleTab(tab);
          },
          onSwitchRole: () => {
            this.handleLogout();
          },
          onOpenSensors: () => {
            this.showSensors = true;
          },
          onOpenRisk: () => {
            this.showRisk = true;
          },
          onOpenDrafts: () => {
            this.showDrafts = true;
          }
        })
    } else if (this.user.role === 'agent') {
      TaskListPage({
        user: this.user, unread: this.unread,
        unreadHazardIds: this.unreadHazardIds(),
        initialTab: this.agentTaskTab,
        onRefreshInbox: () => {
          this.refreshInbox();
        },
        onTab: (tab: string) => {
          this.handleTab(tab);
        },
        onTaskTabChange: (t: string) => {
          this.agentTaskTab = t;
        },
        onOpenDetail: (id: number) => {
          this.handleOpenDetail(id, PAGE_MAIN);
        }
      })
    } else if (this.mainTab === 'my') {
      MyReportsPage({
        user: this.user, unread: this.unread,
        unreadHazardIds: this.unreadHazardIds(),
        initialFilter: this.myReportsFilter,
        onRefreshInbox: () => {
          this.refreshInbox();
        },
        onOpenRisk: () => { this.showRisk = true; },
        onTab: (tab: string) => {
          this.handleTab(tab);
        },
        onFilterChange: (f: string) => {
          this.myReportsFilter = f;
        },
        onOpenDetail: (id: number) => {
          this.handleOpenDetail(id, PAGE_MAIN);
        },
        onResubmit: (id: number) => {
          this.handleResubmit(id);
        }
      })
    } else {
      ReportPage({
        previewPath: $previewPath,
        user: this.user, unread: this.unread, draft: this.reportDraft,
        resubmitId: this.resubmitId, localDraftId: this.localDraftId,
        onOpenResult: (res: CreateHazardResult) => {
          this.handleOpenResult(res);
        },
        onTab: (tab: string) => {
          this.handleTab(tab);
        },
        onSwitchUser: () => {
          this.handleLogout();
        }
      })
    }
  }

  build() {
    Stack({ alignContent: Alignment.BottomEnd }) {
      if (this.booting) {
        Column({ space: 12 }) {
          LoadingProgress().width(40).height(40).color(Theme.PRIMARY)
          Text('校园隐患随手拍').fontSize(15).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT2)
        }
        .width('100%').height('100%').justifyContent(FlexAlign.Center).backgroundColor(Theme.BG)
      } else if (!this.loggedIn) {
        LoginPage({
          onLogin: (result: LoginResult) => {
            this.handleLogin(result);
          }
        })
      } else if (this.showSensors) {
        SensorMonitorPage({
          user: this.user,
          onBack: () => {
            this.showSensors = false;
            this.refreshInbox();
          },
          onOpenReport: (draft: ReportDraft) => {
            this.reportDraft = draft;
            this.showSensors = false;
            this.page = PAGE_MAIN;
            this.mainTab = 'report';
          }
        })
      } else if (this.showRisk) {
        RiskAlertPage({
          user: this.user,
          onBack: () => {
            this.showRisk = false;
            this.refreshInbox();
          },
          onOpenHazard: (id: number) => {
            this.showRisk = false;
            this.handleOpenDetail(id, 'risk');
          }
        })
      } else if (this.showDrafts) {
        DraftBoxPage({
          user: this.user,
          onBack: () => {
            this.showDrafts = false;
            this.refreshInbox();
          },
          onEdit: (draft: LocalDraft) => {
            this.reportDraft = {
              description: draft.description, buildingName: draft.buildingName, location: draft.location
            };
            this.resubmitId = 0;
            this.localDraftId = draft.id;
            this.showDrafts = false;
            this.page = PAGE_MAIN;
            this.mainTab = 'report';
          }
        })
      } else if (this.page === PAGE_RESULT) {
        ResultPage({
          result: this.result, user: this.user,
          onBack: () => {
            this.handleBackFromResult();
          },
          onOpenDetail: (id: number) => {
            this.handleOpenDetail(id, PAGE_RESULT);
          },
          onAgain: () => {
            this.handleAgain();
          }
        })
      } else if (this.page === PAGE_DETAIL) {
        HazardDetailPage({
          previewPath: $previewPath,
          user: this.user, hazardId: this.detailId,
          onBack: () => {
            this.handleBackFromDetail();
          },
          onOpenRectify: (id: number) => {
            this.handleOpenRectify(id);
          },
          onOpenDetail: (id: number) => {
            this.handleOpenDetail(id, this.detailFrom);
          },
          onResubmit: (id: number) => {
            this.handleResubmit(id);
          },
          onWithdrawn: () => {
            this.page = PAGE_MAIN;
            this.mainTab = this.user.role === 'agent' ? 'tasks' : 'my';
            this.refreshInbox();
          },
          onChanged: () => {
            this.refreshInbox();
          },
          onLoaded: (detail: HazardDetail) => {
            this.onDetailLoaded(detail);
          }
        })
      } else if (this.page === PAGE_RECTIFY) {
        RectifyPage({
          previewPath: $previewPath,
          user: this.user, hazardId: this.rectifyId,
          onDone: () => {
            this.page = PAGE_DETAIL;
            this.refreshInbox();
          },
          onBack: () => {
            this.page = PAGE_DETAIL;
          }
        })
      } else {
        // 保留上报表单实例；其他列表在助手执行操作后重新加载。
        if (this.mainTab === 'report' || !this.showAssistant) {
          Column() {
            this.mainScreen()
          }.width('100%').height('100%').visibility(this.showAssistant ? Visibility.Hidden : Visibility.Visible)
        }
        if (this.showAssistant) {
          AiAssistantPage({
            user: this.user,
            onExecutionChange: (busy: boolean) => {
              this.assistantExecuting = busy;
            },
            onChanged: () => {
              this.refreshInbox();
            },
            onBack: () => {
              this.showAssistant = false;
              this.refreshInbox();
            }
          })
        }
      }

      // AI 助手悬浮球：仅主界面显示；覆盖在页面之上，空白区域不拦截点击
      if (this.loggedIn && this.page === PAGE_MAIN && !this.showSensors && !this.showRisk &&
        !this.showDrafts && !this.showAssistant && this.previewPath.length === 0) {
        AssistantBall({
          onOpen: () => {
            this.showAssistant = true;
          }
        })
      }
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
