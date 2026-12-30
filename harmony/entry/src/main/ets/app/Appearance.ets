import { common, ConfigurationConstant } from '@kit.AbilityKit';
import { preferences } from '@kit.ArkData';
import { hilog } from '@kit.PerformanceAnalysisKit';

export const APPEARANCE_KEY: string = 'campusAppearance';

export function applyAppearance(context: common.Context, choice?: string): void {
  let mode: string = choice ?? 'system';
  try {
    const store = preferences.getPreferencesSync(context, { name: 'appearance' });
    if (choice === undefined) {
      const saved = store.getSync(APPEARANCE_KEY, 'system');
      if (saved === 'light' || saved === 'dark') {
        mode = saved;
      }
    } else {
      store.putSync(APPEARANCE_KEY, choice);
      store.flush().catch(() => {
        hilog.warn(0, 'Appearance', 'Cannot persist appearance');
      });
    }
  } catch (err) {
    hilog.warn(0, 'Appearance', 'Preferences unavailable');
  }
  context.getApplicationContext().setColorMode(mode === 'dark' ? ConfigurationConstant.ColorMode.COLOR_MODE_DARK :
    mode === 'light' ? ConfigurationConstant.ColorMode.COLOR_MODE_LIGHT : ConfigurationConstant.ColorMode.COLOR_MODE_NOT_SET);
  AppStorage.setOrCreate<string>(APPEARANCE_KEY, mode);
}

// Window and LiveView APIs take ARGB strings rather than ResourceColor.
export function argb(context: common.Context, resource: Resource): string {
  return '#' + (context.resourceManager.getColorSync(resource.id) >>> 0).toString(16).padStart(8, '0');
}
