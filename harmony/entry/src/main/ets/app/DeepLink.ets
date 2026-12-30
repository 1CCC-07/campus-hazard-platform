/**
 * 解析应用内上报深链的描述、楼栋与位置参数。
 * 解析失败返回 null，不抛异常。
 */
import { ReportDraft } from '../domain/models';

const SCHEME: string = 'campushazard://report';

function decode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch (e) {
    return value;
  }
}

export class DeepLink {
  static parse(uri: string): ReportDraft | null {
    if (uri === undefined || uri === null || uri.length === 0) {
      return null;
    }
    if (!uri.startsWith(SCHEME)) {
      return null;
    }
    let query: string = '';
    const qIndex: number = uri.indexOf('?');
    if (qIndex >= 0) {
      query = uri.substring(qIndex + 1);
    }
    let description: string = '';
    let building: string = '';
    let location: string = '';
    const parts: string[] = query.split('&');
    for (let i = 0; i < parts.length; i++) {
      const pair: string = parts[i];
      const eq: number = pair.indexOf('=');
      if (eq <= 0) {
        continue;
      }
      const key: string = pair.substring(0, eq);
      const value: string = decode(pair.substring(eq + 1));
      if (key === 'description') {
        description = value;
      } else if (key === 'building') {
        building = value;
      } else if (key === 'location') {
        location = value;
      }
    }
    if (description.length === 0 && building.length === 0 && location.length === 0) {
      return null;
    }
    const draft: ReportDraft = { description: description, buildingName: building, location: location };
    return draft;
  }
}
