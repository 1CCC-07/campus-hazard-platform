import { common } from '@kit.AbilityKit';
import { photoAccessHelper } from '@kit.MediaLibraryKit';
import {
  Building, CreateHazardResult, GuidanceResult, HazardDetail, HazardImage, ReportDraft, UploadDraftFile,
  TimelineEvent, UserInfo, emptyGuidanceResult, emptyUser
} from '../../domain/models';
import { buildGuidance } from '../../domain/guidance';
import { Config, resolveImageUrl } from '../../common/Config';
import { Theme } from '../../ui/theme';
import { appendPickedImages } from '../../data/HttpClient';
import { showToast } from '../../ui/AppToast';
import { TabBar } from '../../ui/TabBar';
import { GuidanceCard } from '../../ui/GuidanceCard';
import { PhotoPreview, resolvePreviewUrl } from '../../ui/PhotoPreview';
import { ReportState } from './ReportState';
import { DraftStore } from '../../app/DraftStore';
import { WidgetRefresher } from '../../system/widget/WidgetRefresher';

const EXAMPLES: string[] = [
  '配电箱门没关，电线裸露在外，很危险',
  '第一食堂一楼后厨门口地面有积水，比较湿滑',
  '体育馆看台第三排座椅螺丝松动，坐上去晃动'
];

/** 上报页：选图（≤3）→ 描述（≤200）→ 楼栋 + 位置 → 提交（支持草稿预填 / 已退回重提） */
@Component
export struct ReportPage {
  @Prop user: UserInfo = emptyUser();
  @Prop unread: number = 0;
  @Prop draft: ReportDraft | null = null;
  @Prop resubmitId: number = 0;
  @Prop localDraftId: string = '';
  @State showExamples: boolean = false;
  onOpenResult: (result: CreateHazardResult) => void = () => {
  };
  onTab: (tab: string) => void = () => {
  };
  onSwitchUser: () => void = () => {
  };

  @State buildings: Building[] = [];
  @State buildingsLoading: boolean = true;
  @State buildingsError: string = '';
  @State photos: UploadDraftFile[] = [];
  @State photoWarning: string = '';
  @State desc: string = '';
  @State buildingIndex: number = -1;
  @State locationDetail: string = '';
  @State submitting: boolean = false;
  @State rejectReason: string = '';
  @State lastPhotos: HazardImage[] = [];
  @State guidance: GuidanceResult = emptyGuidanceResult();
  @State guidanceVisible: boolean = false;
  @State modelLoading: boolean = false;
  @Link previewPath: string;
  @State previewCaption: string = '现场照片';
  private pendingBuildingName: string = '';
  private state: ReportState = new ReportState();

  aboutToAppear(): void {
    this.applyDraft();
    this.loadBuildings();
    if (this.resubmitId > 0) {
      this.loadReturned();
    } else if (this.localDraftId.length > 0) {
      this.loadLocalDraft();
    }
  }

  private ctx(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  /** 草稿箱恢复：原文 + 照片 + 楼栋（远程原图仅展示，提交时自动过滤） */
  private loadLocalDraft(): void {
    DraftStore.get(this.ctx(), this.user.id, this.localDraftId).then((draft) => {
      if (draft === null) {
        return;
      }
      this.desc = draft.description;
      this.locationDetail = draft.location;
      this.photos = draft.photos.slice();
      this.pendingBuildingName = draft.buildingName;
      if (this.buildings.length > 0) {
        this.buildingIndex = this.state.matchBuildingName(this.buildings, draft.buildingName);
      }
    }).catch(() => {
    });
  }

  /** 提交用照片：过滤草稿箱中的远程原图（仅保留本地可选图片） */
  private submitPhotos(): UploadDraftFile[] {
    return this.photos.filter((p: UploadDraftFile) => !/^https?:/i.test(p.uri));
  }

  private applyDraft(): void {
    if (this.draft !== null) {
      this.desc = this.draft.description;
      this.locationDetail = this.draft.location;
      if (this.draft.buildingName.length > 0) {
        this.pendingBuildingName = this.draft.buildingName;
        if (this.buildings.length > 0) {
          this.buildingIndex = this.state.matchBuildingName(this.buildings, this.pendingBuildingName);
        }
      }
    }
  }

  /** 从「已退回」事件预填：原文 + 退回原因 + 规则指引（照片沿用原上报） */
  private loadReturned(): void {
    this.state.loadReturned(this.user.id, this.resubmitId).then((detail: HazardDetail) => {
      if (this.desc.length === 0) {
        this.desc = detail.hazard.description;
      }
      if (this.locationDetail.length === 0) {
        this.locationDetail = detail.hazard.location_detail;
      }
      this.pendingBuildingName = detail.hazard.building_name;
      this.lastPhotos = detail.images.filter((img: HazardImage) => img.kind === 'before');
      if (this.buildings.length > 0) {
        this.buildingIndex = this.state.matchBuildingName(this.buildings, this.pendingBuildingName);
      }
      // 退回补充只取上报人可见的 returned 时间轴；last_rectify 属于处置人的验收驳回，不向上报人展示。
      const reason: string = this.returnReasonFromTimeline(detail);
      this.rejectReason = reason;
      this.guidance = buildGuidance(detail.hazard.category, reason, 'report');
      this.guidanceVisible = true;
    }).catch((err: Error) => {
      showToast(this.getUIContext(), err.message);
    });
  }

  // 后端与 Mock 均按时间正序返回；取当前本人已退回事件的最近一条 returned，去掉固定前缀。
  private returnReasonFromTimeline(detail: HazardDetail): string {
    if (detail.hazard.reporter_id !== this.user.id || detail.hazard.status !== 'returned') {
      return '';
    }
    const prefix: string = '退回补充：';
    for (let i = detail.timeline.length - 1; i >= 0; i--) {
      const event: TimelineEvent = detail.timeline[i];
      if (event.hazard_id === detail.hazard.id && event.action === 'returned') {
        return event.content.startsWith(prefix) ? event.content.substring(prefix.length).trim() : event.content.trim();
      }
    }
    return '';
  }

  private useModel(): void {
    if (this.modelLoading || this.resubmitId <= 0) {
      return;
    }
    this.modelLoading = true;
    this.state.refineGuidance(this.user.id, this.resubmitId, 'report', true)
      .then((result: GuidanceResult) => {
        this.modelLoading = false;
        this.guidance = result;
        showToast(this.getUIContext(), result.source === 'model' ? '已生成模型细化建议' : '模型暂不可用，已保留规则建议');
      })
      .catch(() => {
        this.modelLoading = false;
        showToast(this.getUIContext(), '模型暂不可用，已保留规则建议');
      });
  }

  private loadBuildings(): void {
    this.buildingsLoading = true;
    this.buildingsError = '';
    this.state.loadBuildings().then((list: Building[]) => {
      this.buildings = list;
      this.buildingsLoading = false;
      if (this.buildingIndex < 0) {
        if (this.pendingBuildingName.length > 0) {
          this.buildingIndex = this.state.matchBuildingName(list, this.pendingBuildingName);
        } else if (this.draft !== null) {
          this.buildingIndex = this.state.matchBuilding(list, this.draft);
        }
      }
    }).catch((err: Error) => {
      this.buildingsError = err.message;
      this.buildingsLoading = false;
    });
  }

  private selectOptions(): SelectOption[] {
    const options: SelectOption[] = [];
    for (let i = 0; i < this.buildings.length; i++) {
      const opt: SelectOption = { value: this.buildings[i].name };
      options.push(opt);
    }
    return options;
  }

  private pickPhotos(): void {
    const remain: number = Config.MAX_IMAGES - this.photos.length;
    if (remain <= 0) {
      showToast(this.getUIContext(), '最多上传 3 张照片');
      return;
    }
    try {
      const picker: photoAccessHelper.PhotoViewPicker = new photoAccessHelper.PhotoViewPicker();
      const options: photoAccessHelper.PhotoSelectOptions = {
        MIMEType: photoAccessHelper.PhotoViewMIMETypes.IMAGE_TYPE,
        isPhotoTakingSupported: true,
        maxSelectNumber: remain
      };
      picker.select(options).then((result: photoAccessHelper.PhotoSelectResult) => {
        const uris: string[] = result.photoUris;
        const next: UploadDraftFile[] = this.photos.slice();
        this.photoWarning = appendPickedImages(next, uris, 'photo');
        this.photos = next;
      }).catch(() => {
        showToast(this.getUIContext(), '选择照片失败，请重试');
      });
    } catch (e) {
      showToast(this.getUIContext(), '当前设备暂不支持选择照片');
    }
  }

  private removePhoto(index: number): void {
    const next: UploadDraftFile[] = this.photos.slice();
    next.splice(index, 1);
    this.photos = next;
  }

  private submit(): void {
    if (this.submitting) {
      return;
    }
    const text: string = this.desc.trim();
    if (text.length === 0) {
      showToast(this.getUIContext(), '请填写隐患描述');
      return;
    }
    if (this.buildingIndex < 0 || this.buildingIndex >= this.buildings.length) {
      showToast(this.getUIContext(), '请选择隐患发生的楼栋');
      return;
    }
    const building: Building = this.buildings[this.buildingIndex];
    const context: common.UIAbilityContext = this.getUIContext().getHostContext() as common.UIAbilityContext;
    this.submitting = true;
    const task: Promise<CreateHazardResult> = this.resubmitId > 0
      ? this.state.resubmit(context, this.user, this.resubmitId, text, building.id, this.locationDetail.trim(),
        this.submitPhotos())
      : this.state.submit(context, this.user, text, building.id, this.locationDetail.trim(), this.submitPhotos());
    task
      .then((result: CreateHazardResult) => {
        this.submitting = false;
        WidgetRefresher.refresh(context);
        if (this.localDraftId.length > 0) {
          DraftStore.remove(context, this.user.id, this.localDraftId);
        }
        this.onOpenResult(result);
      })
      .catch((err: Error) => {
        this.submitting = false;
        showToast(this.getUIContext(), err.message);
      });
  }

  @Builder
  header() {
    Row() {
      Text(this.resubmitId > 0 ? '重新上报' : '隐患上报').fontSize(22).fontWeight(FontWeight.Bold)
        .fontColor(Theme.TEXT).margin({ left: 8 })
      Blank()
      Text(this.user.name + ' · 切换').fontSize(14).fontColor(Theme.TEXT3).maxLines(1).constraintSize({ maxWidth: '50%' }).padding(10)
        .onClick(() => {
          this.onSwitchUser();
        })
    }
    .width('100%').height(56).padding({ left: 12, right: 8 })
    .backgroundColor(Theme.CARD)
    .shadow({ radius: 20, color: Theme.SHADOW_STRONG, offsetY: 4 })
    .border({ width: { bottom: 1 }, color: Theme.LINE })
    .zIndex(1)
  }

  @Builder
  returnBanner() {
    Row({ space: 8 }) {
      Text('!').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.HIGH)
      Column({ space: 3 }) {
        Text('该上报已被退回补充').fontSize(13).fontWeight(FontWeight.Bold).fontColor(Theme.HIGH)
        Text(this.rejectReason).fontSize(12.8).fontColor(Theme.HIGH).lineHeight(19)
      }
      .alignItems(HorizontalAlign.Start).layoutWeight(1)
    }
    .width('100%').padding({ left: 13, right: 13, top: 11, bottom: 11 })
    .alignItems(VerticalAlign.Top)
    .backgroundColor(Theme.HIGH_SOFT).borderRadius(12)
  }

  @Builder
  photoAddTile() {
    Column({ space: 5 }) {
      SymbolGlyph($r('sys.symbol.camera')).fontSize(24).fontColor([Theme.PRIMARY])
      Text('添加照片').fontSize(13).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
    }
    .width(this.photos.length === 0 ? '100%' : '30%').height(this.photos.length === 0 ? 76 : 88).justifyContent(FlexAlign.Center).backgroundColor(Theme.FILL).borderRadius(11)
    .border({ width: 1.5, color: Theme.LINE, style: BorderStyle.Dashed })
    .onClick(() => {
      this.pickPhotos();
    })
  }

  @Builder
  photosCard() {
    Column() {
      Row() {
        Text('现场照片').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
        Blank()
        Text(this.photos.length.toString() + '/' + Config.MAX_IMAGES.toString()).fontSize(12).fontColor(Theme.TEXT3)
      }
      .width('100%').margin({ bottom: 10 })
      Row({ space: 9 }) {
        ForEach(this.photos, (photo: UploadDraftFile, index: number) => {
          Stack({ alignContent: Alignment.TopEnd }) {
            Image(resolvePreviewUrl(photo.uri)).width('100%').aspectRatio(1).objectFit(ImageFit.Cover).borderRadius(11)
              .onClick(() => {
                this.previewPath = photo.uri;
                this.previewCaption = '现场照片';
              })
            SymbolGlyph($r('sys.symbol.xmark')).fontSize(15).fontColor([$r('app.color.photo_text')]).padding(9).accessibilityText('移除照片')
              .backgroundColor($r('app.color.photo_mask')).borderRadius(11).margin({ top: 5, right: 5 })
              .onClick(() => {
                this.removePhoto(index);
              })
          }
          .width('30%').aspectRatio(1)
        }, (photo: UploadDraftFile, index: number) => photo.uri + index.toString())
        if (this.photos.length < Config.MAX_IMAGES) {
          this.photoAddTile()
        }
      }
      .width('100%')
      Text('点击照片可全屏预览；请在安全位置拍摄，单张不超过 8 MB。')
        .fontSize(12).fontColor(Theme.TEXT3).width('100%').margin({ top: 10 })
      if (this.photoWarning.length > 0) {
        Text(this.photoWarning).fontSize(13).fontColor(Theme.HIGH).width('100%').margin({ top: 6 })
      }
      if (this.resubmitId > 0 && this.lastPhotos.length > 0) {
        Text('已保留原现场照片，新增照片将追加到该事件')
          .fontSize(12).fontColor(Theme.PRIMARY).width('100%').margin({ top: 6 })
        Scroll() {
          Row({ space: 8 }) {
            ForEach(this.lastPhotos, (img: HazardImage) => {
              Image(resolveImageUrl(img.file_path)).width(88).height(88).objectFit(ImageFit.Cover).borderRadius(10)
                .onClick(() => {
                  this.previewPath = img.file_path;
                  this.previewCaption = '原现场照片';
                })
            }, (img: HazardImage) => img.id.toString())
          }
        }.scrollable(ScrollDirection.Horizontal).width('100%').margin({ top: 6 })
      } else if (this.localDraftId.length > 0 && this.submitPhotos().length < this.photos.length) {
        Text('草稿中的原图仅供参考，不随新上报提交。如需配图，请移除原图后重新选择。')
          .fontSize(13).fontColor(Theme.HIGH).width('100%').margin({ top: 6 })
      }
    }
    .width('100%').padding({ top: 16, bottom: 16 })
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  descCard() {
    Column() {
      Row() {
        Text() {
          Span('隐患描述').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
          Span(' *').fontSize(14).fontColor(Theme.HIGH)
        }
        Blank()
        Text(this.desc.length.toString() + '/' + Config.MAX_DESC_LEN.toString())
          .fontSize(12).fontColor(this.desc.length >= 185 ? Theme.HIGH : Theme.TEXT3)
      }
      .width('100%').margin({ bottom: 6 })
      TextArea({
        placeholder: '例如：楼梯口堆放纸箱，堵住消防通道',
        text: this.desc
      }).caretColor(Theme.PRIMARY)
        .maxLength(Config.MAX_DESC_LEN).height(104).fontSize(15).fontColor(Theme.TEXT)
        .placeholderColor(Theme.TEXT3).backgroundColor(Theme.FILL).padding(12).width('100%')
        .borderRadius(Theme.RADIUS_SM).border({ width: 1, color: Theme.LINE })
        .onChange((value: string) => {
          this.desc = value;
        })
      Text(this.showExamples ? '收起示例' : '查看示例').fontSize(14).fontColor(Theme.PRIMARY)
        .padding({ top: 12, bottom: 4 }).onClick(() => { this.showExamples = !this.showExamples; })
      if (this.showExamples) {
        ForEach(EXAMPLES, (example: string) => {
          Text(example).fontSize(14).lineHeight(21).fontColor(Theme.TEXT2).width('100%')
            .padding({ top: 12, bottom: 12 }).border({ width: { bottom: 1 }, color: Theme.LINE })
            .onClick(() => {
              this.desc = example;
              this.showExamples = false;
            })
        }, (example: string) => example)
      }
    }
    .width('100%').padding({ top: 16, bottom: 16 })
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  locationCard() {
    Column() {
      Row() {
        Text('隐患位置').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
        Blank()
        Text('必选楼栋，可补充具体位置').fontSize(12).fontColor(Theme.TEXT3)
      }
      .width('100%').margin({ bottom: 10 })
      if (this.buildingsLoading) {
        Row({ space: 8 }) {
          LoadingProgress().width(18).height(18).color(Theme.PRIMARY)
          Text('正在加载楼栋…').fontSize(14).fontColor(Theme.TEXT3)
        }
        .width('100%').height(46).padding({ left: 13 }).backgroundColor(Theme.FILL).borderRadius(Theme.CARD_RADIUS)
        .border({ width: 1, color: Theme.LINE })
      } else if (this.buildingsError.length > 0) {
        Row({ space: 8 }) {
          Text('!').fontSize(13).fontWeight(FontWeight.Bold).fontColor(Theme.HIGH)
          Text('楼栋加载失败，点击重试').fontSize(14).fontColor(Theme.HIGH).layoutWeight(1)
          SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(18).fontColor([Theme.HIGH])
        }
        .width('100%').height(46).padding({ left: 13, right: 13 }).backgroundColor(Theme.HIGH_SOFT).borderRadius(11)
        .onClick(() => {
          this.loadBuildings();
        })
      } else {
        Select(this.selectOptions())
          .selected(this.buildingIndex >= 0 ? this.buildingIndex : 0)
          .value(this.buildingIndex >= 0 ? this.buildings[this.buildingIndex].name : '请选择楼栋')
          .font({ size: 15 })
          .optionBgColor(Theme.CARD).optionFontColor(Theme.TEXT)
          .selectedOptionBgColor(Theme.PRIMARY_SOFT).selectedOptionFontColor(Theme.PRIMARY)
          .fontColor(this.buildingIndex >= 0 ? Theme.TEXT : Theme.TEXT3)
          .width('100%').height(46).backgroundColor(Theme.FILL).borderRadius(Theme.CARD_RADIUS)
          .onSelect((index: number) => {
            this.buildingIndex = index;
          })
      }
      Row({ space: 8 }) {
        TextInput({ placeholder: '如：二楼东侧楼梯口（选填）', text: this.locationDetail }).caretColor(Theme.PRIMARY).fontColor(Theme.TEXT)
          .maxLength(Config.MAX_LOCATION_LEN).fontSize(15).placeholderColor(Theme.TEXT3).height(46)
          .backgroundColor(Theme.FILL).borderRadius(Theme.CARD_RADIUS).border({ width: 1, color: Theme.LINE }).layoutWeight(1)
          .onChange((value: string) => {
            this.locationDetail = value;
          })
      }
      .width('100%').margin({ top: 10 })
    }
    .width('100%').padding({ top: 16, bottom: 16 })
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    Stack() {
      Column() {
        this.header()
        Scroll() {
          Column({ space: 12 }) {
            if (this.rejectReason.length > 0) {
              this.returnBanner()
            }
            if (this.guidanceVisible) {
              GuidanceCard({
                suggestions: this.guidance.suggestions,
                checklist: this.guidance.checklist,
                source: this.guidance.source,
                modelLoading: this.modelLoading,
                hasReason: this.rejectReason.length > 0,
                onUseModel: () => {
                  this.useModel();
                }
              })
            }
            Column() {
              this.locationCard()
              Divider().color(Theme.LINE)
              this.descCard()
              Divider().color(Theme.LINE)
              this.photosCard()
            }.width('100%').padding({ left: 16, right: 16 }).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
            if (this.resubmitId > 0) {
              Text('重提后将重新研判和派单，72 小时内的重复事件可能合并。')
                .fontSize(13).fontColor(Theme.TEXT3).width('100%')
            }
          }
          .width('100%').padding({ bottom: 16 })
        }
        .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
        Row() {
          Button(this.resubmitId > 0 ? '确认重新上报' : '提交上报')
              .width('100%').height(48).fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
              .backgroundColor(Theme.PRIMARY).borderRadius(13).enabled(!this.submitting)
              .onClick(() => {
                this.submit();
              })
        }.width('100%').padding({ left: 16, right: 16, top: 8, bottom: 10 }).backgroundColor(Theme.CARD)
        TabBar({
          role: this.user.role, current: 'report', unread: this.unread,
          onSelect: (tab: string) => {
            this.onTab(tab);
          }
        })
      }
      .width('100%').height('100%')

      if (this.submitting) {
        Column({ space: 12 }) {
          LoadingProgress().width(46).height(46).color(Theme.PRIMARY)
          Text('正在提交隐患…').fontSize(16).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
          Text('正在确认事件类别和处置部门').fontSize(12).fontColor(Theme.TEXT3)
        }
        .width('100%').height('100%').justifyContent(FlexAlign.Center).backgroundColor(Theme.BG)
      }

      if (this.previewPath.length > 0) {
        PhotoPreview({
          filePath: this.previewPath, caption: this.previewCaption,
          onClose: () => {
            this.previewPath = '';
          }
        })
      }
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
