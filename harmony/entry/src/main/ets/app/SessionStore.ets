/**
 * 登录态持久化：preferences 冷启动恢复、登出清空。
 * 保存完整用户（含 is_super / is_supervisor / is_reviewer 等标志位）与会话令牌、过期时间；
 * 令牌失效时由 AppShell 清理并回到登录页。
 */
import { preferences } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';
import { Config } from '../common/Config';
import { StoredSession, UserInfo } from '../domain/models';

const PREF_NAME: string = 'campus_hazard_pref';
// 旧版会话没有来源信息，不能拿旧令牌去新域名试登录。草稿仍使用原用户分区。
const KEY_SESSION: string = 'login_session_json:' + (Config.USE_MOCK ? 'mock' : Config.BASE_ORIGIN);

export class SessionStore {
  /** 读取完整会话（用户 + 令牌 + 过期时间）；缺失/损坏返回 null */
  static async loadSession(ctx: common.Context): Promise<StoredSession | null> {
    if (Config.USE_MOCK) {
      return null;
    }
    try {
      const pref: preferences.Preferences = await preferences.getPreferences(ctx, PREF_NAME);
      const raw: preferences.ValueType = await pref.get(KEY_SESSION, '');
      const text: string = String(raw);
      if (text.length === 0) {
        return null;
      }
      const session: StoredSession = JSON.parse(text) as StoredSession;
      if (session.user === undefined || session.user === null) {
        return null;
      }
      if (session.user.id === undefined || session.user.id <= 0) {
        return null;
      }
      if (session.token === undefined || session.token === null || session.token.length === 0) {
        return null;
      }
      return session;
    } catch (e) {
      return null;
    }
  }

  /** 仅读取用户（供桌面卡片等只需用户身份的组件使用） */
  static async load(ctx: common.Context): Promise<UserInfo | null> {
    const session: StoredSession | null = await SessionStore.loadSession(ctx);
    return session !== null ? session.user : null;
  }

  static async save(ctx: common.Context, user: UserInfo, token: string, expiresAt: string): Promise<void> {
    if (Config.USE_MOCK || token.length === 0) {
      return;
    }
    try {
      const pref: preferences.Preferences = await preferences.getPreferences(ctx, PREF_NAME);
      const session: StoredSession = { user: user, token: token, expiresAt: expiresAt };
      await pref.put(KEY_SESSION, JSON.stringify(session));
      await pref.flush();
    } catch (e) {
    }
  }

  static async clear(ctx: common.Context): Promise<void> {
    try {
      const pref: preferences.Preferences = await preferences.getPreferences(ctx, PREF_NAME);
      await pref.put(KEY_SESSION, '');
      await pref.flush();
    } catch (e) {
    }
  }
}
