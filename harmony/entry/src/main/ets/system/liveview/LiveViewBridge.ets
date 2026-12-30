/**
 * 实况窗桥：对 dispatched / processing / reviewing 事件创建单实例实况窗。
 * 事件键 campusHazard，id = 1000 + hazard.id；全链路 try/catch 降级，不影响主流程。
 */
import { argb } from '../../app/Appearance';
import { common, wantAgent } from '@kit.AbilityKit';
import { image } from '@kit.ImageKit';
import { liveViewManager } from '@kit.LiveViewKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { Hazard } from '../../domain/models';
import { statusLabel } from '../../domain/dictionary';
import { isOverdue } from '../../domain/status';
import { formatTime } from '../../ui/format';

const TAG: string = 'LiveViewBridge';
const EVENT: string = 'PICK_UP';

function openStatus(status: string): boolean {
  return status === 'dispatched' || status === 'processing' || status === 'reviewing';
}

function liveIdOf(hazardId: number): number {
  return 1000 + hazardId;
}

function build(hazard: Hazard): liveViewManager.LiveView {
  const remaining: string = isOverdue(hazard) ? '已超时' : '截止 ' + formatTime(hazard.deadline_at);
  const loc: string = hazard.building_name +
    (hazard.location_detail.length > 0 ? ' · ' + hazard.location_detail : '');
  const view: liveViewManager.LiveView = {
    id: liveIdOf(hazard.id),
    event: EVENT,
    sequence: 1,
    isMute: true,
    liveViewData: {
      primary: {
        title: hazard.title,
        content: [
          { text: loc },
          { text: statusLabel(hazard.status) + ' · ' + remaining }
        ],
        keepTime: 0,
        extensionData: {
          text: statusLabel(hazard.status),
          type: liveViewManager.ExtensionType.EXTENSION_TYPE_COMMON_TEXT
        },
        layoutData: {
          layoutType: liveViewManager.LayoutType.LAYOUT_TYPE_DEFAULT,
          title: '剩余时限',
          content: remaining
        }
      }
    }
  };
  const icon: image.PixelMap | null = LiveViewBridge.icon;
  const app = LiveViewBridge.app;
  if (icon !== null && app !== undefined) {
    view.liveViewData.capsule = {
      type: liveViewManager.CapsuleType.CAPSULE_TYPE_TEXT,
      status: 1,
      icon: icon,
      title: statusLabel(hazard.status),
      content: remaining,
      backgroundColor: argb(app, $r('app.color.primary'))
    };
  }
  if (LiveViewBridge.clickAction !== null) {
    view.liveViewData.primary.clickAction = LiveViewBridge.clickAction;
  }
  return view;
}

export class LiveViewBridge {
  private static activeIds: number[] = [];
  static clickAction: Object | null = null;
  static icon: image.PixelMap | null = null;

  static app?: common.ApplicationContext;

  static init(context: common.Context): void {
    LiveViewBridge.app = context.getApplicationContext();
    try {
      const info: wantAgent.WantAgentInfo = {
        wants: [{
          bundleName: 'local.demo.campushazard',
          abilityName: 'EntryAbility',
          moduleName: 'entry'
        }],
        actionType: wantAgent.OperationType.START_ABILITY,
        requestCode: 0,
        actionFlags: [wantAgent.WantAgentFlags.UPDATE_PRESENT_FLAG]
      };
      wantAgent.getWantAgent(info).then((agent) => {
        LiveViewBridge.clickAction = agent;
        hilog.info(0x0000, TAG, 'wantAgent ready');
      }).catch(() => {
        hilog.warn(0x0000, TAG, 'wantAgent degraded');
      });
    } catch (e) {
      hilog.warn(0x0000, TAG, 'wantAgent init degraded');
    }
    LiveViewBridge.loadIcon(context);
  }

  private static async loadIcon(context: common.Context): Promise<void> {
    try {
      const resMgr = context.resourceManager;
      const data: Uint8Array = await resMgr.getMediaContent($r('app.media.startIcon').id);
      const src: image.ImageSource = image.createImageSource(data.buffer as ArrayBuffer);
      const pixelMap: image.PixelMap = await src.createPixelMap();
      LiveViewBridge.icon = pixelMap;
      hilog.info(0x0000, TAG, 'icon ready');
    } catch (e) {
      hilog.warn(0x0000, TAG, 'icon degraded');
    }
  }

  private static remember(hazardId: number): void {
    const id: number = liveIdOf(hazardId);
    if (LiveViewBridge.activeIds.indexOf(id) < 0) {
      LiveViewBridge.activeIds.push(id);
    }
  }

  static async start(hazard: Hazard): Promise<void> {
    if (!openStatus(hazard.status)) {
      return;
    }
    try {
      const enabled: boolean = await liveViewManager.isLiveViewEnabled();
      if (!enabled) {
        hilog.info(0x0000, TAG, 'liveview disabled, skip start');
        return;
      }
      await liveViewManager.startLiveView(build(hazard));
      LiveViewBridge.remember(hazard.id);
      hilog.info(0x0000, TAG, 'startLiveView ok %{public}d', hazard.id);
    } catch (e) {
      hilog.warn(0x0000, TAG, 'startLiveView degraded %{public}d', hazard.id);
    }
  }

  static async update(hazard: Hazard): Promise<void> {
    if (hazard.status === 'closed' || hazard.status === 'merged') {
      await LiveViewBridge.stop(hazard);
      return;
    }
    if (!openStatus(hazard.status)) {
      return;
    }
    try {
      const enabled: boolean = await liveViewManager.isLiveViewEnabled();
      if (!enabled) {
        return;
      }
      await liveViewManager.updateLiveView(build(hazard));
      LiveViewBridge.remember(hazard.id);
      hilog.info(0x0000, TAG, 'updateLiveView ok %{public}d', hazard.id);
    } catch (e) {
      hilog.warn(0x0000, TAG, 'updateLiveView degraded %{public}d', hazard.id);
    }
  }

  static async stop(hazard: Hazard): Promise<void> {
    try {
      const view: liveViewManager.LiveView = build(hazard);
      view.liveViewData.primary.keepTime = 0;
      await liveViewManager.stopLiveView(view);
      hilog.info(0x0000, TAG, 'stopLiveView ok %{public}d', hazard.id);
    } catch (e) {
      hilog.warn(0x0000, TAG, 'stopLiveView degraded %{public}d', hazard.id);
    }
  }

  static async stopAll(): Promise<void> {
    const ids: number[] = LiveViewBridge.activeIds.slice();
    LiveViewBridge.activeIds = [];
    for (let i = 0; i < ids.length; i++) {
      try {
        const view: liveViewManager.LiveView = {
          id: ids[i],
          event: EVENT,
          sequence: 1,
          isMute: true,
          liveViewData: {
            primary: {
              title: '',
              content: [{ text: '' }],
              keepTime: 0
            }
          }
        };
        await liveViewManager.stopLiveView(view);
      } catch (e) {
        hilog.warn(0x0000, TAG, 'stopAll degraded');
      }
    }
  }
}
