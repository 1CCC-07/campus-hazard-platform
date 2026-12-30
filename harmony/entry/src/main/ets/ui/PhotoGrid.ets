import { Config, resolveImageUrl } from '../common/Config';
import { HazardImage } from '../domain/models';
import { isMockImage } from '../data/HttpClient';
import { Theme } from './theme';

/** 现场照片分组（整改前 / 整改后），点击全屏放大预览 */
@Component
export struct PhotoGrid {
  @Prop label: string = '整改前';
  @Prop images: HazardImage[] = [];
  /** 数据版本：父页每次刷新/变更自增，用于强制重建图片节点（避免复用旧节点导致缩略图空白） */
  @Prop version: number = 0;
  @Prop widthPx: number = 156;
  @Prop heightPx: number = 117;
  onPreview: (filePath: string, caption: string) => void = () => {
  };

  private isAfter(): boolean {
    return this.label === '整改后';
  }

  /** 图片地址：数据版本变化时附带版本参数，强制新建节点重新发起请求（避免节点复用后缩略图空白） */
  private imgUrl(img: HazardImage): string {
    const base: string = resolveImageUrl(img.file_path);
    if (this.version <= 0) {
      return base;
    }
    return base + (base.includes('?') ? '&v=' : '?v=') + this.version.toString();
  }

  @Builder
  tile(img: HazardImage, index: number) {
    Stack({ alignContent: Alignment.TopEnd }) {
      if (Config.USE_MOCK || isMockImage(img.file_path)) {
        Column({ space: 5 }) {
          SymbolGlyph(this.isAfter() ? $r('sys.symbol.checkmark_circle') : $r('sys.symbol.camera'))
            .fontSize(26).fontColor([this.isAfter() ? Theme.LOW : Theme.HIGH])
          Text(this.label + '照片')
            .fontSize(12)
            .fontWeight(FontWeight.Medium)
            .fontColor(img.file_path.includes('/after/') ? Theme.LOW : Theme.HIGH)
          Text('演示占位图')
            .fontSize(10)
            .fontColor(Theme.TEXT3)
        }
        .width('100%')
        .height('100%')
        .justifyContent(FlexAlign.Center)
        .backgroundColor(img.file_path.includes('/after/') ? Theme.LOW_SOFT : Theme.HIGH_SOFT)
      } else {
        Image(this.imgUrl(img))
          .width('100%')
          .height('100%')
          .objectFit(ImageFit.Cover)
      }
      Text((index + 1).toString())
        .fontSize(11)
        .fontWeight(FontWeight.Bold)
        .fontColor($r('app.color.photo_text'))
        .width(20)
        .height(20)
        .textAlign(TextAlign.Center)
        .backgroundColor($r('app.color.photo_mask'))
        .borderRadius(10)
        .margin({ top: 5, right: 5 })
    }
    .width(this.widthPx)
    .height(this.heightPx)
    .borderRadius(11)
    .clip(true)
    .backgroundColor(Theme.FILL)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 12, color: Theme.SHADOW_CARD, offsetY: 2 })
    .onClick(() => {
      this.onPreview(img.file_path, this.label);
    })
  }

  build() {
    Column({ space: 7 }) {
      Row({ space: 6 }) {
        Row()
          .width(3)
          .height(13)
          .backgroundColor(this.isAfter() ? Theme.LOW : Theme.HIGH)
          .borderRadius(2)
        Text(this.label)
          .fontSize(13)
          .fontWeight(FontWeight.Medium)
          .fontColor(this.isAfter() ? Theme.LOW : Theme.HIGH)
        Text(this.images.length.toString() + ' 张 · 点击放大')
          .fontSize(11)
          .fontColor(Theme.TEXT3)
      }
      .width('100%')
      .alignItems(VerticalAlign.Center)

      Scroll() {
        Row({ space: 8 }) {
          ForEach(this.images, (img: HazardImage, index: number) => {
            this.tile(img, index)
          }, (img: HazardImage) => img.id.toString() + ':' + this.version.toString())
        }
      }
      .scrollable(ScrollDirection.Horizontal)
      .scrollBar(BarState.Off)
      .width('100%')
    }
    .width('100%')
  }
}
