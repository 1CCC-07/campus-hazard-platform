import { UserInfo } from '../../domain/models';
import { Theme } from '../../ui/theme';
import { initialOf } from '../../ui/format';
import { showToast } from '../../ui/AppToast';

/** 人工派单弹层：选择处置人 + 采用建议 + 时限与备注 */
@Component
export struct DispatchSheet {
  @Prop agents: UserInfo[] = [];
  @Prop agentsLoading: boolean = false;
  @Prop agentsError: string = '';
  @Prop busy: boolean = false;
  @Prop initialAssigneeId: number = 0;
  @Prop initialHours: number = 24;
  @Prop initialDepartment: string = '';
  @Prop hasRecommendation: boolean = false;
  @Prop recommendedAssigneeName: string = '';
  @Prop recommendedRemark: string = '';
  onAdopt: () => void = () => {
  };
  onRetry: () => void = () => {
  };
  onCancel: () => void = () => {
  };
  onConfirm: (assigneeId: number, hours: number, remark: string) => void = () => {
  };

  @State targetId: number = 0;
  @State hoursText: string = '24';
  @State remark: string = '';

  aboutToAppear(): void {
    this.targetId = this.initialAssigneeId;
    this.hoursText = this.initialHours.toString();
  }

  /** 当前选中处置人的展示文案（推荐人可能不在处置人列表中） */
  private selectedLabel(): string {
    for (let i = 0; i < this.agents.length; i++) {
      if (this.agents[i].id === this.targetId) {
        return this.agents[i].name + ' · ' + this.agents[i].dept;
      }
    }
    if (this.targetId > 0 && this.targetId === this.initialAssigneeId && this.recommendedAssigneeName.length > 0) {
      return this.recommendedAssigneeName + (this.initialDepartment.length > 0 ? ' · ' + this.initialDepartment : '');
    }
    return this.targetId > 0 ? ('ID ' + this.targetId.toString()) : '未选择';
  }

  @Builder
  agentRow(agent: UserInfo) {
    Row({ space: 10 }) {
      Text(initialOf(agent.name)).fontSize(15).fontWeight(FontWeight.Bold).fontColor(Theme.CARD)
        .width(34).height(34).textAlign(TextAlign.Center)
        .backgroundColor(this.targetId === agent.id ? Theme.PRIMARY : Theme.TEXT3).borderRadius(17)
      Column({ space: 2 }) {
        Text(agent.name).fontSize(14).fontWeight(FontWeight.Medium).fontColor(Theme.TEXT)
        Text(agent.dept).fontSize(11.5).fontColor(Theme.TEXT3)
      }
      .alignItems(HorizontalAlign.Start).layoutWeight(1)
      Text(this.targetId === agent.id ? '已选' : '选择').fontSize(12).fontWeight(FontWeight.Medium)
        .fontColor(this.targetId === agent.id ? Theme.PRIMARY : Theme.TEXT3)
    }
    .width('100%').padding({ left: 10, right: 10, top: 8, bottom: 8 }).borderRadius(10)
    .backgroundColor(this.targetId === agent.id ? Theme.PRIMARY_SOFT : Theme.BG)
    .onClick(() => {
      this.targetId = agent.id;
    })
  }

  build() {
    Stack({ alignContent: Alignment.Bottom }) {
      Column().width('100%').height('100%').backgroundColor($r('app.color.scrim'))
        .onClick(() => {
          this.onCancel();
        })
      Scroll() {
        Column({ space: 10 }) {
        Text('人工派单').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text('选择处置人并设置处置时限，派单后处置人将收到任务通知').fontSize(12.5).fontColor(Theme.TEXT3).width('100%')
        if (this.hasRecommendation) {
          Button('一键采用建议（' + this.initialDepartment + ' / ' + this.initialHours.toString() + 'h）')
            .width('100%').height(38).fontSize(13).fontColor(Theme.PRIMARY).backgroundColor(Theme.PRIMARY_SOFT)
            .borderRadius(10)
            .onClick(() => {
              if (this.initialAssigneeId > 0) {
                this.targetId = this.initialAssigneeId;
              } else {
                showToast(this.getUIContext(), '建议部门暂无可选处置人，请手动选择');
              }
              this.hoursText = this.initialHours.toString();
              if (this.remark.length === 0 && this.recommendedRemark.length > 0) {
                this.remark = this.recommendedRemark;
              }
              this.onAdopt();
            })
        }
        Row({ space: 4 }) {
          Text('当前处置人').fontSize(12).fontColor(Theme.TEXT3)
          Text(this.selectedLabel()).fontSize(12).fontWeight(FontWeight.Medium)
            .fontColor(this.targetId > 0 ? Theme.PRIMARY : Theme.HIGH)
            .layoutWeight(1).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis })
        }
        .width('100%')
        if (this.agentsLoading) {
          Row({ space: 8 }) {
            LoadingProgress().width(18).height(18).color(Theme.PRIMARY)
            Text('正在加载处置人…').fontSize(13).fontColor(Theme.TEXT3)
          }
          .width('100%').height(60)
        } else if (this.agentsError.length > 0) {
          Row({ space: 8 }) {
            Text(this.agentsError).fontSize(12.5).fontColor(Theme.HIGH).layoutWeight(1)
            Text('重试').fontSize(12.5).fontColor(Theme.PRIMARY)
              .onClick(() => {
                this.onRetry();
              })
          }
          .width('100%')
        } else {
          Scroll() {
            Column({ space: 7 }) {
              ForEach(this.agents, (agent: UserInfo) => {
                this.agentRow(agent)
              }, (agent: UserInfo) => agent.id.toString())
            }
            .width('100%')
          }
          .width('100%').height(180).scrollBar(BarState.Off).align(Alignment.Top)
        }
        Row({ space: 8 }) {
          Text('处置时限').fontSize(13).fontColor(Theme.TEXT2).width(62)
          TextInput({ placeholder: '1–720 小时', text: this.hoursText }).caretColor(Theme.PRIMARY).type(InputType.Number)
            .maxLength(3).fontSize(14).height(42).fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3).backgroundColor(Theme.FILL).borderRadius(Theme.RADIUS_SM)
            .border({ width: 1, color: Theme.LINE }).layoutWeight(1)
            .onChange((value: string) => {
              this.hoursText = value;
            })
          Text('小时').fontSize(13).fontColor(Theme.TEXT3)
        }
        .width('100%')
        TextArea({ placeholder: '派单备注（选填）', text: this.remark }).caretColor(Theme.PRIMARY).maxLength(200).height(64)
          .fontSize(14).fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3).backgroundColor(Theme.FILL).borderRadius(Theme.RADIUS_SM).border({ width: 1, color: Theme.LINE }).width('100%')
          .onChange((value: string) => {
            this.remark = value;
          })
        Row({ space: 10 }) {
          Button('取消').layoutWeight(1).height(44).fontSize(15).fontColor(Theme.TEXT2)
            .backgroundColor(Theme.FILL).borderRadius(12)
            .onClick(() => {
              this.onCancel();
            })
          Button(this.busy ? '派单中…' : '确认派单').layoutWeight(1).height(44).fontSize(15)
            .fontWeight(FontWeight.Bold).fontColor(Theme.CARD).backgroundColor(Theme.PRIMARY).borderRadius(12)
            .enabled(!this.busy)
            .onClick(() => {
              const hours: number = Number.parseInt(this.hoursText, 10);
              this.onConfirm(this.targetId, Number.isNaN(hours) ? 0 : hours, this.remark.trim());
            })
        }
        .width('100%').margin({ top: 2 })
      }
      .width('100%').padding({ left: 16, right: 16, top: 18, bottom: 22 }).backgroundColor(Theme.CARD)
      .alignItems(HorizontalAlign.Start)
      }.width('100%').constraintSize({ maxHeight: '92%' }).scrollBar(BarState.Auto)
        .borderRadius({ topLeft: 14, topRight: 14 }).clip(true).backgroundColor(Theme.CARD)
    }
    .width('100%').height('100%')
  }
}

/** 验收驳回弹层：必填原因 */
@Component
export struct RejectSheet {  @Prop busy: boolean = false;
  onCancel: () => void = () => {
  };
  onConfirm: (remark: string) => void = () => {
  };

  @State remark: string = '';

  build() {
    Stack({ alignContent: Alignment.Bottom }) {
      Column().width('100%').height('100%').backgroundColor($r('app.color.scrim'))
        .onClick(() => {
          this.onCancel();
        })
      Scroll() {
        Column({ space: 10 }) {
        Text('驳回整改').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text('请填写驳回原因（必填），处置人将收到通知并重新整改').fontSize(12.5).fontColor(Theme.TEXT3).width('100%')
        TextArea({ placeholder: '例如：照片不清晰，请补充整改后全景照片', text: this.remark }).caretColor(Theme.PRIMARY).maxLength(200)
          .height(92).fontSize(14.5).fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3).backgroundColor(Theme.FILL).borderRadius(Theme.RADIUS_SM)
          .border({ width: 1, color: Theme.LINE }).width('100%')
          .onChange((value: string) => {
            this.remark = value;
          })
        Row({ space: 10 }) {
          Button('取消').layoutWeight(1).height(44).fontSize(15).fontColor(Theme.TEXT2)
            .backgroundColor(Theme.FILL).borderRadius(12)
            .onClick(() => {
              this.onCancel();
            })
          Button('确认驳回').layoutWeight(1).height(44).fontSize(15).fontWeight(FontWeight.Bold)
            .fontColor(Theme.CARD).backgroundColor(Theme.HIGH).borderRadius(12)
            .onClick(() => {
              this.onConfirm(this.remark.trim());
            })
        }
        .width('100%').margin({ top: 4 })
      }
      .width('100%').padding({ left: 16, right: 16, top: 18, bottom: 22 }).backgroundColor(Theme.CARD)
      .alignItems(HorizontalAlign.Start)
      }.width('100%').constraintSize({ maxHeight: '92%' }).scrollBar(BarState.Auto)
        .borderRadius({ topLeft: 14, topRight: 14 }).clip(true).backgroundColor(Theme.CARD)
    }
    .width('100%').height('100%')
  }
}

/** 退回补充弹层：退回原因必填（仅管理员对待派单/已派单事件可用） */
@Component
export struct ReturnSheet {
  @Prop busy: boolean = false;
  onCancel: () => void = () => {
  };
  onConfirm: (reason: string) => void = () => {
  };

  @State reason: string = '';

  build() {
    Stack({ alignContent: Alignment.Bottom }) {
      Column().width('100%').height('100%').backgroundColor($r('app.color.scrim'))
        .onClick(() => {
          this.onCancel();
        })
      Scroll() {
        Column({ space: 10 }) {
        Text('退回补充').fontSize(17).fontWeight(FontWeight.Bold).fontColor(Theme.TEXT)
        Text('请填写退回原因（必填），上报人将收到通知并修改后重新上报').fontSize(12.5)
          .fontColor(Theme.TEXT3).width('100%')
        TextArea({ placeholder: '例如：位置描述不清，请补充具体楼层与位置，并附更清晰的现场照片', text: this.reason }).caretColor(Theme.PRIMARY)
          .maxLength(200).height(92).fontSize(14.5).fontColor(Theme.TEXT).placeholderColor(Theme.TEXT3).backgroundColor(Theme.FILL).borderRadius(Theme.RADIUS_SM)
          .border({ width: 1, color: Theme.LINE }).width('100%')
          .onChange((value: string) => {
            this.reason = value;
          })
        Row({ space: 10 }) {
          Button('取消').layoutWeight(1).height(44).fontSize(15).fontColor(Theme.TEXT2)
            .backgroundColor(Theme.FILL).borderRadius(12)
            .onClick(() => {
              this.onCancel();
            })
          Button(this.busy ? '退回中…' : '确认退回').layoutWeight(1).height(44).fontSize(15)
            .fontWeight(FontWeight.Bold).fontColor(Theme.CARD).backgroundColor(Theme.HIGH).borderRadius(12)
            .enabled(!this.busy)
            .onClick(() => {
              if (this.reason.trim().length === 0) {
                showToast(this.getUIContext(), '请填写退回原因');
                return;
              }
              this.onConfirm(this.reason.trim());
            })
        }
        .width('100%').margin({ top: 4 })
      }
      .width('100%').padding({ left: 16, right: 16, top: 18, bottom: 22 }).backgroundColor(Theme.CARD)
      .alignItems(HorizontalAlign.Start)
      }.width('100%').constraintSize({ maxHeight: '92%' }).scrollBar(BarState.Auto)
        .borderRadius({ topLeft: 14, topRight: 14 }).clip(true).backgroundColor(Theme.CARD)
    }
    .width('100%').height('100%')
  }
}
