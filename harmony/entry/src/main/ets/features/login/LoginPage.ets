import { AppearancePicker } from '../../ui/AppearancePicker';
import { Config } from '../../common/Config';
import { LoginResult } from '../../domain/models';
import { Theme } from '../../ui/theme';
import { getRepository } from '../../data/repository';

/** 选择时仅填入账号；联网模式仍需手动输入密码。 */
class DemoAccount {
  label: string;
  username: string;

  constructor(label: string, username: string) {
    this.label = label;
    this.username = username;
  }
}

const DEMO_ACCOUNTS: DemoAccount[] = [
  new DemoAccount('超管', 'admin'),
  new DemoAccount('主管', 'supervisor20'),
  new DemoAccount('复核', 'reviewer22'),
  new DemoAccount('上报人', 'reporter01'),
  new DemoAccount('处置人', 'agent06')
];

/** 登录页：账号密码登录。 */
@Component
export struct LoginPage {
  onLogin: (result: LoginResult) => void = () => {
  };
  @State username: string = '';
  @State password: string = '';
  @State busy: boolean = false;
  @State errorMsg: string = '';

  private fillDemo(a: DemoAccount): void {
    this.username = a.username;
    this.password = '';
    this.errorMsg = '';
  }

  private doLogin(): void {
    if (this.busy) {
      return;
    }
    const u: string = this.username.trim();
    if (u.length === 0) {
      this.errorMsg = '请输入登录账号';
      return;
    }
    if (!Config.USE_MOCK && this.password.length === 0) {
      this.errorMsg = '请输入密码';
      return;
    }
    this.busy = true;
    this.errorMsg = '';
    getRepository().login(u, this.password).then((result: LoginResult) => {
      this.busy = false;
      this.onLogin(result);
    }).catch((err: Error) => {
      this.busy = false;
      this.errorMsg = err.message;
    });
  }

  @State demosVisible: boolean = false;

  build() {
    Scroll() {
      Column() {
        AppearancePicker()
        Row({ space: 9 }) {
          SymbolGlyph($r('sys.symbol.camera')).fontSize(21).fontColor([Theme.PRIMARY])
          Text('校园隐患随手拍').fontColor(Theme.TEXT2).fontSize(16)
        }.width('100%').margin({ top: 48, bottom: 12 })
        Text(Config.USE_MOCK ? '离线演示 · 选择账号' : '平台账号登录').fontSize(24).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
          .width('100%').margin({ bottom: 24 })
        Column() {
          Row() {
            Text('账号').fontSize(15).fontColor(Theme.TEXT).width(48)
            TextInput({ text: this.username, placeholder: '请输入登录账号' }).caretColor(Theme.PRIMARY)
              .layoutWeight(1).height(48).backgroundColor(Theme.CARD)
              .fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3)
              .padding({ left: 12, right: 12 }).fontSize(15)
              .onChange((v: string) => {
                this.username = v;
                this.errorMsg = '';
              })

          }.width('100%').height(60)
          if (!Config.USE_MOCK) {
            Divider().color(Theme.LINE)
            Row() {
              Text('密码').fontSize(15).fontColor(Theme.TEXT).width(48)
              TextInput({ text: this.password, placeholder: '请输入密码' }).caretColor(Theme.PRIMARY)
                .type(InputType.Password).enterKeyType(EnterKeyType.Done).onSubmit(() => { this.doLogin(); })
                .layoutWeight(1).height(48).backgroundColor(Theme.CARD)
                .fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3)
                .padding({ left: 12, right: 12 }).fontSize(15)
                .onChange((v: string) => {
                  this.password = v;
                  this.errorMsg = '';
                })
            }.width('100%').height(60)
          }
        }.width('100%').backgroundColor(Theme.CARD).padding({ left: 16, right: 8 }).borderRadius(14)
        Column() {
          if (this.errorMsg.length > 0) {
            Text(this.errorMsg).fontSize(12).fontColor(Theme.HIGH)
              .width('100%').margin({ top: 10 })
          }

          Button(this.busy ? '登录中…' : '登录')
            .width('100%').height(48).borderRadius(Theme.RADIUS_SM).margin({ top: 20 })
            .backgroundColor(this.busy ? Theme.TEXT3 : Theme.PRIMARY).fontColor(Theme.CARD).fontSize(16).fontWeight(FontWeight.Bold)
            .enabled(!this.busy)
            .onClick(() => {
              this.doLogin();
            })

          Row() {
            Text('演示账号').fontSize(14).fontColor(Theme.TEXT2).layoutWeight(1)
            Text(this.demosVisible ? '收起' : '选择账号').fontSize(14).fontColor(Theme.PRIMARY)
          }.width('100%').height(54).margin({ top: 12 }).onClick(() => { this.demosVisible = !this.demosVisible; })
          if (this.demosVisible) {
            ForEach(DEMO_ACCOUNTS, (a: DemoAccount) => {
              Row({ space: 10 }) {
                Text(a.label).fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
                Text(a.username).fontSize(13).fontColor(Theme.TEXT3).layoutWeight(1)
                Text('填入').fontSize(14).fontColor(Theme.PRIMARY)
              }.width('100%').padding({ top: 13, bottom: 13 })
                .border({ width: { top: 1 }, color: Theme.LINE })
                .onClick(() => {
                  this.fillDemo(a);
                  this.demosVisible = false;
                })
            }, (a: DemoAccount) => a.username)
          }
        }
        .width('100%')
      }
      .width('100%').constraintSize({ maxWidth: 460 }).padding({ left: 24, right: 24, top: 20, bottom: 32 })
    }
    .width('100%')
    .height('100%')
    .backgroundColor(Theme.BG)
    .scrollBar(BarState.Off)
    .align(Alignment.Top)
  }
}
