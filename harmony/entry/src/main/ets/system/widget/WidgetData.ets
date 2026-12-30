/**
 * 桌面小组件数据：按当前角色聚合待办数量与最近一条事件。
 */
import { Hazard, UserInfo } from '../../domain/models';
import { isOverdue } from '../../domain/status';
import { statusLabel } from '../../domain/dictionary';
import { formatTime } from '../../ui/format';
import { HazardListData } from '../../domain/models';
import { HazardQuery, HazardRepository } from '../../data/HazardRepository';

export class WidgetModel {
  title: string = '任务看板';
  subtitle: string = '';
  c1Label: string = '';
  c1Count: string = '0';
  c2Label: string = '';
  c2Count: string = '0';
  c3Label: string = '';
  c3Count: string = '0';
  latestCode: string = '';
  latestTitle: string = '';
  latestLocation: string = '';
  latestStatus: string = '';
  latestDeadline: string = '';
  emptyText: string = '暂无待办，保持关注';
  openTab: string = 'tasks';
}

function countOf(list: Hazard[], statuses: string[]): number {
  let n: number = 0;
  for (let i = 0; i < list.length; i++) {
    if (statuses.indexOf(list[i].status) >= 0) {
      n = n + 1;
    }
  }
  return n;
}

function pickLatest(list: Hazard[]): Hazard | null {
  for (let i = 0; i < list.length; i++) {
    const st: string = list[i].status;
    if (st === 'pending' || st === 'dispatched' || st === 'processing' || st === 'reviewing') {
      return list[i];
    }
  }
  return list.length > 0 ? list[0] : null;
}

export class WidgetData {
  static build(user: UserInfo, repo: HazardRepository): Promise<WidgetModel> {
    const model: WidgetModel = new WidgetModel();
    model.subtitle = user.name;
    let query: HazardQuery;
    if (user.role === 'agent') {
      query = new HazardQuery(user.id, 0, user.id, false);
      model.openTab = 'tasks';
    } else if (user.role === 'admin') {
      query = new HazardQuery(user.id, 0, 0, false);
      model.openTab = 'my';
    } else {
      query = new HazardQuery(user.id, user.id, 0, false);
      model.openTab = 'my';
    }
    return repo.listHazards(query).then((data: HazardListData) => {
      const list: Hazard[] = data.list;
      if (user.role === 'agent') {
        model.title = '我的任务';
        model.c1Label = '待接单';
        model.c1Count = countOf(list, ['dispatched']).toString();
        model.c2Label = '处理中';
        model.c2Count = countOf(list, ['processing']).toString();
        model.c3Label = '待验收';
        model.c3Count = countOf(list, ['reviewing']).toString();
      } else if (user.role === 'admin') {
        model.title = '督办看板';
        model.c1Label = '待派单';
        model.c1Count = countOf(list, ['pending']).toString();
        model.c2Label = '待验收';
        model.c2Count = countOf(list, ['reviewing']).toString();
        model.c3Label = '处理中';
        model.c3Count = countOf(list, ['dispatched', 'processing']).toString();
      } else {
        model.title = '我的上报';
        model.c1Label = '未闭环';
        model.c1Count = countOf(list, ['pending', 'dispatched', 'processing', 'reviewing']).toString();
        model.c2Label = '已归档';
        model.c2Count = countOf(list, ['closed']).toString();
        model.c3Label = '已合并';
        model.c3Count = countOf(list, ['merged']).toString();
      }
      const latest: Hazard | null = pickLatest(list);
      if (latest !== null) {
        model.latestCode = latest.code;
        model.latestTitle = latest.title;
        model.latestLocation = latest.building_name +
          (latest.location_detail.length > 0 ? ' · ' + latest.location_detail : '');
        model.latestStatus = statusLabel(latest.status);
        model.latestDeadline = isOverdue(latest) ? '已超时' : '截止 ' + formatTime(latest.deadline_at);
      }
      return model;
    });
  }
}
