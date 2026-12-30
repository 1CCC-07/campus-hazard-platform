import { common } from '@kit.AbilityKit';
import { LocalDraft, UserInfo, emptyUser } from '../../domain/models';
import { Theme } from '../../ui/theme';
import { formatTime } from '../../ui/format';
import { showToast } from '../../ui/AppToast';
import { DraftStore } from '../../app/DraftStore';
import { EmptyView } from '../../ui/EmptyView';

/** 本机草稿箱：撤回保留的上报草稿，可继续编辑（重提）或删除。仅本机、按用户隔离。 */
@Component
export struct DraftBoxPage {
  @Prop user: UserInfo = emptyUser();
  onBack: () => void = () => {
  };
  onEdit: (draft: LocalDraft) => void = () => {
  };

  @State drafts: LocalDraft[] = [];
  @State loading: boolean = true;

  aboutToAppear(): void {
    this.load();
  }

  private ctx(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private load(): void {
    this.loading = true;
    DraftStore.list(this.ctx(), this.user.id).then((list: LocalDraft[]) => {
      this.drafts = list;
      this.loading = false;
    }).catch(() => {
      this.drafts = [];
      this.loading = false;
    });
  }

  private remove(draft: LocalDraft): void {
    DraftStore.remove(this.ctx(), this.user.id, draft.id).then(() => {
      showToast(this.getUIContext(), '草稿已删除');
      this.load();
    });
  }

  @Builder
  header() {
    Row() {
      SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('返回')
        .onClick(() => {
          this.onBack();
        })
      Text('草稿箱').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(20).fontColor([Theme.PRIMARY]).padding(12).accessibilityText('刷新')
        .onClick(() => {
          this.load();
        })
    }
    .width('100%').height(48).padding({ left: 8, right: 8 })
  }

  @Builder
  draftCard(draft: LocalDraft) {
    Column({ space: 8 }) {
      Row({ space: 6 }) {
        Text(draft.buildingName + (draft.location.length > 0 ? ' · ' + draft.location : ''))
          .fontSize(11.5).fontColor(Theme.TEXT3).layoutWeight(1)
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        Text(formatTime(draft.savedAt)).fontSize(11.5).fontColor(Theme.TEXT3)
      }
      .width('100%')
      Text(draft.description).fontSize(16).lineHeight(24).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
        .maxLines(3).textOverflow({ overflow: TextOverflow.Ellipsis }).width('100%')
      Divider().color(Theme.LINE).margin({ top: 4, bottom: 4 })
      Row({ space: 10 }) {
        Text('继续编辑').fontSize(15).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
          .layoutWeight(1).padding({ top: 10, bottom: 10 })
          .onClick(() => {
            this.onEdit(draft);
          })
        Text('删除').fontSize(14).fontColor(Theme.HIGH)
          .width(64).textAlign(TextAlign.End).padding({ top: 10, bottom: 10 })
          .onClick(() => {
            this.remove(draft);
          })
      }
      .width('100%')
    }
    .width('100%').padding(14).backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .alignItems(HorizontalAlign.Start)
  }

  build() {
    Column() {
      this.header()
      if (this.loading) {
        Column({ space: 10 }) {
          LoadingProgress().width(32).height(32).color(Theme.PRIMARY)
          Text('正在加载草稿…').fontSize(13).fontColor(Theme.TEXT3)
        }
        .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
      } else if (this.drafts.length === 0) {
        Column() {
          EmptyView({
            icon: '◇', title: '草稿箱为空',
            desc: '撤回上报时选择「保留到草稿箱」，即可在这里继续编辑并重新提交'
          })
        }
        .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
      } else {
        Scroll() {
          Column({ space: 10 }) {
            ForEach(this.drafts, (draft: LocalDraft) => {
              this.draftCard(draft)
            }, (draft: LocalDraft) => draft.id)
          }
          .width('100%').padding({ left: 16, right: 16, top: 4, bottom: 20 })
        }
        .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
      }
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
