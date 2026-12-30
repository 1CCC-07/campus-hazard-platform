/**
 * 设计令牌（唯一来源）：颜色、圆角、阴影、字号、间距。
 * 保留全部既有语义键（PRIMARY/HIGH/MEDIUM/LOW/...），业务字典访问器转发到 domain/dictionary。
 */
import {
  actionColor, actionLabel, categoryLabel, notifyColor, notifyIcon, notifyLabel, notifySoft,
  riskColor, riskLabel, riskSoft, roleLabel, severityColor, severityLabel, severitySoft, statusColor,
  statusLabel, statusSoft
} from '../domain/dictionary';

export class Theme {
  // 主色与基础色
  static readonly PRIMARY: Resource = $r('app.color.primary');
  static readonly PRIMARY_DARK: Resource = $r('app.color.primary');
  static readonly PRIMARY_SOFT: Resource = $r('app.color.primary_soft');
  static readonly PRIMARY_DEEP: Resource = $r('app.color.primary_deep');
  static readonly BG: Resource = $r('app.color.bg');
  static readonly CARD: Resource = $r('app.color.card');
  static readonly TEXT: Resource = $r('app.color.text');
  static readonly TEXT2: Resource = $r('app.color.text2');
  static readonly TEXT3: Resource = $r('app.color.text3');
  static readonly LINE: Resource = $r('app.color.line');
  static readonly FILL: Resource = $r('app.color.fill');

  // 语义色
  static readonly HIGH: Resource = $r('app.color.high');
  static readonly HIGH_SOFT: Resource = $r('app.color.high_soft');
  static readonly MEDIUM: Resource = $r('app.color.medium');
  static readonly MEDIUM_SOFT: Resource = $r('app.color.medium_soft');
  static readonly LOW: Resource = $r('app.color.low');
  static readonly LOW_SOFT: Resource = $r('app.color.low_soft');
  static readonly PURPLE: Resource = Theme.PRIMARY;
  static readonly PURPLE_SOFT: Resource = Theme.PRIMARY_SOFT;
  static readonly GRAY: Resource = Theme.TEXT3;
  static readonly GRAY_SOFT: Resource = Theme.FILL;

  // 间距与圆角
  static readonly PAGE_PAD: number = 16;
  static readonly CARD_RADIUS: number = 14;
  static readonly CARD_PAD: number = 16;
  static readonly SPACE_XS: number = 4;
  static readonly SPACE_SM: number = 8;
  static readonly SPACE_MD: number = 12;
  static readonly SPACE_LG: number = 16;
  static readonly SPACE_XL: number = 24;
  static readonly RADIUS_SM: number = 8;
  static readonly RADIUS_MD: number = 12;
  static readonly RADIUS_LG: number = 16;
  static readonly RADIUS_XL: number = 20;

  // 字号
  static readonly FONT_XS: number = 12;
  static readonly FONT_SM: number = 13;
  static readonly FONT_MD: number = 15;
  static readonly FONT_LG: number = 16;
  static readonly FONT_XL: number = 18;
  static readonly FONT_XXL: number = 24;

  // 阴影
  static readonly SHADOW_CARD: Resource = $r('app.color.shadow');
  static readonly SHADOW_STRONG: Resource = $r('app.color.shadow_strong');
  static readonly SHADOW_PRIMARY: Resource = $r('app.color.shadow_primary');

  // 悬浮底部导航（玻璃胶囊）与 AI 悬浮球
  static readonly TABBAR_BG: Resource = $r('app.color.tabbar_bg');
  static readonly TABBAR_STROKE: Resource = $r('app.color.tabbar_stroke');
  static readonly TABBAR_HEIGHT: number = 62;
  static readonly TABBAR_INSET: number = 12;
  static readonly BALL_SIZE: number = 54;
}

// ---- 字典访问器转发（页面统一从 ui/theme 或 domain/dictionary 取值） ----
export function sevLabel(key: string): string {
  return severityLabel(key);
}

export function sevColor(key: string): Resource {
  return severityColor(key);
}

export function sevSoft(key: string): Resource {
  return severitySoft(key);
}

export {
  actionColor, actionLabel, categoryLabel, notifyColor, notifyIcon, notifyLabel, notifySoft,
  riskColor, riskLabel, riskSoft, roleLabel, severityColor, severityLabel, severitySoft, statusColor,
  statusLabel, statusSoft
};
