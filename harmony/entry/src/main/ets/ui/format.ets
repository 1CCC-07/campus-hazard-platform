/**
 * 展示格式化工具：时间、姓名首字、文本截断、上传文件名等。
 */
import { Hazard } from '../domain/models';
import { isOverdue } from '../domain/status';

export function pad2(n: number): string {
  return n < 10 ? '0' + n.toString() : n.toString();
}

/** 时间统一格式：MM-DD HH:mm */
export function formatTime(iso: string): string {
  if (!iso || iso.length < 16) {
    return '—';
  }
  return iso.substring(5, 10) + ' ' + iso.substring(11, 16);
}

/** 当前本地时间，格式与后端 ISO 字符串前 19 位一致 */
export function nowIsoLocal(): string {
  const d: Date = new Date();
  return d.getFullYear().toString() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T' +
    pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
}

export function initialOf(name: string): string {
  if (!name) {
    return '?';
  }
  return name.trim().substring(0, 1);
}

export function clampText(text: string, max: number): string {
  if (text.length <= max) {
    return text;
  }
  return text.substring(0, max);
}

/** 从派单时间轴文案中提取规则，如 "按规则 fire/high → 保卫处 / 2h 自动派单" */
export function extractRuleText(content: string): string {
  const prefix: string = '按规则 ';
  const suffix: string = ' 自动派单';
  const start: number = content.indexOf(prefix);
  const end: number = content.indexOf(suffix);
  if (start >= 0 && end > start) {
    return content.substring(start + prefix.length, end);
  }
  return '';
}

export function overdueOf(h: Hazard): boolean {
  return isOverdue(h);
}
