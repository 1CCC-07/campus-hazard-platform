/**
 * 审核整改对比卡（鸿蒙端）：左列本次提交、右列所选上次提交（默认紧邻上一次）。
 * - 文字：字符级 LCS 差异，整段用 Text + Span 着色（本次列突出新增，上次列突出删除）；
 * - 照片：两列整改后缩略图并排，点击透传 onPreview(path, caption) 打开全屏预览；
 * - 版本：横向 chips 调取历次提交（“第N次 · 时间”），默认选中 history.length-2。
 * 仅使用既有 domain/data/ui 模块，不引入新依赖；history 缺失（旧后端）时父页不渲染本组件。
 */
import { HazardImage, RectifyHistoryItem, emptyRectifyHistoryItem } from '../../domain/models';
import { Config, resolveImageUrl } from '../../common/Config';
import { isMockImage } from '../../data/HttpClient';
import { formatTime } from '../../ui/format';
import { Theme } from '../../ui/theme';

/** 差异片段类型：same 未变化 / add 本次新增 / del 上次有而本次删除 */
export const DIFF_SAME: string = 'same';
export const DIFF_ADD: string = 'add';
export const DIFF_DEL: string = 'del';

/** 差异片段（相邻同类型字符合并后的一段） */
export class DiffSegment {
  kind: string;
  text: string;

  constructor(kind: string, text: string) {
    this.kind = kind;
    this.text = text;
  }
}

/** 一次对比的差异结果：previous 为上次列片段（same/del），current 为本次列片段（same/add） */
export class DiffResult {
  previous: DiffSegment[];
  current: DiffSegment[];
  added: number;
  removed: number;

  constructor(previous: DiffSegment[], current: DiffSegment[], added: number, removed: number) {
    this.previous = previous;
    this.current = current;
    this.added = added;
    this.removed = removed;
  }
}

/** 按码点切分，避免把 emoji 等代理对拆成两半 */
function splitChars(text: string): string[] {
  const chars: string[] = [];
  let i: number = 0;
  while (i < text.length) {
    const code: number = text.charCodeAt(i);
    if (code >= 0xD800 && code <= 0xDBFF && i + 1 < text.length) {
      const next: number = text.charCodeAt(i + 1);
      if (next >= 0xDC00 && next <= 0xDFFF) {
        chars.push(text.substring(i, i + 2));
        i += 2;
        continue;
      }
    }
    chars.push(text.charAt(i));
    i += 1;
  }
  return chars;
}

/** 追加片段；相邻同类型合并，减少 Span 数量 */
function appendSegment(list: DiffSegment[], kind: string, text: string): void {
  if (text.length === 0) {
    return;
  }
  if (list.length > 0 && list[list.length - 1].kind === kind) {
    list[list.length - 1].text = list[list.length - 1].text + text;
    return;
  }
  list.push(new DiffSegment(kind, text));
}

/**
 * 字符级 LCS 差异：同一份 LCS 对齐结果分别产出上次列（same/del）与本次列（same/add）片段。
 * 整改说明最长 200 字，DP 规模可控；异常超长文本退化为整段新增/删除，避免卡顿。
 */
export function diffTexts(previousText: string, currentText: string): DiffResult {
  const a: string[] = splitChars(previousText);
  const b: string[] = splitChars(currentText);
  const previousSegments: DiffSegment[] = [];
  const currentSegments: DiffSegment[] = [];
  // 先去掉公共前后缀，缩小 DP 规模
  let start: number = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) {
    start++;
  }
  let endA: number = a.length;
  let endB: number = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  if (start > 0) {
    const prefix: string = a.slice(0, start).join('');
    appendSegment(previousSegments, DIFF_SAME, prefix);
    appendSegment(currentSegments, DIFF_SAME, prefix);
  }
  const midA: string[] = a.slice(start, endA);
  const midB: string[] = b.slice(start, endB);
  const n: number = midA.length;
  const m: number = midB.length;
  let added: number = 0;
  let removed: number = 0;
  if (n === 0) {
    if (m > 0) {
      appendSegment(currentSegments, DIFF_ADD, midB.join(''));
      added += m;
    }
  } else if (m === 0) {
    appendSegment(previousSegments, DIFF_DEL, midA.join(''));
    removed += n;
  } else if (n * m > 1440000) {
    // 异常超长文本兜底：整段标记，避免 DP 占用过多内存
    appendSegment(previousSegments, DIFF_DEL, midA.join(''));
    appendSegment(currentSegments, DIFF_ADD, midB.join(''));
    added += m;
    removed += n;
  } else {
    const cols: number = m + 1;
    const dp: number[] = [];
    for (let k = 0; k < (n + 1) * cols; k++) {
      dp.push(0);
    }
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        if (midA[i] === midB[j]) {
          dp[i * cols + j] = dp[(i + 1) * cols + j + 1] + 1;
        } else {
          const down: number = dp[(i + 1) * cols + j];
          const right: number = dp[i * cols + j + 1];
          dp[i * cols + j] = down >= right ? down : right;
        }
      }
    }
    let x: number = 0;
    let y: number = 0;
    while (x < n && y < m) {
      if (midA[x] === midB[y]) {
        appendSegment(previousSegments, DIFF_SAME, midA[x]);
        appendSegment(currentSegments, DIFF_SAME, midA[x]);
        x++;
        y++;
      } else if (dp[(x + 1) * cols + y] >= dp[x * cols + y + 1]) {
        appendSegment(previousSegments, DIFF_DEL, midA[x]);
        removed++;
        x++;
      } else {
        appendSegment(currentSegments, DIFF_ADD, midB[y]);
        added++;
        y++;
      }
    }
    while (x < n) {
      appendSegment(previousSegments, DIFF_DEL, midA[x]);
      removed++;
      x++;
    }
    while (y < m) {
      appendSegment(currentSegments, DIFF_ADD, midB[y]);
      added++;
      y++;
    }
  }
  if (endA < a.length) {
    const suffix: string = a.slice(endA).join('');
    appendSegment(previousSegments, DIFF_SAME, suffix);
    appendSegment(currentSegments, DIFF_SAME, suffix);
  }
  return new DiffResult(previousSegments, currentSegments, added, removed);
}

/** 审核整改对比卡：左本次、右所选上次；版本切换默认紧邻上一次 */
@Component
export struct RectifyCompare {
  /** 历次整改提交（最新在最后）；由父页保证 length >= 2 时渲染，内部仍做防御 */
  @Prop @Watch('onHistoryChanged') history: RectifyHistoryItem[] = [];
  /** 数据版本：父页每次刷新/变更自增，用于强制重建图片节点（避免复用旧节点导致缩略图空白） */
  @Prop version: number = 0;
  onPreview: (filePath: string, caption: string) => void = () => {
  };
  /** 选中的“上次提交”在 history 中的下标（不含当前版本）；默认紧邻上一次（length-2） */
  @State selectedIndex: number = -1;
  private lastSignature: string = '';
  /** 用户所选版本对应的历史标记：历史内容变化后自动回落到默认“紧邻上一次”，不依赖 @Watch 时机 */
  private selectionSig: string = '';
  private cachedKey: string = '';
  private cachedDiff: DiffResult = new DiffResult([], [], 0, 0);

  aboutToAppear(): void {
    this.syncSelection();
  }

  onHistoryChanged(): void {
    this.syncSelection();
  }

  /** 历史内容标记：父页普通重渲染（内容不变）时保留用户所选版本；版本数量/内容变化时回到默认 */
  private signature(): string {
    let sig: string = '';
    for (let i = 0; i < this.history.length; i++) {
      const item: RectifyHistoryItem = this.itemAt(i);
      sig = sig + String(item.version) + ':' + String(item.submitted_at) + ':' +
        this.noteOf(item).length.toString() + ';';
    }
    return sig;
  }

  private defaultSelectedIndex(): number {
    const lastPrev: number = this.history.length - 2;
    return lastPrev >= 0 ? lastPrev : 0;
  }

  private syncSelection(): void {
    const sig: string = this.signature();
    if (sig === this.lastSignature) {
      // 内容未变：只修正越界选择
      if (this.selectedIndex < 0 || this.selectedIndex > this.history.length - 2) {
        this.selectedIndex = this.defaultSelectedIndex();
      }
      return;
    }
    this.lastSignature = sig;
    this.selectionSig = sig;
    this.selectedIndex = this.defaultSelectedIndex();
    this.cachedKey = '';
  }

  /** 安全取某一版本：越界或异常空项返回空快照，避免旧/异常响应导致渲染崩溃 */
  private itemAt(index: number): RectifyHistoryItem {
    if (index < 0 || index >= this.history.length) {
      return emptyRectifyHistoryItem();
    }
    const item: RectifyHistoryItem | null | undefined = this.history[index];
    return item !== undefined && item !== null ? item : emptyRectifyHistoryItem();
  }

  private selectedPrevIndex(): number {
    if (this.history.length < 2) {
      return 0;
    }
    const lastPrev: number = this.history.length - 2;
    if (this.selectionSig !== this.signature()) {
      // 历史内容已变化：默认紧邻上一次（length-2）
      return lastPrev;
    }
    const idx: number = this.selectedIndex;
    if (idx < 0 || idx > lastPrev) {
      return lastPrev;
    }
    return idx;
  }

  private currentItem(): RectifyHistoryItem {
    return this.itemAt(this.history.length - 1);
  }

  private previousItem(): RectifyHistoryItem {
    return this.itemAt(this.selectedPrevIndex());
  }

  /** 可切换的历史版本下标（不含当前版本，最新在最后） */
  private previousIndices(): number[] {
    const list: number[] = [];
    const lastPrev: number = this.history.length - 2;
    for (let i = 0; i <= lastPrev; i++) {
      list.push(i);
    }
    return list;
  }

  /** 版本号：后端从 1 递增；异常缺省时按数组下标回退 */
  private versionNo(item: RectifyHistoryItem, fallback: number): number {
    return item.version > 0 ? item.version : fallback;
  }

  private currentNo(): number {
    return this.versionNo(this.currentItem(), this.history.length);
  }

  private previousNo(): number {
    return this.versionNo(this.previousItem(), this.selectedPrevIndex() + 1);
  }

  private noteOf(item: RectifyHistoryItem): string {
    const note: string | null | undefined = item.note;
    if (note === undefined || note === null) {
      return '';
    }
    return note.trim();
  }

  private imagesOf(item: RectifyHistoryItem): HazardImage[] {
    const list: HazardImage[] | null | undefined = item.images;
    if (list === undefined || list === null) {
      return [];
    }
    return list.filter((img: HazardImage) => img !== undefined && img !== null &&
      img.file_path !== undefined && img.file_path !== null && img.file_path.length > 0);
  }

  private rejectReason(item: RectifyHistoryItem): string {
    const reason: string | null | undefined = item.rejected_reason;
    if (reason === undefined || reason === null) {
      return '';
    }
    return reason.trim();
  }

  private rejectTime(item: RectifyHistoryItem): string {
    const at: string | null | undefined = item.rejected_at;
    if (at === undefined || at === null) {
      return '';
    }
    return at;
  }

  private rejected(item: RectifyHistoryItem): boolean {
    return this.rejectReason(item).length > 0 || this.rejectTime(item).length > 0;
  }

  private stateText(item: RectifyHistoryItem): string {
    if (item.accepted === true) {
      return '已验收通过';
    }
    if (this.rejected(item)) {
      return '已驳回';
    }
    return '待验收';
  }

  private stateColor(item: RectifyHistoryItem): Resource {
    if (item.accepted === true) {
      return Theme.LOW;
    }
    if (this.rejected(item)) {
      return Theme.HIGH;
    }
    return Theme.MEDIUM;
  }

  private stateSoft(item: RectifyHistoryItem): Resource {
    if (item.accepted === true) {
      return Theme.LOW_SOFT;
    }
    if (this.rejected(item)) {
      return Theme.HIGH_SOFT;
    }
    return Theme.MEDIUM_SOFT;
  }

  /** 本次 vs 所选上次的差异（按选中下标 + 两版说明缓存，避免同一次渲染重复计算 LCS） */
  private diff(): DiffResult {
    const prevNote: string = this.noteOf(this.previousItem());
    const curNote: string = this.noteOf(this.currentItem());
    const key: string = this.selectedPrevIndex().toString() + '|' + prevNote + '|' + curNote;
    if (key !== this.cachedKey) {
      this.cachedKey = key;
      this.cachedDiff = diffTexts(prevNote, curNote);
    }
    return this.cachedDiff;
  }

  private imgUrl(img: HazardImage): string {
    const base: string = resolveImageUrl(img.file_path);
    if (this.version <= 0) {
      return base;
    }
    return base + (base.includes('?') ? '&v=' : '?v=') + this.version.toString();
  }

  private isMock(img: HazardImage): boolean {
    return Config.USE_MOCK || isMockImage(img.file_path);
  }

  private currentPhotoCaption(): string {
    return '本次提交（第' + this.currentNo().toString() + '次）· 整改后照片';
  }

  private previousPhotoCaption(): string {
    return '上次提交（第' + this.previousNo().toString() + '次）· 整改后照片';
  }

  @Builder
  photoTile(img: HazardImage, index: number, isCurrent: boolean) {
    Stack({ alignContent: Alignment.TopEnd }) {
      if (this.isMock(img)) {
        Column({ space: 2 }) {
          SymbolGlyph($r('sys.symbol.checkmark_circle')).fontSize(18).fontColor([Theme.LOW])
          Text('整改后').fontSize(9.5).fontColor(Theme.LOW)
        }
        .width('100%').height('100%').justifyContent(FlexAlign.Center).backgroundColor(Theme.LOW_SOFT)
      } else {
        Image(this.imgUrl(img)).width('100%').height('100%').objectFit(ImageFit.Cover)
      }
      Text((index + 1).toString())
        .fontSize(10)
        .fontWeight(FontWeight.Bold)
        .fontColor($r('app.color.photo_text'))
        .width(16)
        .height(16)
        .textAlign(TextAlign.Center)
        .backgroundColor($r('app.color.photo_mask'))
        .borderRadius(8)
        .margin({ top: 4, right: 4 })
    }
    .width(96)
    .height(72)
    .borderRadius(8)
    .clip(true)
    .backgroundColor(Theme.FILL)
    .border({ width: 1, color: Theme.LINE })
    .onClick(() => {
      this.onPreview(img.file_path, isCurrent ? this.currentPhotoCaption() : this.previousPhotoCaption());
    })
  }

  /** 本次提交列（左）：标题 / 验收状态 / 时间 / 说明（突出新增）/ 整改后照片 */
  @Builder
  currentColumn() {
    Column({ space: 6 }) {
      Text('本次提交（第' + this.currentNo().toString() + '次）')
        .fontSize(12.5).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).width('100%').lineHeight(18)
      Text(this.stateText(this.currentItem()))
        .fontSize(10.5).fontWeight(FontWeight.Medium)
        .fontColor(this.stateColor(this.currentItem()))
        .backgroundColor(this.stateSoft(this.currentItem()))
        .padding({ left: 6, right: 6, top: 2, bottom: 2 }).borderRadius(6).maxLines(1)
      Text('提交时间 ' + formatTime(this.currentItem().submitted_at))
        .fontSize(10.5).fontColor(Theme.TEXT3).width('100%')
      Text('整改说明').fontSize(11).fontColor(Theme.TEXT3).width('100%')
      if (this.noteOf(this.currentItem()).length === 0) {
        Text('未填写整改说明').fontSize(12.5).fontColor(Theme.TEXT3).width('100%')
      } else {
        Text() {
          ForEach(this.diff().current, (seg: DiffSegment) => {
            Span(seg.text)
              .fontColor(seg.kind === DIFF_ADD ? Theme.LOW : Theme.TEXT2)
              .fontWeight(seg.kind === DIFF_ADD ? FontWeight.Medium : FontWeight.Regular)
              .textBackgroundStyle({
                color: seg.kind === DIFF_ADD ? Theme.LOW_SOFT : Color.Transparent,
                radius: seg.kind === DIFF_ADD ? 3 : 0
              })
          }, (seg: DiffSegment, index: number) => 'c' + index.toString() + '_' + seg.kind + '_' + seg.text)
        }
        .fontSize(13).lineHeight(20).width('100%')
      }
      Text('整改后照片').fontSize(11).fontColor(Theme.TEXT3).width('100%')
      if (this.imagesOf(this.currentItem()).length === 0) {
        Text('未上传整改后照片').fontSize(12).fontColor(Theme.TEXT3).width('100%')
      } else {
        Scroll() {
          Row({ space: 6 }) {
            ForEach(this.imagesOf(this.currentItem()), (img: HazardImage, index: number) => {
              this.photoTile(img, index, true)
            }, (img: HazardImage) => 'cur_' + img.id.toString() + '_' + this.version.toString())
          }
        }
        .scrollable(ScrollDirection.Horizontal).scrollBar(BarState.Off).width('100%')
      }
    }
    .layoutWeight(1)
    .padding(10)
    .backgroundColor(Theme.FILL)
    .borderRadius(10)
    .alignItems(HorizontalAlign.Start)
  }

  /** 上次提交列（右）：标题 / 状态 / 时间 / 驳回原因与时间 / 说明（突出删除）/ 整改后照片 */
  @Builder
  previousColumn() {
    Column({ space: 6 }) {
      Text('上次提交（第' + this.previousNo().toString() + '次）')
        .fontSize(12.5).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT).width('100%').lineHeight(18)
      Text(this.stateText(this.previousItem()))
        .fontSize(10.5).fontWeight(FontWeight.Medium)
        .fontColor(this.stateColor(this.previousItem()))
        .backgroundColor(this.stateSoft(this.previousItem()))
        .padding({ left: 6, right: 6, top: 2, bottom: 2 }).borderRadius(6).maxLines(1)
      Text('提交时间 ' + formatTime(this.previousItem().submitted_at))
        .fontSize(10.5).fontColor(Theme.TEXT3).width('100%')
      if (this.rejected(this.previousItem())) {
        Column({ space: 2 }) {
          if (this.rejectReason(this.previousItem()).length > 0) {
            Text('驳回原因：' + this.rejectReason(this.previousItem()))
              .fontSize(11.5).fontColor(Theme.HIGH).lineHeight(17).width('100%')
          }
          if (this.rejectTime(this.previousItem()).length > 0) {
            Text('驳回时间 ' + formatTime(this.rejectTime(this.previousItem())))
              .fontSize(10.5).fontColor(Theme.TEXT3).width('100%')
          }
        }
        .width('100%')
        .padding(7)
        .backgroundColor(Theme.HIGH_SOFT)
        .borderRadius(8)
        .alignItems(HorizontalAlign.Start)
      }
      Text('整改说明').fontSize(11).fontColor(Theme.TEXT3).width('100%')
      if (this.noteOf(this.previousItem()).length === 0) {
        Text('未填写整改说明').fontSize(12.5).fontColor(Theme.TEXT3).width('100%')
      } else {
        Text() {
          ForEach(this.diff().previous, (seg: DiffSegment) => {
            Span(seg.text)
              .fontColor(seg.kind === DIFF_DEL ? Theme.HIGH : Theme.TEXT2)
              .fontWeight(seg.kind === DIFF_DEL ? FontWeight.Medium : FontWeight.Regular)
              .decoration({
                type: seg.kind === DIFF_DEL ? TextDecorationType.LineThrough : TextDecorationType.None,
                color: Theme.HIGH
              })
              .textBackgroundStyle({
                color: seg.kind === DIFF_DEL ? Theme.HIGH_SOFT : Color.Transparent,
                radius: seg.kind === DIFF_DEL ? 3 : 0
              })
          }, (seg: DiffSegment, index: number) => 'p' + index.toString() + '_' + seg.kind + '_' + seg.text)
        }
        .fontSize(13).lineHeight(20).width('100%')
      }
      Text('整改后照片').fontSize(11).fontColor(Theme.TEXT3).width('100%')
      if (this.imagesOf(this.previousItem()).length === 0) {
        Text('未上传整改后照片').fontSize(12).fontColor(Theme.TEXT3).width('100%')
      } else {
        Scroll() {
          Row({ space: 6 }) {
            ForEach(this.imagesOf(this.previousItem()), (img: HazardImage, index: number) => {
              this.photoTile(img, index, false)
            }, (img: HazardImage) => 'prev_' + this.selectedPrevIndex().toString() + '_' + img.id.toString() +
              '_' + this.version.toString())
          }
        }
        .scrollable(ScrollDirection.Horizontal).scrollBar(BarState.Off).width('100%')
      }
    }
    .layoutWeight(1)
    .padding(10)
    .backgroundColor(Theme.FILL)
    .borderRadius(10)
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    Column() {
      if (this.history.length >= 2) {
        Column({ space: 9 }) {
          Row({ space: 7 }) {
            Row().width(3).height(15).backgroundColor(Theme.PRIMARY).borderRadius(2)
            Text('整改提交对比').fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
            Blank()
            Text('共 ' + this.history.length.toString() + ' 次提交').fontSize(11.5).fontColor(Theme.TEXT3)
          }
          .width('100%').alignItems(VerticalAlign.Center)

          Text('左列本次提交，右列所选上次提交；绿色为本次新增，红色删除线为上次已删除。')
            .fontSize(11.5).fontColor(Theme.TEXT3).lineHeight(17).width('100%')

          Text('对比版本').fontSize(11).fontColor(Theme.TEXT3).width('100%')
          Scroll() {
            Row({ space: 6 }) {
              ForEach(this.previousIndices(), (idx: number) => {
                Text('第' + this.versionNo(this.itemAt(idx), idx + 1).toString() + '次 · ' +
                  formatTime(this.itemAt(idx).submitted_at))
                  .fontSize(11.5)
                  .fontWeight(idx === this.selectedPrevIndex() ? FontWeight.Medium : FontWeight.Regular)
                  .fontColor(idx === this.selectedPrevIndex() ? Theme.CARD : Theme.TEXT2)
                  .backgroundColor(idx === this.selectedPrevIndex() ? Theme.PRIMARY : Theme.CARD)
                  .padding({ left: 9, right: 9, top: 5, bottom: 5 })
                  .borderRadius(14)
                  .border({ width: 1, color: idx === this.selectedPrevIndex() ? Theme.PRIMARY : Theme.LINE })
                  .onClick(() => {
                    this.selectionSig = this.signature();
                    this.selectedIndex = idx;
                  })
              }, (idx: number) => 'v' + idx.toString() + '_' + this.version.toString() + '_' +
                this.itemAt(idx).submitted_at + '_' +
                this.versionNo(this.itemAt(idx), idx + 1).toString())
            }
          }
          .scrollable(ScrollDirection.Horizontal).scrollBar(BarState.Off).width('100%')

          Row({ space: 8 }) {
            this.currentColumn()
            this.previousColumn()
          }
          .width('100%').alignItems(VerticalAlign.Top)

          Row({ space: 6 }) {
            Text('文字差异：新增 ' + this.diff().added.toString() + ' 字 / 删除 ' +
              this.diff().removed.toString() + ' 字')
              .fontSize(11).fontColor(Theme.TEXT3).layoutWeight(1)
            if (this.diff().added === 0 && this.diff().removed === 0) {
              Text(this.noteOf(this.currentItem()).length === 0 ? '两版均未填写说明' : '两版说明一致')
                .fontSize(11).fontColor(Theme.TEXT3)
            }
          }
          .width('100%').alignItems(VerticalAlign.Center)
        }
        .width('100%')
        .padding(14)
        .backgroundColor(Theme.CARD)
        .borderRadius(Theme.CARD_RADIUS)
        .border({ width: 1, color: Theme.LINE })
        .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 3 })
        .alignItems(HorizontalAlign.Start)
      }
    }
    .width('100%')
  }
}
