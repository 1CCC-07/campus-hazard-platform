import { common } from '@kit.AbilityKit';
import {
  AiResult, Hazard, HazardDetail, HazardImage, LocalDraft, RectifyHistoryItem, TimelineEvent, UploadDraftFile,
  ReviewItem, UserInfo, emptyAi, emptyHazardDetail, emptyUser, rectifyHistoryOf
} from '../../domain/models';
import { resolveImageUrl } from '../../common/Config';
import { categoryLabel, PRIORITY_KEYS, priorityColor, priorityLabel, prioritySoft } from '../../domain/dictionary';
import { Theme } from '../../ui/theme';
import { formatTime, nowIsoLocal } from '../../ui/format';
import { showToast } from '../../ui/AppToast';
import { AiCard } from '../../ui/AiCard';
import { PhotoGrid } from '../../ui/PhotoGrid';
import { PhotoPreview } from '../../ui/PhotoPreview';
import { TimelineItem } from '../../ui/TimelineItem';
import { SeverityTag } from '../../ui/SeverityTag';
import { StatusTag } from '../../ui/StatusTag';
import { PriorityTag } from '../../ui/PriorityTag';
import { EmptyView } from '../../ui/EmptyView';
import { ConfirmDialog } from '../../ui/ConfirmDialog';
import { HazardDetailState } from './HazardDetailState';
import { DispatchSheet, RejectSheet, ReturnSheet } from './DetailSheets';
import { DetailActionBar } from './DetailActionBar';
import { CommentComposer } from './CommentComposer';
import { ReporterDetail } from './ReporterDetail';
import { RectifyCompare } from './RectifyCompare';
import { getRepository } from '../../data/repository';
import { DraftStore } from '../../app/DraftStore';
/**
 * 事件详情页（三角色共用）：信息 / 照片 / AI 决策 / 时间轴 / 评论 / 操作栏 / 派单与驳回弹层。
 * 审核角色（主管/管理员）在待验收或有历次整改提交时使用精简审核视图：事件信息 + 整改对比 + 必要照片，
 * AI 研判 / 时间轴 / 补充说明 / 优先级 / 复核入口收进默认折叠的“更多信息”。
 */
@Component
export struct HazardDetailPage {
  @Prop user: UserInfo = emptyUser();
  @Prop @Watch('onHazardIdChanged') hazardId: number = 0;
  onBack: () => void = () => {
  };
  onOpenRectify: (id: number) => void = () => {
  };
  onOpenDetail: (id: number) => void = () => {
  };
  onResubmit: (id: number) => void = () => {
  };
  onWithdrawn: () => void = () => {
  };
  onChanged: () => void = () => {
  };
  onLoaded: (detail: HazardDetail) => void = () => {
  };
  @State epoch: number = 0;
  @State dataVersion: number = 0;
  @State showReject: boolean = false;
  @State showReturn: boolean = false;
  @State showWithdraw: boolean = false;
  @Link previewPath: string;
  @State previewCaption: string = '';
  @State showDispatch: boolean = false;
  @State detail: HazardDetail | null = null;
  @State loading: boolean = true;
  @State errorMsg: string = '';
  @State busy: boolean = false;
  @State agents: UserInfo[] = [];
  @State showReview: boolean = false;
  @State reviewReason: string = '';
  /** 审核精简视图的“更多信息”展开状态：默认收起（AI 研判/优先级/复核入口/时间轴/补充说明） */
  @State moreExpanded: boolean = false;
  private state: HazardDetailState = new HazardDetailState();
  aboutToAppear(): void {
    this.state.init(this.user);
    this.load(true);
    this.loadReviews();
  }
  aboutToDisappear(): void {
    this.state.cancelLoad();
  }
  onHazardIdChanged(): void {
    this.state.detail = null;
    this.detail = null;
    this.moreExpanded = false;
    this.load(true);
    this.loadReviews();
  }
  private loadReviews(): void {
    this.state.loadOwnReviews().then((loaded: boolean) => {
      if (loaded) {
        this.applyState();
        this.epoch = this.epoch + 1;
      }
    });
  }
  private ctx(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }
  private applyState(): void {
    this.detail = this.state.detail;
    this.loading = this.state.loading;
    this.errorMsg = this.state.errorMsg;
    this.busy = this.state.busy;
    this.agents = this.state.agents;
    this.dataVersion = this.dataVersion + 1;
  }
  private load(showLoading: boolean): void {
    if (showLoading) {
      this.loading = true;
    }
    const requestedId: number = this.hazardId;
    this.state.load(this.ctx(), requestedId, showLoading).then((loaded: boolean) => {
      if (this.hazardId !== requestedId) {
        return;
      }
      this.applyState();
      this.epoch = this.epoch + 1;
      if (loaded && this.errorMsg.length === 0 && this.state.detail !== null &&
        this.state.detail.hazard.id === requestedId) {
        this.onLoaded(this.state.detail);
      }
    });
  }
  private d(): HazardDetail {
    return this.detail !== null ? this.detail : emptyHazardDetail();
  }
  private beforeImages(): HazardImage[] {
    return this.d().images.filter((img: HazardImage) => img.kind === 'before');
  }
  private afterImages(): HazardImage[] {
    return this.d().images.filter((img: HazardImage) => img.kind === 'after');
  }
  private openDispatch(): void {
    this.showDispatch = true;
    if (this.agents.length === 0) {
      this.state.loadAgents().then(() => {
        this.applyState();
      });
    }
  }
  private confirmDispatch(assigneeId: number, hours: number, remark: string): void {
    if (assigneeId <= 0) {
      showToast(this.getUIContext(), '请选择处置人');
      return;
    }
    if (hours < 1 || hours > 720) {
      showToast(this.getUIContext(), '处置时限需为 1–720 的整数');
      return;
    }
    this.state.dispatch(this.ctx(), this.hazardId, assigneeId, this.state.agentDept(assigneeId), hours, remark)
      .then(() => {
        this.applyState();
        this.showDispatch = false;
        showToast(this.getUIContext(), '已派单，处置人将收到任务通知');
        this.onChanged();
      }).catch((err: Error) => {
        showToast(this.getUIContext(), err.message);
      });
  }
  private doAccept(): void {
    this.state.accept(this.ctx(), this.hazardId).then(() => {
      this.applyState();
      showToast(this.getUIContext(), '接单成功，请尽快处置');
      this.onChanged();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }
  private doReview(decision: string, remark: string): void {
    this.state.review(this.ctx(), this.hazardId, decision, remark).then(() => {
      this.applyState();
      showToast(this.getUIContext(), decision === 'pass' ? '验收通过，事件已归档' : '已驳回，等待处置人重新整改');
      this.onChanged();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }
  private confirmReject(remark: string): void {
    if (remark.length === 0) {
      showToast(this.getUIContext(), '请填写驳回原因');
      return;
    }
    this.showReject = false;
    this.doReview('reject', remark);
  }
  private doReturn(reason: string): void {
    this.state.returnForSupplement(this.ctx(), this.hazardId, reason).then(() => {
      this.showReturn = false;
      this.applyState();
      showToast(this.getUIContext(), '已退回，等待上报人补充后重新上报');
      this.onChanged();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }

  /** 撤回：保留 -> 写入本机草稿箱；不保留 -> 直接丢弃 */
  private doWithdraw(keepDraft: boolean): void {
    const hazard: Hazard = this.d().hazard;
    const beforeImages: HazardImage[] = this.beforeImages();
    this.showWithdraw = false;
    this.state.withdraw(this.ctx(), this.hazardId).then(() => {
      if (keepDraft) {
        const photos: UploadDraftFile[] = [];
        for (let i = 0; i < beforeImages.length; i++) {
          photos.push({
            uri: resolveImageUrl(beforeImages[i].file_path),
            name: 'draft_photo_' + beforeImages[i].id.toString() + '.jpg'
          });
        }
        const draft: LocalDraft = {
          id: 'draft-' + hazard.id.toString() + '-' + Date.now().toString(),
          description: hazard.description,
          buildingName: hazard.building_name,
          location: hazard.location_detail,
          photos: photos,
          reason: '撤回保留的草稿',
          savedAt: nowIsoLocal(),
          userId: this.user.id
        };
        DraftStore.save(this.ctx(), draft).then(() => {
          showToast(this.getUIContext(), '已撤回，草稿已保存到本机草稿箱');
          this.onWithdrawn();
        });
      } else {
        showToast(this.getUIContext(), '已撤回上报');
        this.onWithdrawn();
      }
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }
  @Builder
  header() {
    Row() {
      SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回')
        .onClick(() => {
          this.onBack();
        })
      Text('事件详情').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('刷新')
        .onClick(() => {
          this.load(false);
        })
    }
    .width('100%').height(48).padding({ left: 8, right: 8 })
    .backgroundColor(Theme.CARD)
    .shadow({ radius: 20, color: Theme.SHADOW_STRONG, offsetY: 4 })
    .border({ width: { bottom: 1 }, color: Theme.LINE })
    .zIndex(1)
  }

  /** 权限判定：主管（非超管）隐藏整张 AI 研判/决策卡片 */
  private hideAiCard(): boolean {
    return this.state.isSupervisorOnly() || this.reporterOnly();
  }

  /** 处置人接单前精简视图 */
  private acceptOnly(): boolean {
    const h: Hazard = this.d().hazard;
    return this.user.role === 'agent' && h.status === 'dispatched' && h.assignee_id === this.user.id;
  }

  /** 上报人专用简洁视图：不复用三角色详情的内容分区 */
  private reporterOnly(): boolean {
    return this.user.role === 'reporter';
  }

  /**
   * 审核精简视图：审核角色（主管 / 管理员 / 超管，纯复核员不算）且
   * 待验收（reviewing）或已有 >=2 次整改提交。先读 @State detail 注册刷新依赖。
   */
  private reviewMode(): boolean {
    const detail: HazardDetail = this.d();
    return detail.hazard.id > 0 && this.state.isReviewMode();
  }

  /** 历次整改提交（旧后端缺失 rectify_history 时返回空数组） */
  private rectifyHistory(): RectifyHistoryItem[] {
    return rectifyHistoryOf(this.d());
  }

  /** 整改对比卡：审核精简视图 + 至少两次提交（length < 2 或旧后端无字段时不显示） */
  private compareVisible(): boolean {
    const history: RectifyHistoryItem[] = this.rectifyHistory();
    return this.reviewMode() && history.length >= 2;
  }

  /** 审核精简视图是否展示现场照片卡：有对比卡时只保留整改前照片（整改后已在对比卡逐版本展示） */
  private reviewImagesVisible(): boolean {
    const detail: HazardDetail = this.d();
    if (!this.reviewMode()) {
      return detail.images.length > 0;
    }
    if (this.compareVisible()) {
      return this.beforeImages().length > 0;
    }
    return detail.images.length > 0;
  }

  /** 时间轴数据源：审核精简视图过滤 AI 分类 / 自动派单引擎事件；其它场景保持原时间轴 */
  private timelineSource(): TimelineEvent[] {
    const events: TimelineEvent[] = this.d().timeline;
    return this.reviewMode() ? this.state.reviewTimeline() : events;
  }

  /**
   * 审核精简视图的复核入口：与 Web 审核视图口径一致——
   * 闭环事件（closed / merged / withdrawn）或无 AI 结果时不再提供“申请人工复核”。
   */
  private reviewRequestVisible(): boolean {
    const detail: HazardDetail = this.d();
    if (!this.state.canRequestReviewNow()) {
      return false;
    }
    const status: string = detail.hazard.status;
    if (status === 'closed' || status === 'merged' || status === 'withdrawn') {
      return false;
    }
    return detail.ai_result !== null;
  }

  private reviewRequests(): ReviewItem[] {
    return this.state.pendingMyReviews();
  }

  private doWithdrawReview(reviewId: number): void {
    this.state.withdrawReviewRequest(reviewId).then(() => {
      this.applyState();
      this.epoch = this.epoch + 1;
      showToast(this.getUIContext(), '复核申请已撤回');
      this.onChanged();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }

  /** 本人上报不能撤回时的原因（已接单/多人主单），显示在底部操作栏而不是静默隐藏 */
  private withdrawHint(): string {
    return this.state.withdrawHintNow();
  }

  /** 管理角色本人上报的回避提示：按钮隐藏时说明原因 */
  private selfReviewNotice(): string {
    const h: Hazard = this.d().hazard;
    if (h.reporter_id !== this.user.id) {
      return '';
    }
    if (h.status === 'reviewing') {
      return '本人上报的事件不能自行验收，请由其他主管或管理员验收。';
    }
    if (h.status === 'pending' || h.status === 'dispatched') {
      return '本人上报的事件不能自行退回补充，请由其他主管或管理员处理。';
    }
    return '';
  }

  /**
   * “更多信息”收起时的提示：只做中性说明，不列出被收起的小节名称，
   * 保证审核默认视图不出现时间轴 / 补充说明 / AI 研判等字样。
   */
  private moreHint(): string {
    return '审核辅助信息已收起，点击展开查看';
  }

  /**
   * 本人待处理复核申请卡片（申请人可撤回；本人上报的工单不会出现可审批按钮）。
   */
  @Builder
  pendingReviewCard() {
    if (this.reviewRequests().length > 0) {
      Column({ space: 8 }) {
        Row({ space: 6 }) {
          Row().width(3).height(15).backgroundColor(Theme.PRIMARY).borderRadius(2)
          Text('人工复核申请').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
          Blank()
          Text('待处理').fontSize(12).fontColor(Theme.PRIMARY)
        }
        .width('100%').alignItems(VerticalAlign.Center)
        ForEach(this.reviewRequests(), (review: ReviewItem) => {
          Column({ space: 6 }) {
            Text(review.reason.length > 0 ? review.reason : '对事件研判或处置结论申请人工复核')
              .fontSize(13).fontColor(Theme.TEXT2).lineHeight(20).width('100%')
            Button('撤回复核申请').height(38).width('100%').fontSize(13).fontWeight(FontWeight.Medium)
              .fontColor(Theme.HIGH).backgroundColor(Theme.HIGH_SOFT).borderRadius(10).enabled(!this.busy)
              .onClick(() => {
                this.doWithdrawReview(review.id);
              })
          }.width('100%').alignItems(HorizontalAlign.Start)
        }, (review: ReviewItem) => review.id.toString() + '_' + review.status)
      }
      .width('100%').padding(16).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
      .border({ width: 1, color: Theme.LINE })
      .alignItems(HorizontalAlign.Start)
    }
  }

  /** 卡片分组标题：左侧色条 + 标题 + 右侧计数，提升标题层级区分度 */
  @Builder
  sectionTitle(title: string, trailing: string) {
    Row({ space: 7 }) {
      Row().width(3).height(15).backgroundColor(Theme.PRIMARY).borderRadius(2)
      Text(title).fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      if (trailing.length > 0) {
        Text(trailing).fontSize(12).fontColor(Theme.TEXT3)
      }
    }
    .width('100%').alignItems(VerticalAlign.Center)
  }
  private assigneeText(): string {
    const name: string = this.d().hazard.assignee_name ?? '待派单';
    const dept: string = this.d().hazard.department ?? '';
    return dept.length > 0 ? name + ' · ' + dept : name;
  }
  private deadlineText(): string {
    return this.d().hazard.deadline_hours.toString() + ' 小时 · 截止 ' +
      formatTime(this.d().hazard.deadline_at);
  }
  private locationText(): string {
    const detail: string = this.d().hazard.location_detail;
    return detail.length > 0 ? this.d().hazard.building_name + ' · ' + detail : this.d().hazard.building_name;
  }
  private hasSla(): boolean {
    const r: number | undefined = this.d().hazard.remaining_hours;
    return r !== undefined && r !== null && this.d().hazard.status !== 'closed' &&
      this.d().hazard.status !== 'merged';
  }
  private slaText(): string {
    const r: number = this.d().hazard.remaining_hours ?? 0;
    if (r < 0) {
      return '已超时 ' + Math.abs(Math.round(r)).toString() + ' 小时';
    }
    if (r < 1) {
      return '剩余不足 1 小时';
    }
    return '剩余 ' + Math.round(r).toString() + ' 小时';
  }
  private slaColor(): Resource {
    const r: number = this.d().hazard.remaining_hours ?? 0;
    if (r < 0) {
      return Theme.HIGH;
    }
    if (r < 4) {
      return Theme.MEDIUM;
    }
    return Theme.LOW;
  }
  private slaSoft(): Resource {
    const r: number = this.d().hazard.remaining_hours ?? 0;
    if (r < 0) {
      return Theme.HIGH_SOFT;
    }
    if (r < 4) {
      return Theme.MEDIUM_SOFT;
    }
    return Theme.LOW_SOFT;
  }
  private submitReview(): void {
    const reason: string = this.reviewReason.trim().length > 0 ? this.reviewReason.trim() : '对 AI 研判与处置结论存疑，申请人工复核';
    getRepository().requestReview(this.user.id, this.hazardId, reason).then(() => {
      this.showReview = false;
      this.reviewReason = '';
      showToast(this.getUIContext(), '已提交人工复核申请');
      this.load(false);
      this.loadReviews();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }

  /** 管理角色在普通详情中也提供人工复核入口（与审核精简视图统一口径） */
  /** 调整优先级：当前值不重复提交；成功后刷新详情并通知外层，失败仅 toast 不阻塞 */
  private doSetPriority(priority: string): void {
    if (this.state.busy || priority === this.state.currentPriority()) {
      return;
    }
    this.state.setPriority(this.ctx(), this.hazardId, priority, '').then(() => {
      this.applyState();
      this.epoch = this.epoch + 1;
      showToast(this.getUIContext(), '优先级已调整为「' + priorityLabel(priority) + '」');
      this.onChanged();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }
  /** 优先级调整控件：普通详情直接展示；审核精简视图移入“更多信息”默认收起 */
  @Builder
  priorityEditor() {
    Row({ space: 6 }) {
      Text('调整优先级').fontSize(12).fontColor(Theme.TEXT3)
      ForEach(PRIORITY_KEYS, (key: string) => {
        Text(priorityLabel(key))
          .fontSize(12)
          .fontWeight(key === this.state.currentPriority() ? FontWeight.Medium : FontWeight.Regular)
          .fontColor(key === this.state.currentPriority() ? priorityColor(key) : Theme.TEXT2)
          .backgroundColor(key === this.state.currentPriority() ? prioritySoft(key) : Theme.FILL)
          .padding({ left: 8, right: 8, top: 3, bottom: 3 })
          .borderRadius(8)
          .border({ width: 1, color: key === this.state.currentPriority() ? priorityColor(key) : Theme.LINE })
          .onClick(() => {
            this.doSetPriority(key);
          })
      }, (key: string) => key + '_' + this.dataVersion.toString())
    }
    .width('100%').alignItems(VerticalAlign.Center)
  }
  @Builder
  infoCard() {
    Column({ space: 9 }) {
      Row({ space: 10 }) {
        StatusTag({
          status: this.d().hazard.status,
          rectifyRejected: this.d().hazard.rectify_rejected === true,
          fontSize: 14
        })
        SeverityTag({ severity: this.d().hazard.severity })
        Text(categoryLabel(this.d().hazard.category)).fontSize(13).fontColor(Theme.TEXT2)
        Blank()
        if (this.d().hazard.report_count > 1) {
          Text(this.d().hazard.report_count.toString() + ' 人上报').fontSize(13).fontColor(Theme.TEXT3)
        }
      }.width('100%')
      Text(this.d().hazard.title).fontSize(21).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).width('100%').lineHeight(29)
      Row({ space: 7 }) {
        Row().width(6).height(6).backgroundColor(Theme.PRIMARY).borderRadius(3).margin({ top: 7 })
        Text(this.locationText()).fontSize(14.5).fontColor(Theme.TEXT2).layoutWeight(1)
      }.width('100%').alignItems(VerticalAlign.Top)
      Row({ space: 8 }) {
        Text(this.d().hazard.code + ' · ' + formatTime(this.d().hazard.created_at))
          .fontSize(12.5).fontColor(Theme.TEXT3).layoutWeight(1)
        PriorityTag({
          priority: this.d().hazard.priority ?? '',
          severity: this.d().hazard.severity,
          fontSize: 12,
          withPrefix: true
        })
      }.width('100%').alignItems(VerticalAlign.Center)
      if (!this.acceptOnly() && !this.reviewMode() && this.state.canSetPriorityNow()) {
        this.priorityEditor()
      }
      if (this.d().hazard.description !== this.d().hazard.title) {
        Text(this.d().hazard.description).fontSize(15).fontColor(Theme.TEXT).lineHeight(23).width('100%')
          .padding({ left: 11, right: 11, top: 9, bottom: 9 })
          .backgroundColor(Theme.FILL).borderRadius(10)
      }
      Divider().color(Theme.LINE).margin({ top: 8, bottom: 6 })
      Row({ space: 8 }) {
        Text('上报人').fontSize(12.5).fontColor(Theme.TEXT3).width(56)
        Text(this.d().hazard.reporter_name).fontSize(13).fontColor(Theme.TEXT2)
          .lineHeight(19).layoutWeight(1)
      }
      .width('100%').alignItems(VerticalAlign.Top)
      Row({ space: 8 }) {
        Text('处置人').fontSize(12.5).fontColor(Theme.TEXT3).width(56)
        Text(this.assigneeText()).fontSize(13).fontColor(Theme.TEXT2).lineHeight(19).layoutWeight(1)
      }
      .width('100%').alignItems(VerticalAlign.Top)
      Row({ space: 8 }) {
        Text('处置时限').fontSize(12.5).fontColor(Theme.TEXT3).width(56)
        Text(this.deadlineText()).fontSize(13)
          .fontColor(this.state.isOverdueNow() ? Theme.HIGH : Theme.TEXT2)
          .fontWeight(this.state.isOverdueNow() ? FontWeight.Medium : FontWeight.Regular)
          .lineHeight(19).layoutWeight(1)
      }
      .width('100%').alignItems(VerticalAlign.Top)
      if (this.hasSla()) {
        Row({ space: 8 }) {
          Text('时效').fontSize(12.5).fontColor(Theme.TEXT3).width(56)
          Text(this.slaText()).fontSize(12).fontWeight(FontWeight.Medium)
            .fontColor(this.slaColor()).backgroundColor(this.slaSoft())
            .padding({ left: 8, right: 8, top: 3, bottom: 3 }).borderRadius(8)
        }
        .width('100%').alignItems(VerticalAlign.Center)
      }
      if (this.d().hazard.closed_at !== null) {
        Row({ space: 8 }) {
          Text('归档时间').fontSize(12.5).fontColor(Theme.TEXT3).width(56)
          Text(formatTime(this.d().hazard.closed_at ?? '')).fontSize(13).fontColor(Theme.TEXT2)
            .lineHeight(19).layoutWeight(1)
        }
        .width('100%').alignItems(VerticalAlign.Top)
      }
    }
    .width('100%').padding(16).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 3 })
    .alignItems(HorizontalAlign.Start)
  }
  @Builder
  imagesCard() {
    Column({ space: 12 }) {
      if (this.compareVisible()) {
        // 审核精简视图已由对比卡逐版本展示整改后照片，这里只保留整改前现场照片
        this.sectionTitle('现场照片', '整改前 ' + this.beforeImages().length.toString() + ' 张')
        PhotoGrid({
          label: '整改前', images: this.beforeImages(), version: this.dataVersion,
          onPreview: (path: string, caption: string) => {
            this.previewPath = path;
            this.previewCaption = caption;
          }
        })
      } else {
        this.sectionTitle('现场照片', '共 ' + this.d().images.length.toString() + ' 张')
        if (this.beforeImages().length > 0) {
          PhotoGrid({
            label: '整改前', images: this.beforeImages(), version: this.dataVersion,
            onPreview: (path: string, caption: string) => {
              this.previewPath = path;
              this.previewCaption = caption;
            }
          })
        }
        if (this.afterImages().length > 0) {
          PhotoGrid({
            label: '整改后', images: this.afterImages(), version: this.dataVersion,
            onPreview: (path: string, caption: string) => {
              this.previewPath = path;
              this.previewCaption = caption;
            }
          })
        }
      }
    }
    .width('100%').padding(16).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 3 })
    .alignItems(HorizontalAlign.Start)
  }
  @Builder
  timelineCard() {
    Column({ space: 2 }) {
      Row({ space: 7 }) {
        Row().width(3).height(15).backgroundColor(Theme.PRIMARY).borderRadius(2)
        Text(this.reviewMode() ? '处置与审核记录' : '处置进度')
          .fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        Text(this.timelineSource().length.toString() + ' 条记录').fontSize(12).fontColor(Theme.TEXT3)
      }
      .width('100%').margin({ bottom: 10 })
      .alignItems(VerticalAlign.Center)
      if (this.timelineSource().length === 0) {
        Text(this.reviewMode() ? '暂无审核相关记录' : '暂无处置记录')
          .fontSize(13).fontColor(Theme.TEXT3).width('100%').padding({ top: 8, bottom: 8 })
      } else {
        ForEach(this.timelineSource(), (event: TimelineEvent, index: number) => {
          TimelineItem({ event: event, isLast: index === this.timelineSource().length - 1 })
        }, (event: TimelineEvent, index: number) => event.id.toString() + '_' + index.toString())
      }
    }
    .width('100%').padding(16).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 3 })
    .alignItems(HorizontalAlign.Start)
  }
  /** 人工复核入口：纯复核员不可见（由 state.canRequestReviewNow() 判定）；主管可见（向上级请求帮助） */
  @Builder
  reviewCard() {
    Column({ space: 10 }) {
      Row({ space: 6 }) {
        Row().width(3).height(15).backgroundColor(Theme.PRIMARY).borderRadius(2)
        Text('人工复核').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        if (this.hideAiCard()) {
          Text('向上级请求帮助').fontSize(12).fontColor(Theme.TEXT3)
        }
      }
      .width('100%').alignItems(VerticalAlign.Center)
      Text(this.hideAiCard()
        ? '如对事件研判或处置结论有疑问，可向上级申请人工复核。'
        : '研判建议仅供参考，如有疑问可提交人工复核。')
        .fontSize(12.5).fontColor(Theme.TEXT2).lineHeight(19).width('100%')
      if (this.showReview) {
        TextInput({ text: this.reviewReason, placeholder: '简要说明你的疑问（可选）' })
          .caretColor(Theme.PRIMARY).fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3)
          .height(42).backgroundColor(Theme.CARD).borderRadius(Theme.RADIUS_SM)
          .border({ width: 1, color: Theme.LINE })
          .onChange((v: string) => {
            this.reviewReason = v;
          })
        Row({ space: 10 }) {
          Button('取消').height(40).layoutWeight(1).fontSize(14)
            .backgroundColor(Theme.CARD).fontColor(Theme.TEXT2).borderRadius(10)
            .border({ width: 1, color: Theme.LINE })
            .onClick(() => {
              this.showReview = false;
            })
          Button('提交复核').height(40).layoutWeight(1).fontSize(14).fontWeight(FontWeight.Medium)
            .backgroundColor(Theme.PRIMARY).fontColor(Theme.CARD).borderRadius(10)
            .onClick(() => {
              this.submitReview();
            })
        }
        .width('100%')
      } else {
        Button(this.hideAiCard() ? '申请人工复核（向上级请求帮助）' : '对 AI 结论存疑？发起人工复核')
          .height(42).width('100%').fontSize(14).fontWeight(FontWeight.Medium)
          .backgroundColor(Theme.CARD).fontColor(Theme.PRIMARY).borderRadius(10)
          .border({ width: 1, color: Theme.PRIMARY })
          .onClick(() => {
            this.showReview = true;
          })
      }
    }
    .width('100%').padding(16).backgroundColor(Theme.PRIMARY_SOFT).borderRadius(Theme.CARD_RADIUS)
    .alignItems(HorizontalAlign.Start)
  }
  /**
   * 审核精简视图的“更多信息”：默认收起。
   * 展开后：过滤 AI 分类与自动派单引擎后的时间轴、补充说明、优先级设置、人工复核入口、
   * AI 研判（主管永不显示，超管/管理员可展开查看）。
   */
  @Builder
  reviewMoreInfo() {
    Column({ space: 12 }) {
      Row({ space: 7 }) {
        Row().width(3).height(15).backgroundColor(Theme.TEXT3).borderRadius(2)
        Text('更多信息').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        Text(this.moreExpanded ? '收起' : '展开').fontSize(13).fontColor(Theme.PRIMARY)
      }
      .width('100%').alignItems(VerticalAlign.Center)
      .onClick(() => {
        this.moreExpanded = !this.moreExpanded;
      })
      if (!this.moreExpanded) {
        Text(this.moreHint()).fontSize(12).fontColor(Theme.TEXT3).width('100%').lineHeight(18)
      } else {
        this.timelineCard()
        CommentComposer({
          busy: this.busy,
          onSend: (content: string) => {
            this.publishComment(content);
          }
        })
        if (this.state.canSetPriorityNow()) {
          this.priorityEditor()
        }
        if (this.reviewRequestVisible()) {
          this.reviewCard()
        }
        if (!this.hideAiCard()) {
          AiCard({
            ai: this.d().ai_result !== null ? this.d().ai_result as AiResult : emptyAi(),
            hazard: this.d().hazard,
            ruleText: this.state.ruleText()
          })
        }
      }
    }
    .width('100%').padding(16).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 3 })
    .alignItems(HorizontalAlign.Start)
  }
  @Builder
  content() {
    if (this.reporterOnly()) {
      ReporterDetail({
        user: this.user,
        detail: this.d(),
        version: this.dataVersion,
        busy: this.busy,
        pendingReviews: this.reviewRequests(),
        onWithdrawReview: (reviewId: number) => {
          this.doWithdrawReview(reviewId);
        },
        onPreview: (path: string, caption: string) => {
          this.previewPath = path;
          this.previewCaption = caption;
        },
        onOpenDetail: (id: number) => {
          this.onOpenDetail(id);
        },
        onWithdraw: () => {
          this.showWithdraw = true;
        },
        onResubmit: () => {
          this.onResubmit(this.d().hazard.id);
        },
        onSend: (content: string) => {
          this.publishComment(content);
        }
      })
    } else {
      this.staffContent()
    }
  }
  @Builder
  staffContent() {
    Scroll() {
      Column({ space: 12 }) {
        if (this.d().hazard.merged_into_id !== null) {
          Row({ space: 8 }) {
            SymbolGlyph($r('sys.symbol.doc')).fontSize(18).fontColor([Theme.PRIMARY])
            Text('本条上报已合并到主事件 #' + (this.d().hazard.merged_into_id ?? 0).toString() + '，点击查看')
              .fontSize(13).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY).layoutWeight(1)
            SymbolGlyph($r('sys.symbol.chevron_right')).fontSize(15).fontColor([Theme.PRIMARY])
          }
          .width('100%').padding({ left: 14, right: 14, top: 11, bottom: 11 })
          .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(12)
          .onClick(() => {
            const mainId: number = this.d().hazard.merged_into_id ?? 0;
            if (mainId > 0) {
              this.onOpenDetail(mainId);
            }
          })
        }
        if (this.state.isOverdueNow()) {
          Row({ space: 8 }) {
            Text('!').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.HIGH)
            Text('该事件已超过处置时限，请优先督办处理').fontSize(13).fontWeight(FontWeight.Medium)
              .fontColor(Theme.HIGH).layoutWeight(1)
          }
          .width('100%').padding({ left: 14, right: 14, top: 11, bottom: 11 })
          .backgroundColor(Theme.HIGH_SOFT).borderRadius(12)
        }
        if (!this.acceptOnly() && this.state.canContinueRectify()) {
          Row({ space: 8 }) {
            SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(18).fontColor([Theme.PRIMARY])
            Column({ space: 2 }) {
              Text('上次整改被驳回，可继续上次整改').fontSize(13).fontWeight(FontWeight.Medium)
                .fontColor(Theme.PRIMARY)
              Text(this.state.lastRectify().reject_reason).fontSize(11.5).fontColor(Theme.TEXT3)
                .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis })
            }
            .alignItems(HorizontalAlign.Start).layoutWeight(1)
            Text('去整改 ›').fontSize(12.5).fontColor(Theme.PRIMARY)
          }
          .width('100%').padding({ left: 14, right: 14, top: 11, bottom: 11 })
          .alignItems(VerticalAlign.Top)
          .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(12)
          .onClick(() => {
            this.onOpenRectify(this.d().hazard.id);
          })
        }
        this.infoCard()
        if (!this.acceptOnly()) {
          this.pendingReviewCard()
        }
        if (this.selfReviewNotice().length > 0) {
          Text(this.selfReviewNotice()).fontSize(12.5).fontColor(Theme.TEXT3).lineHeight(19)
            .width('100%').padding({ left: 4, right: 4 })
        }
        if (this.withdrawHint().length > 0) {
          Text(this.withdrawHint()).fontSize(12.5).fontColor(Theme.TEXT3).lineHeight(19)
            .width('100%').padding({ left: 4, right: 4 })
        }
        if (this.acceptOnly()) {
          if (this.d().images.length > 0) {
            this.imagesCard()
          }
          // 处置人接单前：仅事件信息卡 + 现场照片 + 接单按钮，其余研判/进度/评论均隐藏
          Row({ space: 6 }) {
            SymbolGlyph($r('sys.symbol.info_circle')).fontSize(15).fontColor([Theme.TEXT3])
            Text('接单后可查看 AI 研判、处置进度与补充说明。')
              .fontSize(12.5).fontColor(Theme.TEXT3).layoutWeight(1)
          }
          .width('100%').padding({ left: 4, right: 4 }).alignItems(VerticalAlign.Top)
        } else if (this.reviewMode()) {
          // 审核精简视图：事件信息 → 整改对比（多轮时）→ 必要照片 → 更多信息（默认收起）
          if (this.compareVisible()) {
            RectifyCompare({
              history: this.rectifyHistory(),
              version: this.dataVersion,
              onPreview: (path: string, caption: string) => {
                this.previewPath = path;
                this.previewCaption = caption;
              }
            })
          }
          if (this.reviewImagesVisible()) {
            this.imagesCard()
          }
          this.reviewMoreInfo()
        } else {
          if (this.d().images.length > 0) {
            this.imagesCard()
          }
          if (!this.hideAiCard()) {
            AiCard({
              ai: this.d().ai_result !== null ? this.d().ai_result as AiResult : emptyAi(),
              hazard: this.d().hazard,
              ruleText: this.state.ruleText()
            })
          }
          if (this.state.canRequestReviewNow()) {
            this.reviewCard()
          }
          this.timelineCard()
          CommentComposer({
            busy: this.busy,
            onSend: (content: string) => {
              this.publishComment(content);
            }
          })
        }
      }
      .width('100%').padding({ left: 16, right: 16, top: 12, bottom: 20 })
    }
    .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
  }
  private publishComment(content: string): void {
    this.state.comment(this.ctx(), this.hazardId, content).then(() => {
      this.applyState();
      this.epoch = this.epoch + 1;
      showToast(this.getUIContext(), '补充说明已发布');
      this.onChanged();
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }
  build() {
    Stack() {
      Column() {
        this.header()
        if (this.loading) {
          Column({ space: 10 }) {
            LoadingProgress().width(32).height(32).color(Theme.PRIMARY)
            Text('正在加载事件详情…').fontSize(13).fontColor(Theme.TEXT3)
          }
          .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
        } else if (this.errorMsg.length > 0) {
          Column() {
            EmptyView({
              icon: '!', title: '加载失败', desc: this.errorMsg, actionText: '重新加载',
              onAction: () => {
                this.load(true);
              }
            })
          }
          .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
        } else if (this.detail !== null) {
          this.content()
          if (!this.reporterOnly() && this.acceptOnly()) {
            // 处置人接单前只出现“接单”一个动作（其余权限位强制关闭，避免误显示验收/派单等）
            DetailActionBar({
              canReview: false,
              canDispatch: false,
              canAccept: this.acceptOnly(),
              canRectify: false,
              canContinueRectify: false,
              canReturn: false,
              canResubmit: false,
              canWithdraw: false,
              isDispatched: true,
              busy: this.busy,
              onAccept: () => {
                this.doAccept();
              }
            })
          } else if (!this.reporterOnly() && this.state.hasAction()) {
            DetailActionBar({
              canReview: this.state.canReviewNow(),
              canDispatch: this.state.canDispatchNow(),
              canAccept: this.state.canAcceptNow(),
              canRectify: this.state.canRectifyNow(),
              canContinueRectify: this.state.canContinueRectify(),
              canReturn: this.state.canReturnNow(),
              canResubmit: this.state.canResubmitNow(),
              canWithdraw: this.state.canWithdrawNow(),
              isDispatched: this.d().hazard.status === 'dispatched',
              busy: this.busy,
              onReject: () => {
                this.showReject = true;
              },
              onPass: () => {
                this.doReview('pass', '');
              },
              onDispatch: () => {
                this.openDispatch();
              },
              onAccept: () => {
                this.doAccept();
              },
              onRectify: () => {
                this.onOpenRectify(this.d().hazard.id);
              },
              onReturn: () => {
                this.showReturn = true;
              },
              onResubmit: () => {
                this.onResubmit(this.d().hazard.id);
              },
              onWithdraw: () => {
                this.showWithdraw = true;
              }
            })
          }
        }
      }
      .width('100%').height('100%')
      if (this.showReject) {
        RejectSheet({
          busy: this.busy,
          onCancel: () => {
            this.showReject = false;
          },
          onConfirm: (remark: string) => {
            this.confirmReject(remark);
          }
        })
      }
      if (this.showReturn) {
        ReturnSheet({
          busy: this.busy,
          onCancel: () => {
            this.showReturn = false;
          },
          onConfirm: (reason: string) => {
            this.doReturn(reason);
          }
        })
      }
      if (this.showWithdraw) {
        ConfirmDialog({
          title: '撤回上报',
          content: '撤回后该事件将从活动列表移除。可保留到本机草稿箱以便稍后继续编辑与重新上报，或直接删除不保留。',
          primaryText: '保留到草稿箱',
          secondaryText: '不保留',
          primaryDanger: false,
          onPrimary: () => {
            this.doWithdraw(true);
          },
          onSecondary: () => {
            this.doWithdraw(false);
          },
          onCancel: () => {
            this.showWithdraw = false;
          }
        })
      }
      if (this.showDispatch) {
        DispatchSheet({
          agents: this.agents,
          agentsLoading: this.state.agentsLoading,
          agentsError: this.state.agentsError,
          busy: this.busy,
          initialAssigneeId: this.state.dispatchPrefill().assigneeId,
          initialHours: this.state.dispatchPrefill().hours,
          initialDepartment: this.state.dispatchPrefill().department,
          hasRecommendation: this.state.recommendation() !== null,
          recommendedAssigneeName: this.state.recommendedAssigneeName(),
          recommendedRemark: this.state.recommendedRemark(),
          onRetry: () => {
            this.state.loadAgents().then(() => {
              this.applyState();
            });
          },
          onCancel: () => {
            this.showDispatch = false;
          },
          onConfirm: (assigneeId: number, hours: number, remark: string) => {
            this.confirmDispatch(assigneeId, hours, remark);
          }
        })
      }
      if (this.previewPath.length > 0) {
        PhotoPreview({
          filePath: this.previewPath, caption: this.previewCaption,
          onClose: () => {
            this.previewPath = '';
          }
        })
      }
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
