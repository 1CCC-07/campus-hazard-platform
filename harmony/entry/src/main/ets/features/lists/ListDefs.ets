/**
 * 列表分栏定义与口径（管理员处理中排除 pending；上报人处理中含 pending）。
 */
import { Hazard } from '../../domain/models';
import { isOverdue, OPEN_STATUS } from '../../domain/status';

export class ListFilter {
  key: string;
  label: string;

  constructor(key: string, label: string) {
    this.key = key;
    this.label = label;
  }
}

export class TaskTab {
  key: string;
  label: string;
  emptyTitle: string;
  emptyDesc: string;

  constructor(key: string, label: string, emptyTitle: string, emptyDesc: string) {
    this.key = key;
    this.label = label;
    this.emptyTitle = emptyTitle;
    this.emptyDesc = emptyDesc;
  }
}

export const TASK_TABS: TaskTab[] = [
  new TaskTab('dispatched', '待接单', '暂无待接单任务', '有新隐患派单给你时会出现在这里，并推送消息通知'),
  new TaskTab('processing', '处理中', '暂无处理中的任务', '接单后的任务会出现在这里，完成后需上传整改照片'),
  new TaskTab('rejected', '已驳回', '暂无已驳回的任务', '整改被验收驳回后会出现在这里，可查看驳回原因并继续整改'),
  new TaskTab('reviewing', '待验收', '暂无待验收的任务', '提交整改后，由主管或管理员在详情页验收'),
  new TaskTab('closed', '已归档', '暂无已归档的任务', '验收通过的隐患会归档到这里')
];

/** 已驳回：处理中且上次整改被验收驳回（旧响应缺少 rectify_rejected 时按 false） */
export function isRectifyRejected(h: Hazard): boolean {
  return h.status === 'processing' && h.rectify_rejected === true;
}

/** 处置人任务分栏口径：处理中排除已驳回；已驳回单独成栏 */
export function matchesTaskTab(h: Hazard, key: string): boolean {
  if (key === 'rejected') {
    return isRectifyRejected(h);
  }
  if (key === 'processing') {
    return h.status === 'processing' && !isRectifyRejected(h);
  }
  return h.status === key;
}

export function myReportFilters(role: string): ListFilter[] {
  if (role === 'admin') {
    return [
      new ListFilter('all', '全部'),
      new ListFilter('pending', '待派单'),
      new ListFilter('overdue', '超时'),
      new ListFilter('reviewing', '待验收'),
      new ListFilter('processing', '处理中'),
      new ListFilter('closed', '已归档'),
      new ListFilter('merged', '已合并')
    ];
  }
  return [
    new ListFilter('all', '全部'),
    new ListFilter('processing', '处理中'),
    new ListFilter('dispatched', '已派单'),
    new ListFilter('returned', '已退回'),
    new ListFilter('closed', '已归档'),
    new ListFilter('merged', '已合并')
  ];
}

export function inProcessing(role: string, h: Hazard): boolean {
  if (role === 'admin') {
    return h.status === 'dispatched' || h.status === 'processing' || h.status === 'reviewing';
  }
  return OPEN_STATUS.indexOf(h.status) >= 0;
}

/** 活动列表口径：withdrawn 一律不显示（仅显式筛选时可见） */
function inActivity(h: Hazard): boolean {
  return h.status !== 'withdrawn';
}

export function countOf(role: string, hazards: Hazard[], key: string): number {
  return filterOf(role, hazards, key).length;
}

export function filterOf(role: string, hazards: Hazard[], key: string): Hazard[] {
  if (role === 'admin' && key === 'overdue') {
    return hazards.filter((h: Hazard) => isOverdue(h));
  }
  if (key === 'all') {
    return hazards.filter((h: Hazard) => inActivity(h));
  }
  if (key === 'processing') {
    return hazards.filter((h: Hazard) => inProcessing(role, h));
  }
  return hazards.filter((h: Hazard) => h.status === key);
}

export function resolveOpenId(h: Hazard): number {
  if (h.status === 'merged' && h.merged_into_id !== null) {
    return h.merged_into_id;
  }
  return h.id;
}

export function myReportsEmptyTitle(role: string, filter: string): string {
  if (role === 'admin') {
    return '暂无事件';
  }
  if (filter === 'all') {
    return '还没有上报记录';
  }
  if (filter === 'processing') {
    return '没有处理中的隐患';
  }
  if (filter === 'returned') {
    return '没有被退回补充的上报';
  }
  if (filter === 'closed') {
    return '暂无已归档的隐患';
  }
  return '暂无已合并的记录';
}

export function myReportsEmptyDesc(role: string, filter: string): string {
  if (role === 'admin') {
    return '可在「我的上报」查看本人上报，或用「上报」创建新事件';
  }
  if (filter === 'all') {
    return '点击下方「上报」拍下身边隐患，AI 会自动研判并派单';
  }
  if (filter === 'returned') {
    return '被管理员退回补充的事件会出现在这里，可一键带出原文重新上报';
  }
  if (filter === 'merged') {
    return '同一隐患被其他人先上报时，你的上报会自动合并到主事件';
  }
  return '切换其他分类看看';
}

export function taskTabOf(key: string): TaskTab {
  for (let i = 0; i < TASK_TABS.length; i++) {
    if (TASK_TABS[i].key === key) {
      return TASK_TABS[i];
    }
  }
  return TASK_TABS[0];
}
