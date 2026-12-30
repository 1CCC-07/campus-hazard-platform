/**
 * 小组件刷新桥：读取已添加的 formId，构建当前用户数据并 updateForm。
 * 全链路 try/catch，异常仅记录 hilog，不影响业务主流程。
 */
import { common } from '@kit.AbilityKit';
import { preferences } from '@kit.ArkData';
import { formBindingData, formProvider } from '@kit.FormKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { UserInfo } from '../../domain/models';
import { getRepository } from '../../data/repository';
import { SessionStore } from '../../app/SessionStore';
import { WidgetData, WidgetModel } from './WidgetData';

const TAG: string = 'WidgetRefresher';
const PREF_NAME: string = 'campus_hazard_widget';
const KEY_IDS: string = 'form_ids';

async function prefOf(ctx: common.Context): Promise<preferences.Preferences> {
  return await preferences.getPreferences(ctx, PREF_NAME);
}

export async function addFormId(ctx: common.Context, formId: string): Promise<void> {
  try {
    const pref: preferences.Preferences = await prefOf(ctx);
    const raw: preferences.ValueType = await pref.get(KEY_IDS, '');
    const ids: string = String(raw);
    if (ids.indexOf(formId) >= 0) {
      return;
    }
    const next: string = ids.length > 0 ? ids + ',' + formId : formId;
    await pref.put(KEY_IDS, next);
    await pref.flush();
  } catch (e) {
    hilog.warn(0x0000, TAG, 'addFormId failed');
  }
}

export async function removeFormId(ctx: common.Context, formId: string): Promise<void> {
  try {
    const pref: preferences.Preferences = await prefOf(ctx);
    const raw: preferences.ValueType = await pref.get(KEY_IDS, '');
    const parts: string[] = String(raw).split(',');
    const kept: string[] = [];
    for (let i = 0; i < parts.length; i++) {
      if (parts[i].length > 0 && parts[i] !== formId) {
        kept.push(parts[i]);
      }
    }
    await pref.put(KEY_IDS, kept.join(','));
    await pref.flush();
  } catch (e) {
    hilog.warn(0x0000, TAG, 'removeFormId failed');
  }
}

async function loadFormIds(ctx: common.Context): Promise<string[]> {
  try {
    const pref: preferences.Preferences = await prefOf(ctx);
    const raw: preferences.ValueType = await pref.get(KEY_IDS, '');
    const parts: string[] = String(raw).split(',');
    const out: string[] = [];
    for (let i = 0; i < parts.length; i++) {
      if (parts[i].length > 0) {
        out.push(parts[i]);
      }
    }
    return out;
  } catch (e) {
    return [];
  }
}

function toBinding(model: WidgetModel): Record<string, string> {
  const data: Record<string, string> = {};
  data['title'] = model.title;
  data['subtitle'] = model.subtitle;
  data['c1Label'] = model.c1Label;
  data['c1Count'] = model.c1Count;
  data['c2Label'] = model.c2Label;
  data['c2Count'] = model.c2Count;
  data['c3Label'] = model.c3Label;
  data['c3Count'] = model.c3Count;
  data['latestCode'] = model.latestCode;
  data['latestTitle'] = model.latestTitle;
  data['latestLocation'] = model.latestLocation;
  data['latestStatus'] = model.latestStatus;
  data['latestDeadline'] = model.latestDeadline;
  data['emptyText'] = model.emptyText;
  data['openTab'] = model.openTab;
  return data;
}

export class WidgetRefresher {
  static async refresh(ctx: common.Context): Promise<void> {
    try {
      const user: UserInfo | null = await SessionStore.load(ctx);
      if (user === null) {
        return;
      }
      const model: WidgetModel = await WidgetData.build(user, getRepository());
      const data: formBindingData.FormBindingData = formBindingData.createFormBindingData(toBinding(model));
      const ids: string[] = await loadFormIds(ctx);
      for (let i = 0; i < ids.length; i++) {
        try {
          await formProvider.updateForm(ids[i], data);
          hilog.info(0x0000, TAG, 'updateForm ok %{public}s', ids[i]);
        } catch (e) {
          hilog.warn(0x0000, TAG, 'updateForm failed %{public}s', ids[i]);
        }
      }
    } catch (e) {
      hilog.warn(0x0000, TAG, 'refresh failed');
    }
  }

  static bindingData(model: WidgetModel): formBindingData.FormBindingData {
    return formBindingData.createFormBindingData(toBinding(model));
  }
}
