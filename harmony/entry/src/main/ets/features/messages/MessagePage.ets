import { NotificationItem, UserInfo, emptyUser } from '../../domain/models';
import { notifyLabel } from '../../domain/dictionary';
import { Theme } from '../../ui/theme';
import { formatTime } from '../../ui/format';
import { EmptyView } from '../../ui/EmptyView';
import { TabBar } from '../../ui/TabBar';

/** 消息中心：列表与角标均来自外壳唯一快照；点击进入详情，成功加载后由外壳按事件标已读 */
@Component
export struct MessagePage {
  @Prop user: UserInfo = emptyUser();
  @Prop unread: number = 0;
  @Prop items: NotificationItem[] = [];
  @Prop loading: boolean = false;
  @Prop errorMsg: string = '';
  onTab: (tab: string) => void = () => {
  };
  onOpenDetail: (id: number) => void = () => {
  };
  onRetry: () => void = () => {
  };

  @Builder
  header() {
    Row() {
      Text('通知收件箱').fontSize(22).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
      Blank()
      if (this.unread > 0) {
        Text(this.unread.toString() + ' 条未读').fontSize(12).fontWeight(FontWeight.Medium)
          .fontColor(Theme.PRIMARY)
          .padding({ left: 9, right: 9, top: 4, bottom: 4 })
          .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(10)
      } else {
        Text('全部已读').fontSize(12).fontColor(Theme.TEXT3)
          .padding({ left: 9, right: 9, top: 4, bottom: 4 })
      }
    }
    .width('100%').height(56).padding({ left: 16, right: 16 })
    .backgroundColor(Theme.CARD)
    .shadow({ radius: 10, color: Theme.SHADOW_CARD, offsetY: 2 })
    .zIndex(2)
  }

  @Builder
  msgRow(item: NotificationItem) {
    Row({ space: 10 }) {
      Column().width(8).height(8).borderRadius(4)
        .backgroundColor(item.is_read === 0 ? Theme.PRIMARY : Color.Transparent)
        .margin({ top: 6 })
      Column({ space: 7 }) {
        Row({ space: 8 }) {
          Text(notifyLabel(item.type)).fontSize(15).fontWeight(FontWeight.Medium)
            .fontColor(item.type === 'alert' || item.type === 'rejected' || item.type === 'returned' ? Theme.HIGH : Theme.TEXT)
          if (item.is_read === 0) {
            Text('未读').fontSize(11).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
              .padding({ left: 6, right: 6, top: 2, bottom: 2 })
              .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(8).accessibilityText('未读通知')
          }
          Blank()
          Text(formatTime(item.created_at)).fontSize(11).fontColor(Theme.TEXT3)
        }
        .width('100%')
        Text(item.content)
          .fontSize(14).fontWeight(item.is_read === 0 ? FontWeight.Medium : FontWeight.Regular)
          .fontColor(item.is_read === 0 ? Theme.TEXT : Theme.TEXT2)
          .lineHeight(20).width('100%').maxLines(3).textOverflow({ overflow: TextOverflow.Ellipsis })
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
    }
    .width('100%').padding(14)
    .backgroundColor(Theme.CARD)
    .borderRadius(Theme.RADIUS_MD)
    .border({ width: 1, color: Theme.LINE })
    .margin({ bottom: 10 })
    .onClick(() => {
      this.onOpenDetail(item.hazard_id);
    })
  }

  @Builder
  listBlock() {
    if (this.loading) {
      Column({ space: 10 }) {
        LoadingProgress().width(32).height(32).color(Theme.PRIMARY)
        Text('正在加载消息…').fontSize(13).fontColor(Theme.TEXT3)
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else if (this.errorMsg.length > 0) {
      Column() {
        EmptyView({
          icon: '!', title: '加载失败', desc: this.errorMsg, actionText: '重新加载',
          onAction: () => {
            this.onRetry();
          }
        })
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else if (this.items.length === 0) {
      Column() {
        EmptyView({ icon: '✉', title: '暂无消息', desc: '派单、合并、整改进度、验收结果等通知会出现在这里' })
      }
      .width('100%').layoutWeight(1).justifyContent(FlexAlign.Center)
    } else {
      Scroll() {
        Column() {
          ForEach(this.items, (item: NotificationItem) => {
            this.msgRow(item)
          }, (item: NotificationItem) => item.id.toString() + '_' + item.is_read.toString())
        }.width('100%').padding({ left: 16, right: 16, top: 10, bottom: 16 }).backgroundColor(Theme.BG)
      }
      .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
    }
  }

  build() {
    Column() {
      this.header()
      this.listBlock()
      TabBar({
        role: this.user.role, current: 'messages', unread: this.unread,
        onSelect: (tab: string) => {
          this.onTab(tab);
        }
      })
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
