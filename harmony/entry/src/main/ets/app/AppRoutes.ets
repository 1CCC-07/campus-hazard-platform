/**
 * 强类型路由：单页状态机（不依赖 Navigation / NavPathStack）。
 */
import { ReportDraft, emptyReportDraft } from '../domain/models';

export const PAGE_MAIN: string = 'main';
export const PAGE_RESULT: string = 'result';
export const PAGE_DETAIL: string = 'detail';
export const PAGE_RECTIFY: string = 'rectify';

export class Route {
  page: string;
  mainTab: string;
  from: string;
  id: number;
  draft: ReportDraft | null;

  constructor(page: string, mainTab: string, from: string, id: number, draft: ReportDraft | null) {
    this.page = page;
    this.mainTab = mainTab;
    this.from = from;
    this.id = id;
    this.draft = draft;
  }
}

export function mainRoute(tab: string): Route {
  return new Route(PAGE_MAIN, tab, '', 0, null);
}

export function reportRoute(draft: ReportDraft | null): Route {
  return new Route(PAGE_MAIN, 'report', '', 0, draft);
}

export function resultRoute(): Route {
  return new Route(PAGE_RESULT, '', '', 0, null);
}

export function detailRoute(id: number, from: string): Route {
  return new Route(PAGE_DETAIL, '', from, id, null);
}

export function rectifyRoute(id: number): Route {
  return new Route(PAGE_RECTIFY, '', '', id, null);
}

export function defaultTabOf(role: string): string {
  return role === 'agent' ? 'tasks' : role === 'admin' ? 'my' : 'report';
}

export function emptyRoute(): Route {
  return new Route(PAGE_MAIN, 'report', '', 0, emptyReportDraft());
}
