/**
 * 小艺意图（装饰器方式，仅免费能力）：
 * - 查询 QueryCampusHazard：只读，返回中文摘要（Mock 同步快照）
 * - 提交 ReportCampusHazard：DeepLink 拉起上报页并预填，不自动提交
 * 未注册/不支持时对 App 功能零影响。
 */
import {
  insightIntent, InsightIntentFunction, InsightIntentFunctionMethod, InsightIntentLink, LinkParamCategory
} from '@kit.AbilityKit';
import { Config } from '../../common/Config';
import { Hazard } from '../../domain/models';
import { statusLabel, categoryLabel } from '../../domain/dictionary';
import { formatTime } from '../../ui/format';
import { mockStore } from '../../data/MockSeed';

interface IntentTop {
  code: string;
  title: string;
  location: string;
  status: string;
  deadline_at: string;
}

function matches(h: Hazard, status: string, category: string, keyword: string): boolean {
  if (h.status === 'merged') {
    return false;
  }
  if (status.length > 0 && h.status !== status) {
    return false;
  }
  if (category.length > 0 && h.category !== category) {
    return false;
  }
  if (keyword.length > 0) {
    const hay: string = h.title + ' ' + h.description + ' ' + h.building_name + ' ' + h.location_detail;
    if (hay.indexOf(keyword) < 0) {
      return false;
    }
  }
  return true;
}

@InsightIntentFunction()
export class CampusHazardIntents {
  @InsightIntentFunctionMethod({
    intentName: 'QueryCampusHazard',
    domain: 'CampusHazard',
    intentVersion: '1.0.0',
    displayName: '查询校园隐患',
    llmDescription: '用于查询校园隐患事件的只读意图。可根据状态、类别或关键词筛选，返回符合条件的隐患数量以及前三条的编号、标题、地点、状态和截止时间。仅执行查询，不会修改任何数据。',
    parameters: {
      'type': 'object',
      'properties': {
        'status': {
          'type': 'string',
          'description': '事件状态，可选值：pending 待派单、dispatched 已派单、processing 处理中、reviewing 待验收、closed 已归档。留空表示不限。'
        },
        'category': {
          'type': 'string',
          'description': '隐患类别，可选值：fire 消防、electric 用电、facility 设施、environment 环境卫生、lab 实验室、traffic 道路通行、other 其他。留空表示不限。'
        },
        'keyword': {
          'type': 'string',
          'description': '关键词，与标题、描述、楼栋、位置进行匹配。留空表示不限。'
        }
      }
    }
  })
  static queryCampusHazard(status: string, category: string, keyword: string): insightIntent.ExecuteResult {
    const st: string = status !== undefined && status !== null ? status : '';
    const ct: string = category !== undefined && category !== null ? category : '';
    const kw: string = keyword !== undefined && keyword !== null ? keyword : '';
    if (!Config.USE_MOCK) {
      const guide: insightIntent.ExecuteResult = {
        code: -1,
        result: { resultDesc: '当前为真实后端模式，请在“校园隐患随手拍”中查看事件列表。' }
      };
      return guide;
    }
    const hits: Hazard[] = [];
    for (let i = 0; i < mockStore.hazards.length; i++) {
      if (matches(mockStore.hazards[i], st, ct, kw)) {
        hits.push(mockStore.hazards[i]);
      }
    }
    if (hits.length === 0) {
      const none: insightIntent.ExecuteResult = {
        code: 0,
        result: { resultDesc: '暂无符合条件的隐患事件', total: 0, top: [] }
      };
      return none;
    }
    const top: IntentTop[] = [];
    for (let i = 0; i < hits.length && i < 3; i++) {
      const h: Hazard = hits[i];
      top.push({
        code: h.code,
        title: h.title,
        location: h.building_name + (h.location_detail.length > 0 ? ' · ' + h.location_detail : ''),
        status: statusLabel(h.status),
        deadline_at: formatTime(h.deadline_at)
      });
    }
    let desc: string = '共 ' + hits.length.toString() + ' 条隐患事件。';
    for (let i = 0; i < top.length; i++) {
      desc = desc + ' ' + top[i].code + '「' + top[i].title + '」，' + top[i].location + '，' +
        top[i].status + '。';
    }
    if (ct.length > 0) {
      desc = categoryLabel(ct) + '类：' + desc;
    }
    const result: insightIntent.ExecuteResult = {
      code: 0,
      result: { resultDesc: desc, total: hits.length, top: top }
    };
    return result;
  }
}

@InsightIntentLink({
  intentName: 'ReportCampusHazard',
  domain: 'CampusHazard',
  intentVersion: '1.0.0',
  displayName: '上报校园隐患',
  llmDescription: '用于打开“校园隐患随手拍”的上报页面并预填隐患描述与位置。仅打开页面并预填内容，不会自动提交，需用户确认后自行提交。',
  uri: 'campushazard://report',
  parameters: {
    'type': 'object',
    'properties': {
      'description': {
        'type': 'string',
        'description': '隐患描述，必填。'
      },
      'building': {
        'type': 'string',
        'description': '楼栋名称，可选。'
      },
      'location': {
        'type': 'string',
        'description': '具体位置补充，可选。'
      }
    },
    'required': ['description']
  },
  paramMappings: [
    { paramName: 'description', paramMappingName: 'description', paramCategory: LinkParamCategory.LINK },
    { paramName: 'building', paramMappingName: 'building', paramCategory: LinkParamCategory.LINK },
    { paramName: 'location', paramMappingName: 'location', paramCategory: LinkParamCategory.LINK }
  ]
})
export class ReportCampusHazardLinkIntent {
}
