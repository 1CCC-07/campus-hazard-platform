import { AbilityConstant, Configuration, UIAbility, Want } from '@kit.AbilityKit';
import { applyAppearance, argb } from '../app/Appearance';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { LiveViewBridge } from '../system/liveview/LiveViewBridge';
import '../system/intents/HazardIntents';

const TAG: string = 'CampusHazard';

export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    hilog.info(0x0000, TAG, 'EntryAbility onCreate');
    AppStorage.setOrCreate<string>('pending_uri', '');
    AppStorage.setOrCreate<string>('pending_tab', '');
    applyAppearance(this.context);
    LiveViewBridge.init(this.context);
    this.captureUri(want);
  }

  onNewWant(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    this.captureUri(want);
  }

  private captureUri(want: Want): void {
    try {
      if (want.uri !== undefined && want.uri !== null && want.uri.length > 0) {
        AppStorage.setOrCreate<string>('pending_uri', want.uri);
      }
      if (want.parameters !== undefined && want.parameters !== null) {
        const tab: string = String(want.parameters['tab'] !== undefined ? want.parameters['tab'] : '');
        if (tab.length > 0) {
          AppStorage.setOrCreate<string>('pending_tab', tab);
        }
      }
    } catch (e) {
      hilog.warn(0x0000, TAG, 'captureUri failed');
    }
  }

  private mainWindow?: window.Window;

  private updateBars(): void {
    if (!this.mainWindow) {
      return;
    }
    try {
      const ink = argb(this.context, $r('app.color.text'));
      this.mainWindow.setWindowSystemBarProperties({
        statusBarColor: argb(this.context, $r('app.color.bg')),
        navigationBarColor: argb(this.context, $r('app.color.card')),
        statusBarContentColor: ink, navigationBarContentColor: ink
      }).catch(() => {
        hilog.warn(0, TAG, 'System bars unavailable');
      });
    } catch (err) {
      hilog.warn(0, TAG, 'System bar resources unavailable');
    }
  }

  onConfigurationUpdate(config: Configuration): void {
    this.updateBars();
  }

  onWindowStageDestroy(): void {
    this.mainWindow = undefined;
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    this.mainWindow = windowStage.getMainWindowSync();
    this.updateBars();
    windowStage.loadContent('app/AppShell', (err) => {
      if (err.code) {
        hilog.error(0x0000, TAG, 'Failed to load content: %{public}s', JSON.stringify(err));
        return;
      }
      hilog.info(0x0000, TAG, 'AppShell loaded');
    });
  }

  onDestroy(): void {
    LiveViewBridge.stopAll();
  }
}
