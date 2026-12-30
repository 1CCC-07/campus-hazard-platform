import { AppearancePicker } from '../../ui/AppearancePicker';
import { Config } from '../../common/Config';
import { UserInfo, emptyUser } from '../../domain/models';
import { accountRoleLabel } from '../../domain/dictionary';
import { Theme } from '../../ui/theme';
import { initialOf } from '../../ui/format';
import { TabBar } from '../../ui/TabBar';

/**
 * 我的：身份卡 + 常用工具 + 自动监测 + 切换账号 + 关于 + 退出。
 * 手机端不提供管理后台与 AI 助手菜单（AI 助手入口为全局悬浮球）。
 */
@Component
export struct ProfilePage {
  @Prop user: UserInfo = emptyUser();
  @Prop unread: number = 0;
  onTab: (tab: string) => void = () => {
  };
  onSwitchRole: () => void = () => {
  };
  onOpenSensors: () => void = () => {
  };
  onOpenRisk: () => void = () => {
  };
  onOpenDrafts: () => void = () => {
  };

  @State showAbout: boolean = false;

  private primaryKey(): string {
    return this.user.role === 'agent' ? 'tasks' : 'my';
  }

  private primaryLabel(): string {
    if (this.user.role === 'agent') {
      return '我的任务';
    }
    if (this.user.role === 'admin') {
      return '全部事件';
    }
    return '我的上报';
  }

  /** 身份卡副标题：部门 · 职务/单位（有则显示） */
  private subtitle(): string {
    const parts: string[] = [];
    if (this.user.dept.length > 0) {
      parts.push(this.user.dept);
    }
    const title: string | undefined = this.user.title;
    if (title !== undefined && title.length > 0) {
      parts.push(title);
    }
    const org: string | undefined = this.user.org;
    if (org !== undefined && org.length > 0) {
      parts.push(org);
    }
    return parts.join(' · ');
  }

  @Builder
  identityCard() {
    Row({ space: 14 }) {
      Text(initialOf(this.user.name)).fontSize(20).fontWeight(FontWeight.Bold).fontColor(Theme.PRIMARY)
        .width(48).height(48).textAlign(TextAlign.Center).backgroundColor(Theme.PRIMARY_SOFT).borderRadius(24)
      Column({ space: 5 }) {
        Row({ space: 8 }) {
          Text(this.user.name).fontSize(22).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
            .maxLines(1).constraintSize({ maxWidth: '58%' })
          // 账号细分身份：管理员 / 主管 / 复核员 / 处置人 / 上报人
          Text(accountRoleLabel(this.user)).fontSize(12).fontWeight(FontWeight.Medium).fontColor(Theme.PRIMARY)
            .padding({ left: 8, right: 8, top: 3, bottom: 3 })
            .backgroundColor(Theme.PRIMARY_SOFT).borderRadius(10).maxLines(1)
        }.alignItems(VerticalAlign.Center)
        Text(this.subtitle().length > 0 ? this.subtitle() : '校园隐患随手拍')
          .fontSize(13).fontColor(Theme.TEXT3).maxLines(1)
      }.alignItems(HorizontalAlign.Start).layoutWeight(1)
      Text(this.unread > 0 ? this.unread.toString() + ' 条未读' : '消息').fontSize(14).fontColor(Theme.PRIMARY)
        .padding(10).onClick(() => { this.onTab('messages'); })
    }
    .width('100%').padding(16)
    .backgroundColor(Theme.CARD).borderRadius(Theme.CARD_RADIUS)
    .border({ width: 1, color: Theme.LINE })
    .shadow({ radius: 16, color: Theme.SHADOW_CARD, offsetY: 4 })
  }

  @Builder
  menuRow(icon: Resource, label: string, onTap: () => void) {
    Row({ space: 12 }) {
      SymbolGlyph(icon).fontSize(19).fontColor([Theme.TEXT2])
      Text(label).fontSize(16).fontColor(Theme.TEXT).layoutWeight(1)
      SymbolGlyph($r('sys.symbol.chevron_right')).fontSize(14).fontColor([Theme.TEXT3])
    }
    .width('100%').padding({ top: 16, bottom: 16 })
    .onClick(() => {
      onTap();
    })
  }

  @Builder
  aboutBlock() {
    Text('校园隐患随手拍 · 鸿蒙版 0.1.0').fontSize(14).fontColor(Theme.TEXT3)
      .width('100%').textAlign(TextAlign.Center).padding(8)
  }

  build() {
    Column() {
      Scroll() {
        Column({ space: 12 }) {
          this.identityCard()
          Text('外观').fontSize(14).fontColor(Theme.TEXT3).width('100%')
          AppearancePicker()
          Text('常用工具').fontSize(14).fontColor(Theme.TEXT3).width('100%').margin({ top: 12 })
          Column() {
            this.menuRow($r('sys.symbol.list_bullet'), this.primaryLabel(), () => { this.onTab(this.primaryKey()); })
            Divider().color(Theme.LINE)
            this.menuRow($r('sys.symbol.folder'), '草稿箱', () => { this.onOpenDrafts(); })
            Divider().color(Theme.LINE)
            if (!Config.USE_MOCK) {
              this.menuRow($r('sys.symbol.exclamationmark_triangle'), '风险预警', () => { this.onOpenRisk(); })
              Divider().color(Theme.LINE)
            }
            this.menuRow($r('sys.symbol.bell'), '自动监测', () => { this.onOpenSensors(); })
          }
          .width('100%').padding({ left: 16, right: 16 }).backgroundColor(Theme.CARD)
          .borderRadius(Theme.CARD_RADIUS).border({ width: 1, color: Theme.LINE })
          Text('账号与应用').fontSize(14).fontColor(Theme.TEXT3).width('100%').margin({ top: 10 })
          Column() {
            this.menuRow($r('sys.symbol.arrow_left_arrow_right'), '切换账号', () => { this.onSwitchRole(); })
            Divider().color(Theme.LINE)
            this.menuRow($r('sys.symbol.info_circle'), '关于', () => { this.showAbout = !this.showAbout; })
          }
          .width('100%').padding({ left: 14, right: 14 }).backgroundColor(Theme.CARD)
          .borderRadius(Theme.CARD_RADIUS).border({ width: 1, color: Theme.LINE })

          if (this.showAbout) {
            this.aboutBlock()
          }

          Button('退出登录')
            .width('100%').height(48).fontSize(16).fontColor(Theme.TEXT2).backgroundColor(Theme.CARD)
            .borderRadius(Theme.CARD_RADIUS)
            .border({ width: 1, color: Theme.LINE })
            .onClick(() => { this.onSwitchRole(); })
        }
        .width('100%').padding({ left: 16, right: 16, top: 20, bottom: 24 })
      }
      .layoutWeight(1).scrollBar(BarState.Off).align(Alignment.Top)
      TabBar({
        role: this.user.role, current: 'profile', unread: this.unread,
        onSelect: (tab: string) => {
          this.onTab(tab);
        }
      })
    }
    .width('100%').height('100%').backgroundColor(Theme.BG)
  }
}
