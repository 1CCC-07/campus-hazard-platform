import { common } from '@kit.AbilityKit';
import { photoAccessHelper } from '@kit.MediaLibraryKit';
import {
  GuidanceResult, Hazard, HazardImage, LastRectify, UploadDraftFile, UserInfo, emptyGuidanceResult,
  emptyLastRectify, emptyUser, lastRectifyOf
} from '../../domain/models';
import { buildGuidance } from '../../domain/guidance';
import { Config, resolveImageUrl } from '../../common/Config';
import { Theme } from '../../ui/theme';
import { formatTime } from '../../ui/format';
import { appendPickedImages } from '../../data/HttpClient';
import { showToast } from '../../ui/AppToast';
import { getRepository } from '../../data/repository';
import { SeverityTag } from '../../ui/SeverityTag';
import { EmptyView } from '../../ui/EmptyView';
import { GuidanceCard } from '../../ui/GuidanceCard';
import { PhotoPreview } from '../../ui/PhotoPreview';
import { WidgetRefresher } from '../../system/widget/WidgetRefresher';

/** 提交整改：摘要 + 1–3 张整改后照片 + 说明 ≤200 → 提交回详情（驳回后自动回填上次内容） */
@Component
export struct RectifyPage {
  @Prop user: UserInfo = emptyUser();
  @Prop hazardId: number = 0;
  onDone: () => void = () => {
  };
  onBack: () => void = () => {
  };

  @State hazard: Hazard | null = null;
  @State loading: boolean = true;
  @State errorMsg: string = '';
  @State photos: UploadDraftFile[] = [];
  @State photoWarning: string = '';
  @State note: string = '';
  @State submitting: boolean = false;
  @State lastRectify: LastRectify = emptyLastRectify();
  @State guidance: GuidanceResult = emptyGuidanceResult();
  @State rejectReason: string = '';
  @State modelLoading: boolean = false;
  @Link previewPath: string;
  @State previewCaption: string = '整改后照片';

  aboutToAppear(): void {
    this.load();
  }

  private load(): void {
    this.loading = true;
    this.errorMsg = '';
    getRepository().getDetail(this.user.id, this.hazardId).then((data) => {
      this.hazard = data.hazard;
      const lr: LastRectify = lastRectifyOf(data);
      this.lastRectify = lr;
      this.rejectReason = lr.reject_reason;
      if (lr.exist && lr.note.length > 0 && this.note.length === 0) {
        this.note = lr.note;
      }
      this.guidance = buildGuidance(data.hazard.category, lr.reject_reason, 'rectify');
      this.loading = false;
    }).catch((err: Error) => {
      this.errorMsg = err.message;
      this.loading = false;
    });
  }

  /** 「用模型生成」：失败/未配置时保留规则建议（source 仍为 rule） */
  private useModel(): void {
    if (this.modelLoading) {
      return;
    }
    this.modelLoading = true;
    getRepository().refineGuidance(this.user.id, this.hazardId, 'rectify', true)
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

  private canReusePhotos(): boolean {
    return this.photos.length === 0 && this.lastRectify.images.length > 0;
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
        this.photoWarning = appendPickedImages(next, uris, 'after');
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
    if (this.photos.length === 0 && !this.canReusePhotos()) {
      showToast(this.getUIContext(), '请上传整改后照片');
      return;
    }
    const text: string = this.note.trim();
    if (text.length === 0) {
      showToast(this.getUIContext(), '请填写整改说明');
      return;
    }
    const context: common.UIAbilityContext = this.getUIContext().getHostContext() as common.UIAbilityContext;
    this.submitting = true;
    getRepository().submitRectify(context, this.user.id, this.hazardId, text, this.photos)
      .then(() => {
        this.submitting = false;
        WidgetRefresher.refresh(context);
        showToast(this.getUIContext(), '已提交，等待验收');
        this.onDone();
      })
      .catch((err: Error) => {
        this.submitting = false;
        showToast(this.getUIContext(), err.message);
      });
  }

  @Builder
  header() {
    Row() {
      SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回')
        .onClick(() => {
          this.onBack();
        })
      Text('提交整改').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      Text('').width(40)
    }
    .width('100%').height(48).padding({ left: 8, right: 8 })
    .backgroundColor(Theme.CARD)
    .shadow({ radius: 20, color: Theme.SHADOW_STRONG, offsetY: 4 })
    .border({ width: { bottom: 1 }, color: Theme.LINE })
    .zIndex(1)
  }

  @Builder
  summaryCard(h: Hazard) {
    Column({ space: 5 }) {
      Row({ space: 6 }) {
        Text(h.code).fontSize(11.5).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
          .backgroundColor(Theme.PRIMARY_SOFT).padding({ left: 7, right: 7, top: 2, bottom: 2 }).borderRadius(5)
        SeverityTag({ severity: h.severity })
      }
      Text(h.title).fontSize(15.5).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis })
      Text(h.building_name + (h.location_detail.length > 0 ? ' · ' + h.location_detail : ''))
        .fontSize(12).fontColor(Theme.TEXT3)
      Text('要求完成时限：' + formatTime(h.deadline_at)).fontSize(12).fontColor(Theme.TEXT3)
    }
    .width('100%').alignItems(HorizontalAlign.Start)
    .padding({ left: 16, right: 14, top: 14, bottom: 14 })
    .backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
  }

  @Builder
  photoAddTile() {
    Column({ space: 5 }) {
      SymbolGlyph($r('sys.symbol.camera')).fontSize(24).fontColor([Theme.PRIMARY])
      Text('添加照片').fontSize(13).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
    }
    .width('30%').aspectRatio(1).justifyContent(FlexAlign.Center).backgroundColor(Theme.FILL).borderRadius(11)
    .border({ width: 1.5, color: Theme.LINE, style: BorderStyle.Dashed })
    .onClick(() => {
      this.pickPhotos();
    })
  }

  @Builder
  rejectBanner() {
    Row({ space: 8 }) {
      Text('!').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.HIGH)
      Column({ space: 3 }) {
        Text('上次整改被驳回').fontSize(13).fontWeight(FontWeight.Bold).fontColor(Theme.HIGH)
        Text(this.rejectReason).fontSize(12.8).fontColor(Theme.HIGH).lineHeight(19)
      }
      .alignItems(HorizontalAlign.Start).layoutWeight(1)
    }
    .width('100%').padding({ left: 13, right: 13, top: 11, bottom: 11 })
    .alignItems(VerticalAlign.Top)
    .backgroundColor(Theme.HIGH_SOFT).borderRadius(12)
  }

  @Builder
  lastPhotosCard() {
    Column({ space: 8 }) {
      Row() {
        Text('上次提交的整改照片').fontSize(13.5).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Blank()
        Text('可直接沿用 · ' + this.lastRectify.images.length.toString() + ' 张').fontSize(11.5).fontColor(Theme.TEXT3)
      }
      .width('100%')
      Row({ space: 9 }) {
        ForEach(this.lastRectify.images, (img: HazardImage) => {
          Image(resolveImageUrl(img.file_path)).width('30%').aspectRatio(1)
            .objectFit(ImageFit.Cover).borderRadius(10)
            .onClick(() => {
              this.previewPath = img.file_path;
              this.previewCaption = '上次整改照片';
            })
        }, (img: HazardImage) => 'lr' + img.id.toString())
      }
      .width('100%')
      Text('已按上次内容回填整改说明；如未重新选图，提交时将沿用这些照片。')
        .fontSize(11.5).fontColor(Theme.TEXT3).width('100%')
    }
    .width('100%').padding(14).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  formBody(h: Hazard) {
    Scroll() {
      Column({ space: 12 }) {
        if (this.rejectReason.length > 0) {
          this.rejectBanner()
        }
        this.summaryCard(h)
        if (this.lastRectify.exist && this.lastRectify.images.length > 0) {
          this.lastPhotosCard()
        }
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
        Column() {
          Row() {
            Text() {
              Span('整改后照片').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
              Span(' *').fontSize(14).fontColor(Theme.HIGH)
            }
            Blank()
            Text(this.photos.length.toString() + '/' + Config.MAX_IMAGES.toString())
              .fontSize(12).fontColor(this.photos.length === 0 ? Theme.HIGH : Theme.TEXT3)
          }
          .width('100%').margin({ bottom: 10 })
          Row({ space: 9 }) {
            ForEach(this.photos, (photo: UploadDraftFile, index: number) => {
              Stack({ alignContent: Alignment.TopEnd }) {
                Image(photo.uri).width('100%').aspectRatio(1).objectFit(ImageFit.Cover).borderRadius(11)
                  .onClick(() => {
                    this.previewPath = photo.uri;
                    this.previewCaption = '整改后照片';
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
          if (this.photoWarning.length > 0) {
            Text(this.photoWarning).fontSize(13).fontColor(Theme.HIGH).width('100%').margin({ top: 6 })
          }
          if (this.photos.length > 0) {
            Text('点击照片可全屏预览').fontSize(11.5).fontColor(Theme.TEXT3)
              .width('100%').margin({ top: 8 })
          }
          if (this.photos.length === 0 && !this.canReusePhotos()) {
            Text('请上传至少 1 张整改后照片').fontSize(13).fontColor(Theme.TEXT3)
              .width('100%').margin({ top: 10 })
          }
          if (this.canReusePhotos()) {
            Text('未重新选图：本次将沿用上次提交的 ' + this.lastRectify.images.length.toString() + ' 张整改照片')
              .fontSize(12).fontColor(Theme.PRIMARY).width('100%').margin({ top: 6 })
          }
        }
        .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
        .alignItems(HorizontalAlign.Start)

        Column() {
          Row() {
            Text() {
              Span('整改说明').fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
              Span(' *').fontSize(14).fontColor(Theme.HIGH)
            }
            Blank()
            Text(this.note.length.toString() + '/' + Config.MAX_DESC_LEN.toString())
              .fontSize(12).fontColor(this.note.length >= Config.MAX_DESC_LEN - 15 ? Theme.HIGH : Theme.TEXT3)
          }
          .width('100%').margin({ bottom: 6 })
          TextArea({ placeholder: '请说明整改措施与结果，例如：已清理楼梯口堆放的纸箱，消防通道恢复畅通，并张贴禁止堆放提示…', text: this.note }).caretColor(Theme.PRIMARY)
            .maxLength(Config.MAX_DESC_LEN).height(112).fontSize(15).fontColor(Theme.TEXT)
            .placeholderColor(Theme.TEXT3).backgroundColor(Theme.FILL).padding(12).width('100%')
            .borderRadius(Theme.RADIUS_SM).border({ width: 1, color: Theme.LINE })
            .onChange((value: string) => {
              this.note = value;
            })
        }
        .width('100%').padding(15).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
        .alignItems(HorizontalAlign.Start)
        Row({ space: 6 }) {
          SymbolGlyph($r('sys.symbol.info_circle')).fontSize(16).fontColor([Theme.TEXT3])
          Text('由主管或管理员验收。')
            .fontSize(12).fontColor(Theme.TEXT3).lineHeight(18).layoutWeight(1)
        }
        .width('100%').padding({ left: 4, right: 4 }).alignItems(VerticalAlign.Top)
      }
      .width('100%').padding({ left: 16, right: 16, top: 4, bottom: 24 })
    }
    .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
  }

  build() {
    Stack() {
      Column() {
        this.header()
        if (this.loading) {
          Column({ space: 10 }) {
            LoadingProgress().width(32).height(32).color(Theme.PRIMARY)
            Text('正在加载事件信息…').fontSize(13).fontColor(Theme.TEXT3)
          }
          .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
        } else if (this.errorMsg.length > 0) {
          Column() {
            EmptyView({
              icon: '!', title: '加载失败', desc: this.errorMsg, actionText: '重新加载',
              onAction: () => {
                this.load();
              }
            })
          }
          .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
        } else if (this.hazard !== null) {
          this.formBody(this.hazard as Hazard)
          Column() {
            Button(this.rejectReason.length > 0 ? '重新提交整改，等待验收' : '提交整改，等待验收')
              .width('100%').height(48).fontSize(16).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
              .backgroundColor(Theme.PRIMARY).borderRadius(13).enabled(!this.submitting)
              .onClick(() => {
                this.submit();
              })
          }
          .width('100%').padding({ left: 16, right: 16, top: 10, bottom: 14 })
          .backgroundColor(Theme.CARD).border({ width: { top: 1 }, color: Theme.LINE })
        }
      }
      .width('100%').height('100%')

      if (this.submitting) {
        Column({ space: 12 }) {
          LoadingProgress().width(44).height(44).color(Theme.PRIMARY)
          Text('正在提交整改…').fontSize(15).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
          Text('上传整改照片并同步处置进度').fontSize(12).fontColor(Theme.TEXT3)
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
