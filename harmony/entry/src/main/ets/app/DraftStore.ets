/**
 * 本机草稿箱：preferences 持久化，按 userId 隔离（key 前缀），仅本机、不跨端同步。
 * 条目结构见 domain/models.LocalDraft。
 */
import { preferences } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';
import { LocalDraft } from '../domain/models';

const PREF_NAME: string = 'campus_hazard_pref';
const KEY_PREFIX: string = 'draft_box_u';

function keyOf(userId: number): string {
  return KEY_PREFIX + userId.toString();
}

export class DraftStore {
  private static async store(ctx: common.Context): Promise<preferences.Preferences> {
    return await preferences.getPreferences(ctx, PREF_NAME);
  }

  static async list(ctx: common.Context, userId: number): Promise<LocalDraft[]> {
    try {
      const pref: preferences.Preferences = await DraftStore.store(ctx);
      const raw: preferences.ValueType = await pref.get(keyOf(userId), '[]');
      const text: string = String(raw);
      if (text.length === 0) {
        return [];
      }
      const parsed: LocalDraft[] = JSON.parse(text) as LocalDraft[];
      if (!Array.isArray(parsed)) {
        return [];
      }
      const out: LocalDraft[] = [];
      for (let i = 0; i < parsed.length; i++) {
        const d: LocalDraft = parsed[i];
        if (d !== null && d !== undefined && d.id !== undefined && d.id.length > 0) {
          d.userId = userId;
          out.push(d);
        }
      }
      return out;
    } catch (e) {
      return [];
    }
  }

  static async save(ctx: common.Context, draft: LocalDraft): Promise<void> {
    try {
      const list: LocalDraft[] = await DraftStore.list(ctx, draft.userId);
      const next: LocalDraft[] = [];
      let replaced: boolean = false;
      for (let i = 0; i < list.length; i++) {
        if (list[i].id === draft.id) {
          next.push(draft);
          replaced = true;
        } else {
          next.push(list[i]);
        }
      }
      if (!replaced) {
        next.unshift(draft);
      }
      const pref: preferences.Preferences = await DraftStore.store(ctx);
      await pref.put(keyOf(draft.userId), JSON.stringify(next));
      await pref.flush();
    } catch (e) {
    }
  }

  static async remove(ctx: common.Context, userId: number, id: string): Promise<void> {
    try {
      const list: LocalDraft[] = await DraftStore.list(ctx, userId);
      const next: LocalDraft[] = list.filter((d: LocalDraft) => d.id !== id);
      const pref: preferences.Preferences = await DraftStore.store(ctx);
      await pref.put(keyOf(userId), JSON.stringify(next));
      await pref.flush();
    } catch (e) {
    }
  }

  static async get(ctx: common.Context, userId: number, id: string): Promise<LocalDraft | null> {
    const list: LocalDraft[] = await DraftStore.list(ctx, userId);
    for (let i = 0; i < list.length; i++) {
      if (list[i].id === id) {
        return list[i];
      }
    }
    return null;
  }
}
