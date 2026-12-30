/**
 * 上报页状态持有者：楼栋加载、草稿预填匹配、提交（新建 / 已退回重提）。
 * 页面只负责渲染与事件转发。
 */
import { common } from '@kit.AbilityKit';
import {
  Building, CreateHazardResult, GuidanceResult, HazardDetail, ReportDraft, UploadDraftFile, UserInfo
} from '../../domain/models';
import { CreateHazardDraft, HazardRepository } from '../../data/HazardRepository';
import { getRepository } from '../../data/repository';

export class ReportState {
  private repo: HazardRepository = getRepository();

  loadBuildings(): Promise<Building[]> {
    return this.repo.getBuildings();
  }

  /** 已退回事件详情（用于重提预填：原文 + 退回原因 + 上次指引） */
  loadReturned(userId: number, hazardId: number): Promise<HazardDetail> {
    return this.repo.getDetail(userId, hazardId);
  }

  /** 草稿楼栋名称 -> 索引；找不到返回 -1 */
  matchBuilding(buildings: Building[], draft: ReportDraft | null): number {
    if (draft === null || draft.buildingName.length === 0) {
      return -1;
    }
    for (let i = 0; i < buildings.length; i++) {
      if (buildings[i].name === draft.buildingName || buildings[i].name.indexOf(draft.buildingName) >= 0) {
        return i;
      }
    }
    return -1;
  }

  /** 按楼栋名称匹配索引（重提预填使用） */
  matchBuildingName(buildings: Building[], name: string): number {
    if (name.length === 0) {
      return -1;
    }
    for (let i = 0; i < buildings.length; i++) {
      if (buildings[i].name === name) {
        return i;
      }
    }
    for (let i = 0; i < buildings.length; i++) {
      if (buildings[i].name.indexOf(name) >= 0 || name.indexOf(buildings[i].name) >= 0) {
        return i;
      }
    }
    return -1;
  }

  submit(context: common.UIAbilityContext, user: UserInfo, description: string, buildingId: number,
    location: string, photos: UploadDraftFile[]): Promise<CreateHazardResult> {
    const draft: CreateHazardDraft = new CreateHazardDraft(description, buildingId, location, photos);
    return this.repo.createHazard(context, user.id, draft);
  }

  /** 已退回事件重提（复用同一事件 id） */
  resubmit(context: common.UIAbilityContext, user: UserInfo, hazardId: number, description: string,
    buildingId: number, location: string, photos: UploadDraftFile[]): Promise<CreateHazardResult> {
    const draft: CreateHazardDraft = new CreateHazardDraft(description, buildingId, location, photos);
    return this.repo.resubmitHazard(context, user.id, hazardId, draft);
  }

  /** 指引：默认规则，useModel=true 时模型增强（失败回退规则） */
  refineGuidance(userId: number, hazardId: number, operation: string,
    useModel: boolean): Promise<GuidanceResult> {
    return this.repo.refineGuidance(userId, hazardId, operation, useModel);
  }
}
