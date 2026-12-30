/**
 * 任务看板桌面卡片（2*4）。数据由 EntryFormAbility 通过 formBindingData 注入到 LocalStorage。
 * 点击卡片经 postCardAction(ability) 拉起 EntryAbility 并携带目标 Tab。
 */
let storage: LocalStorage = new LocalStorage();

@Entry(storage)
@Component
struct TaskBoardCard {
  @LocalStorageProp('title') title: string = '任务看板';
  @LocalStorageProp('subtitle') subtitle: string = '';
  @LocalStorageProp('c1Label') c1Label: string = '';
  @LocalStorageProp('c1Count') c1Count: string = '0';
  @LocalStorageProp('c2Label') c2Label: string = '';
  @LocalStorageProp('c2Count') c2Count: string = '0';
  @LocalStorageProp('c3Label') c3Label: string = '';
  @LocalStorageProp('c3Count') c3Count: string = '0';
  @LocalStorageProp('latestCode') latestCode: string = '';
  @LocalStorageProp('latestTitle') latestTitle: string = '';
  @LocalStorageProp('latestLocation') latestLocation: string = '';
  @LocalStorageProp('latestStatus') latestStatus: string = '';
  @LocalStorageProp('latestDeadline') latestDeadline: string = '';
  @LocalStorageProp('emptyText') emptyText: string = '暂无待办，保持关注';
  @LocalStorageProp('openTab') openTab: string = 'tasks';

  build() {
    Column({ space: 8 }) {
      Row() {
        Text(this.title)
          .fontSize(14)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.text'))
        Blank()
        Text(this.subtitle)
          .fontSize(11)
          .fontColor($r('app.color.text3'))
      }
      .width('100%')

      Row() {
        Column({ space: 2 }) {
          Text(this.c1Count)
            .fontSize(22)
            .fontWeight(FontWeight.Bold)
            .fontColor($r('app.color.primary'))
          Text(this.c1Label)
            .fontSize(11)
            .fontColor($r('app.color.text3'))
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Center)
        Column().width(1).height(26).backgroundColor($r('app.color.line'))
        Column({ space: 2 }) {
          Text(this.c2Count)
            .fontSize(22)
            .fontWeight(FontWeight.Bold)
            .fontColor($r('app.color.primary'))
          Text(this.c2Label)
            .fontSize(11)
            .fontColor($r('app.color.text3'))
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Center)
        Column().width(1).height(26).backgroundColor($r('app.color.line'))
        Column({ space: 2 }) {
          Text(this.c3Count)
            .fontSize(22)
            .fontWeight(FontWeight.Bold)
            .fontColor($r('app.color.primary'))
          Text(this.c3Label)
            .fontSize(11)
            .fontColor($r('app.color.text3'))
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Center)
      }
      .width('100%')
      .padding({ top: 4, bottom: 4 })

      if (this.latestCode.length > 0) {
        Column({ space: 2 }) {
          Row() {
            Text(this.latestCode)
              .fontSize(10)
              .fontColor($r('app.color.primary'))
            Blank()
            Text(this.latestStatus)
              .fontSize(10)
              .fontColor($r('app.color.text2'))
            Text(' · ' + this.latestDeadline)
              .fontSize(10)
              .fontColor($r('app.color.high'))
          }
          .width('100%')
          Text(this.latestTitle)
            .fontSize(12)
            .fontWeight(FontWeight.Medium)
            .fontColor($r('app.color.text'))
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .width('100%')
          Text(this.latestLocation)
            .fontSize(10)
            .fontColor($r('app.color.text3'))
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .width('100%')
        }
        .width('100%')
        .padding(8)
        .backgroundColor($r('app.color.primary_soft'))
        .borderRadius(8)
        .alignItems(HorizontalAlign.Start)
      } else {
        Text(this.emptyText)
          .fontSize(12)
          .fontColor($r('app.color.text3'))
          .width('100%')
          .textAlign(TextAlign.Center)
          .padding({ top: 10, bottom: 10 })
      }
    }
    .width('100%')
    .height('100%')
    .padding(12)
    .backgroundColor($r('app.color.card'))
    .onClick(() => {
      const params: Record<string, Object> = { 'tab': this.openTab };
      postCardAction(this, {
        action: 'ability',
        bundleName: 'local.demo.campushazard',
        moduleName: 'entry',
        abilityName: 'EntryAbility',
        params: params
      });
    })
  }
}
