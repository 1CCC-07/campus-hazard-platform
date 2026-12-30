/**
 * 原生传感器中枢：能力探测、订阅/退订、阈值判定、5 分钟冷却、事件列表（≤20）。
 * 仅本机处理，不上传原始数据；任一传感器不可用时逐项降级，不崩溃。
 */
import { sensor } from '@kit.SensorServiceKit';
import { abilityAccessCtrl, common, Permissions } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { SensorEvent, SensorRule, ReportDraft } from '../../domain/models';
import { SENSOR_RULES, evaluate, ruleOf } from '../../domain/sensorRules';

const TAG: string = 'SensorHub';
const MAX_EVENTS: number = 20;

function nowMs(): number {
  return Date.now();
}

function nowIso(): string {
  const d: Date = new Date();
  const pad = (n: number): string => (n < 10 ? '0' + n.toString() : n.toString());
  return d.getFullYear().toString() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' +
    pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}

export class SensorHub {
  available: string[] = [];
  readings: Map<string, number> = new Map<string, number>();
  events: SensorEvent[] = [];
  private lastTrigger: Map<string, number> = new Map<string, number>();
  private exceedSince: Map<string, number> = new Map<string, number>();
  private prevPressure: number = -1;
  private prevPressureAt: number = 0;
  private running: boolean = false;
  private seq: number = 0;
  private onEvent: (e: SensorEvent) => void = () => {
  };
  private onReading: (type: string, value: number) => void = () => {
  };

  /** 动态申请加速度权限；拒绝返回 false（仅该项停用） */
  static async requestAccelerometer(context: common.UIAbilityContext): Promise<boolean> {
    try {
      const perms: Permissions[] = ['ohos.permission.ACCELEROMETER'];
      const atManager: abilityAccessCtrl.AtManager = abilityAccessCtrl.createAtManager();
      const result = await atManager.requestPermissionsFromUser(context, perms);
      return result.authResults.length > 0 && result.authResults[0] === 0;
    } catch (e) {
      return false;
    }
  }

  isRunning(): boolean {
    return this.running;
  }

  readingOf(type: string): number {
    const v: number | undefined = this.readings.get(type);
    return v !== undefined ? v : 0;
  }

  hasReading(type: string): boolean {
    return this.readings.has(type);
  }

  /** Copy of current readings keyed by rule type (for one-way state snapshot) */
  snapshot(): Record<string, number> {
    const out: Record<string, number> = {};
    const keys: string[] = Array.from(this.readings.keys());
    for (let i = 0; i < keys.length; i++) {
      const v: number | undefined = this.readings.get(keys[i]);
      if (v !== undefined) {
        out[keys[i]] = v;
      }
    }
    return out;
  }

  private record(type: string, value: number): void {
    this.readings.set(type, value);
    this.onReading(type, value);
  }

  private maybeTrigger(type: string, value: number): void {
    const rule: SensorRule | null = ruleOf(type);
    if (rule === null) {
      return;
    }
    const now: number = nowMs();
    let exceed: boolean = rule.above ? value > rule.threshold : value < rule.threshold;
    if (!exceed) {
      this.exceedSince.delete(type);
      return;
    }
    if (rule.holdMs > 0) {
      const since: number | undefined = this.exceedSince.get(type);
      if (since === undefined) {
        this.exceedSince.set(type, now);
        return;
      }
      if (now - since < rule.holdMs) {
        return;
      }
    }
    const last: number | undefined = this.lastTrigger.get(type);
    const lastMs: number = last !== undefined ? last : 0;
    if (!evaluate(type, value, lastMs, now)) {
      return;
    }
    this.lastTrigger.set(type, now);
    this.seq = this.seq + 1;
    const ev: SensorEvent = {
      id: this.seq,
      type: type,
      title: rule.title,
      categoryHint: rule.categoryHint,
      severityHint: rule.severityHint,
      description: rule.description + '（当前 ' + value.toFixed(1) + ' ' + rule.unit + '）',
      value: Math.round(value * 10) / 10,
      unit: rule.unit,
      at: nowIso()
    };
    this.events.unshift(ev);
    if (this.events.length > MAX_EVENTS) {
      this.events = this.events.slice(0, MAX_EVENTS);
    }
    this.onEvent(ev);
  }

  /** Probe device sensor capability without subscribing (for capability count before enabling) */
  async probe(): Promise<string[]> {
    try {
      const list: sensor.Sensor[] = await sensor.getSensorList();
      const names: string[] = [];
      for (let i = 0; i < list.length; i++) {
        names.push(list[i].sensorName.toUpperCase());
      }
      this.available = names;
    } catch (e) {
      this.available = [];
    }
    return this.available.slice();
  }

  async start(onEvent: (e: SensorEvent) => void, onReading: (type: string, value: number) => void): Promise<void> {
    if (this.running) {
      return;
    }
    this.onEvent = onEvent;
    this.onReading = onReading;
    this.running = true;
    try {
      const list: sensor.Sensor[] = await sensor.getSensorList();
      this.available = [];
      for (let i = 0; i < list.length; i++) {
        this.available.push(list[i].sensorName.toUpperCase());
      }
    } catch (e) {
      this.available = [];
    }
    this.subscribeAll();
  }

  private has(sensorName: string): boolean {
    return this.available.indexOf(sensorName) >= 0;
  }

  private subscribeAll(): void {
    if (this.has('AMBIENT_LIGHT')) {
      try {
        sensor.on(sensor.SensorId.AMBIENT_LIGHT, (data: sensor.LightResponse) => {
          this.record('ambient_light', data.intensity);
          this.maybeTrigger('ambient_light', data.intensity);
        }, { interval: 1000000000 });
      } catch (e) {
        hilog.warn(0x0000, TAG, 'light subscribe failed');
      }
    }
    if (this.has('AMBIENT_TEMPERATURE')) {
      try {
        sensor.on(sensor.SensorId.AMBIENT_TEMPERATURE, (data: sensor.AmbientTemperatureResponse) => {
          this.record('ambient_temperature', data.temperature);
          this.maybeTrigger('ambient_temperature', data.temperature);
        }, { interval: 2000000000 });
      } catch (e) {
        hilog.warn(0x0000, TAG, 'temp subscribe failed');
      }
    }
    if (this.has('HUMIDITY')) {
      try {
        sensor.on(sensor.SensorId.HUMIDITY, (data: sensor.HumidityResponse) => {
          this.record('humidity', data.humidity);
          this.maybeTrigger('humidity', data.humidity);
        }, { interval: 2000000000 });
      } catch (e) {
        hilog.warn(0x0000, TAG, 'humidity subscribe failed');
      }
    }
    if (this.has('BAROMETER')) {
      try {
        sensor.on(sensor.SensorId.BAROMETER, (data: sensor.BarometerResponse) => {
          const now: number = nowMs();
          if (this.prevPressure >= 0 && now - this.prevPressureAt <= 600000) {
            const delta: number = Math.abs(data.pressure - this.prevPressure);
            this.record('barometer', delta);
            this.maybeTrigger('barometer', delta);
          }
          this.prevPressure = data.pressure;
          this.prevPressureAt = now;
        }, { interval: 2000000000 });
      } catch (e) {
        hilog.warn(0x0000, TAG, 'barometer subscribe failed');
      }
    }
    if (this.has('ACCELEROMETER')) {
      try {
        sensor.on(sensor.SensorId.ACCELEROMETER, (data: sensor.AccelerometerResponse) => {
          const mag: number = Math.sqrt(data.x * data.x + data.y * data.y + data.z * data.z) / 9.80665;
          this.record('accelerometer', mag);
          this.maybeTrigger('accelerometer', mag);
        }, { interval: 200000000 });
      } catch (e) {
        hilog.warn(0x0000, TAG, 'accelerometer subscribe failed');
      }
    }
    if (this.has('MAGNETIC_FIELD')) {
      try {
        sensor.on(sensor.SensorId.MAGNETIC_FIELD, (data: sensor.MagneticFieldResponse) => {
          const mag: number = Math.sqrt(data.x * data.x + data.y * data.y + data.z * data.z);
          this.record('magnetic_field', mag);
          this.maybeTrigger('magnetic_field', mag);
        }, { interval: 1000000000 });
      } catch (e) {
        hilog.warn(0x0000, TAG, 'magnetic subscribe failed');
      }
    }
  }

  stop(): void {
    if (!this.running) {
      return;
    }
    this.running = false;
    try {
      sensor.off(sensor.SensorId.AMBIENT_LIGHT);
    } catch (e) {
    }
    try {
      sensor.off(sensor.SensorId.AMBIENT_TEMPERATURE);
    } catch (e) {
    }
    try {
      sensor.off(sensor.SensorId.HUMIDITY);
    } catch (e) {
    }
    try {
      sensor.off(sensor.SensorId.BAROMETER);
    } catch (e) {
    }
    try {
      sensor.off(sensor.SensorId.ACCELEROMETER);
    } catch (e) {
    }
    try {
      sensor.off(sensor.SensorId.MAGNETIC_FIELD);
    } catch (e) {
    }
    this.exceedSince.clear();
  }

  rules(): SensorRule[] {
    return SENSOR_RULES;
  }

  toDraft(event: SensorEvent): ReportDraft {
    const draft: ReportDraft = {
      description: event.description,
      buildingName: '',
      location: '自动监测 · ' + event.title
    };
    return draft;
  }
}
