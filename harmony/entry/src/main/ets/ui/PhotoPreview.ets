import { Config, resolveImageUrl } from '../common/Config';
import { isMockImage } from '../data/HttpClient';
import { Theme } from './theme';

const MIN_SCALE: number = 1;
const MAX_SCALE: number = 4;
const DOUBLE_TAP_SCALE: number = 2.5;
/** 放大后平移边界估算（vp）：按常见手机屏半宽/半高估算，避免把图片拖出可视区 */
const PAN_HALF_W: number = 180;
const PAN_HALF_H: number = 320;

/** 本地已选图片 URI（相册选择器返回的本机资源及本机绝对路径） */
export function isLocalImageUri(path: string): boolean {
  return /^(file|datashare|content):\/\//.test(path) ||
    path.startsWith('/data/') || path.startsWith('/storage/') || path.startsWith('/mnt/');
}

/** 预览用图片地址：本地 URI 原样使用（resolveImageUrl 只适用于后端相对路径），远程/相对路径走 resolveImageUrl */
export function resolvePreviewUrl(path: string): string {
  if (isLocalImageUri(path)) {
    return path;
  }
  return resolveImageUrl(path);
}

/** 是否走 mock 占位图：mock 模式的远程/相对图片用占位图；本地已选图片仍显示真实图片 */
export function isMockPreview(path: string): boolean {
  if (isLocalImageUri(path)) {
    return false;
  }
  return Config.USE_MOCK || isMockImage(path);
}

/**
 * 全屏图片预览：黑色遮罩 + 双指缩放（1x–4x）+ 放大后拖动 + 双击放大/还原 + 右上角关闭按钮。
 * 点击图片以外的遮罩区域关闭；图片上的单击不会误触关闭（只吞掉图片内的点击）。
 * 兼容远程图片、后端相对路径、本地已选图片 URI 与 Mock 占位图。
 */
@Component
export struct PhotoPreview {
  @Prop @Watch('onFilePathChanged') filePath: string = '';
  @Prop caption: string = '';
  onClose: () => void = () => {
  };

  @State zoomScale: number = 1;
  @State offsetX: number = 0;
  @State offsetY: number = 0;
  private baseScale: number = 1;
  private baseX: number = 0;
  private baseY: number = 0;
  /** 双指缩放进行中：暂停单指拖动，避免缩放时图片抖动 */
  private pinching: boolean = false;
  /** 单击/双击判定：上一次单击的时间与位置（vp） */
  private lastTapMs: number = 0;

  aboutToAppear(): void {
    this.resetTransform();
  }

  /** 切换预览图片时重置缩放与内容区域 */
  onFilePathChanged(): void {
    this.resetTransform();
  }

  /** 还原到 1x 居中（关闭/切换图片/双击还原时调用） */
  private resetTransform(): void {
    this.zoomScale = 1;
    this.offsetX = 0;
    this.offsetY = 0;
    this.baseScale = 1;
    this.baseX = 0;
    this.baseY = 0;
    this.pinching = false;
    this.lastTapMs = 0;
  }

  private clamp(value: number, min: number, max: number): number {
    return value < min ? min : (value > max ? max : value);
  }

  /** 放大后限制平移范围，避免把图片拖出屏幕 */
  private clampOffsets(): void {
    const maxX: number = (this.zoomScale - 1) * PAN_HALF_W;
    const maxY: number = (this.zoomScale - 1) * PAN_HALF_H;
    this.offsetX = this.clamp(this.offsetX, -maxX, maxX);
    this.offsetY = this.clamp(this.offsetY, -maxY, maxY);
  }

  private toggleZoom(): void {
    if (this.zoomScale > 1.01) {
      this.resetTransform();
      return;
    }
    this.zoomScale = DOUBLE_TAP_SCALE;
    this.offsetX = 0;
    this.offsetY = 0;
    this.baseX = 0;
    this.baseY = 0;
  }

  /** 单击不关闭（避免误触）；双击放大 / 放大后双击还原。关闭由右上角按钮负责。 */
  private handleSingleTap(): void {
    const now: number = Date.now();
    const isDouble: boolean = now - this.lastTapMs < 320;

    if (this.zoomScale > 1.01) {
      // 放大状态：双击还原到 1x；单击只记录时间
      if (isDouble) {
        this.resetTransform();
      } else {
        this.lastTapMs = now;
      }
      return;
    }
    if (isDouble) {
      this.lastTapMs = 0;
      this.toggleZoom();
    } else {
      this.lastTapMs = now;
    }
  }

  /** 占位图配色：整改后类说明用绿色，其余用红色（与 PhotoGrid 一致） */
  private isAfterCaption(): boolean {
    return this.caption.indexOf('整改后') >= 0;
  }

  @Builder
  topBar() {
    Row({ space: 8 }) {
      Text(this.caption.length > 0 ? this.caption : '图片预览')
        .fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.photo_text'))
        .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis }).layoutWeight(1)
      if (this.zoomScale > 1.01) {
        Text(this.zoomScale.toFixed(1) + 'x')
          .fontSize(12).fontColor($r('app.color.photo_text'))
          .backgroundColor($r('app.color.photo_mask'))
          .padding({ left: 8, right: 8, top: 4, bottom: 4 }).borderRadius(10)
      }
      SymbolGlyph($r('sys.symbol.xmark')).fontSize(18).fontColor([$r('app.color.photo_text')])
        .padding(10).backgroundColor($r('app.color.photo_mask')).borderRadius(20)
        .accessibilityText('关闭预览')
        .onClick(() => {
          this.onClose();
        })
    }
    .width('100%').padding({ left: 18, right: 14, top: 14, bottom: 6 })
    .alignItems(VerticalAlign.Center)
    .onClick(() => {
      this.onClose();
    })
  }

  @Builder
  bottomBar() {
    Row({ space: 8 }) {
      Text(this.zoomScale > 1.01 ? '双指缩放 · 拖动查看 · 双击还原' : '双指缩放 · 双击放大 · 右上角关闭')
        .fontSize(12.5).fontColor($r('app.color.photo_text')).layoutWeight(1)
      if (this.zoomScale > 1.01) {
        Text('还原')
          .fontSize(12.5).fontWeight(FontWeight.Medium).fontColor($r('app.color.photo_text'))
          .padding({ left: 12, right: 12, top: 6, bottom: 6 })
          .backgroundColor($r('app.color.photo_mask')).borderRadius(14)
          .onClick(() => {
            this.resetTransform();
          })
      }
    }
    .width('100%').padding({ left: 18, right: 16, top: 8, bottom: 22 })
    .alignItems(VerticalAlign.Center)
    .onClick(() => {
      this.onClose();
    })
  }

  build() {
    Column() {
      this.topBar()
      Stack() {
        if (isMockPreview(this.filePath)) {
          // mock 占位图：整块区域点击即可关闭
          Column() {
            Column({ space: 8 }) {
              Text((this.caption.length > 0 ? this.caption : '现场') + '照片')
                .fontSize(17).fontWeight(FontWeight.Bold)
                .fontColor(this.isAfterCaption() ? Theme.LOW : Theme.HIGH)
              Text('演示占位图').fontSize(12).fontColor(Theme.TEXT3)
            }
            .width('86%').height(260).justifyContent(FlexAlign.Center)
            .backgroundColor(this.isAfterCaption() ? Theme.LOW_SOFT : Theme.HIGH_SOFT)
            .borderRadius(16)
          }
          .width('100%').height('100%').justifyContent(FlexAlign.Center)
          .onClick(() => {
            this.onClose();
          })
        } else {
          Image(resolvePreviewUrl(this.filePath))
            .width('100%').height('100%')
            .objectFit(ImageFit.Contain)
            .scale({ x: this.zoomScale, y: this.zoomScale })
            .translate({ x: this.offsetX, y: this.offsetY })
            .gesture(
              GestureGroup(GestureMode.Parallel,
                PinchGesture({ fingers: 2 })
                  .onActionStart(() => {
                    this.pinching = true;
                    this.baseScale = this.zoomScale;
                  })
                  .onActionUpdate((event: GestureEvent) => {
                    this.zoomScale = this.clamp(this.baseScale * event.scale, MIN_SCALE, MAX_SCALE);
                    this.clampOffsets();
                  })
                  .onActionEnd(() => {
                    this.pinching = false;
                    if (this.zoomScale <= 1.01) {
                      this.resetTransform();
                    } else {
                      this.clampOffsets();
                    }
                  })
                  .onActionCancel(() => {
                    this.pinching = false;
                    this.clampOffsets();
                  }),
                PanGesture({ fingers: 1, distance: 4 })
                  .onActionStart(() => {
                    this.baseX = this.offsetX;
                    this.baseY = this.offsetY;
                  })
                  .onActionUpdate((event: GestureEvent) => {
                    if (this.pinching || this.zoomScale <= 1.01) {
                      return;
                    }
                    this.offsetX = this.baseX + event.offsetX;
                    this.offsetY = this.baseY + event.offsetY;
                    this.clampOffsets();
                  })
                  .onActionEnd(() => {
                    this.clampOffsets();
                  }),
                TapGesture({ count: 1 })
                  .onAction(() => {
                    this.handleSingleTap();
                  })
              )
            )
        }
      }
      .width('100%').layoutWeight(1).clip(true)
      this.bottomBar()
    }
    .width('100%').height('100%')
    .backgroundColor($r('app.color.preview'))
  }
}
