/**
 * 卡片扩展 Ability：onAddForm 记录 formId 并返回初始数据，onUpdateForm 刷新，
 * onFormEvent 拉起 EntryAbility，onRemoveForm 清理记录。
 */
import { FormExtensionAbility, formBindingData, formProvider } from '@kit.FormKit';
import { Want } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { UserInfo } from '../domain/models';
import { SessionStore } from '../app/SessionStore';
import { WidgetData, WidgetModel } from '../system/widget/WidgetData';
import { WidgetRefresher, addFormId, removeFormId } from '../system/widget/WidgetRefresher';
import { getRepository } from '../data/repository';

const TAG: string = 'EntryFormAbility';

interface FormMessage {
  tab: string;
}

function parseTab(message: string): string {
  try {
    const msg: FormMessage = JSON.parse(message) as FormMessage;
    return msg.tab !== undefined && msg.tab !== null ? msg.tab : 'tasks';
  } catch (e) {
    return 'tasks';
  }
}

export default class EntryFormAbility extends FormExtensionAbility {
  onAddForm(want: Want): formBindingData.FormBindingData {
    const formId: string = want.parameters !== undefined && want.parameters !== null ?
      String(want.parameters['ohos.extra.param.key.form_identity']) : '';
    if (formId.length > 0) {
      addFormId(this.context, formId).then(() => {
        this.pushUpdate(formId);
      });
    }
    return WidgetRefresher.bindingData(new WidgetModel());
  }

  onUpdateForm(formId: string): void {
    this.pushUpdate(formId);
  }

  onFormEvent(formId: string, message: string): void {
    const tab: string = parseTab(message);
    hilog.info(0x0000, TAG, 'form event tab=%{public}s', tab);
  }

  onRemoveForm(formId: string): void {
    removeFormId(this.context, formId);
  }

  private pushUpdate(formId: string): void {
    SessionStore.load(this.context).then((user: UserInfo | null) => {
      if (user === null) {
        return;
      }
      WidgetData.build(user, getRepository()).then((model: WidgetModel) => {
        formProvider.updateForm(formId, WidgetRefresher.bindingData(model)).catch(() => {
          hilog.warn(0x0000, TAG, 'updateForm failed');
        });
      }).catch(() => {
        hilog.warn(0x0000, TAG, 'build widget failed');
      });
    }).catch(() => {
      hilog.warn(0x0000, TAG, 'load session failed');
    });
  }
}
