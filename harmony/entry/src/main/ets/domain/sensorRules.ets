/**
 * 传感器监测规则（原生 Sensor Service Kit）。阈值集中配置，页面只读取。
 * 边界值（=阈值）不触发；同类型 5 分钟冷却，避免重复事件。
 */
import { SensorRule } from './models';

export const SENSOR_COOLDOWN_MS: number = 5 * 60 * 1000;

export const SENSOR_RULES: SensorRule[] = [
  {
    type: 'ambient_light', sensor: 'AMBIENT_LIGHT', title: '照明不足', unit: 'lux',
    threshold: 20, above: false, holdMs: 30000, cooldownMs: SENSOR_COOLDOWN_MS,
    categoryHint: 'traffic', severityHint: 'low',
    description: '环境光照持续低于 20 lux，疑似照明不足'
  },
  {
    type: 'ambient_temperature', sensor: 'AMBIENT_TEMPERATURE', title: '异常高温', unit: '℃',
    threshold: 38, above: true, holdMs: 0, cooldownMs: SENSOR_COOLDOWN_MS,
    categoryHint: 'electric', severityHint: 'medium',
    description: '环境温度高于 38℃，疑似异常高温或设备发热'
  },
  {
    type: 'humidity', sensor: 'HUMIDITY', title: '高湿/渗水', unit: '%',
    threshold: 85, above: true, holdMs: 0, cooldownMs: SENSOR_COOLDOWN_MS,
    categoryHint: 'environment', severityHint: 'medium',
    description: '相对湿度高于 85%，疑似积水渗水或环境潮湿'
  },
  {
    type: 'barometer', sensor: 'BAROMETER', title: '气压骤变', unit: 'hPa',
    threshold: 8, above: true, holdMs: 600000, cooldownMs: SENSOR_COOLDOWN_MS,
    categoryHint: 'facility', severityHint: 'medium',
    description: '10 分钟内气压变化超过 8 hPa，疑似气压骤变'
  },
  {
    type: 'accelerometer', sensor: 'ACCELEROMETER', title: '冲击/跌落', unit: 'g',
    threshold: 4, above: true, holdMs: 0, cooldownMs: SENSOR_COOLDOWN_MS,
    categoryHint: 'facility', severityHint: 'medium',
    description: '加速度合矢量超过 4g，疑似剧烈冲击或跌落'
  },
  {
    type: 'magnetic_field', sensor: 'MAGNETIC_FIELD', title: '磁场异常', unit: 'µT',
    threshold: 600, above: true, holdMs: 0, cooldownMs: SENSOR_COOLDOWN_MS,
    categoryHint: 'electric', severityHint: 'medium',
    description: '磁场模长超过 600 µT，疑似电气设备磁场异常'
  }
];

export function ruleOf(type: string): SensorRule | null {
  for (let i = 0; i < SENSOR_RULES.length; i++) {
    if (SENSOR_RULES[i].type === type) {
      return SENSOR_RULES[i];
    }
  }
  return null;
}

/** 阈值判断：above=true 时需严格大于阈值；above=false 时需严格小于阈值 */
export function thresholdExceeded(rule: SensorRule, value: number): boolean {
  if (rule.above) {
    return value > rule.threshold;
  }
  return value < rule.threshold;
}

/**
 * 纯函数判定：是否应触发事件。
 * 冷却期内不重复触发；=阈值不触发。
 */
export function evaluate(type: string, value: number, lastTriggerAtMs: number, nowMs: number): boolean {
  const rule: SensorRule | null = ruleOf(type);
  if (rule === null) {
    return false;
  }
  if (!thresholdExceeded(rule, value)) {
    return false;
  }
  if (lastTriggerAtMs > 0 && nowMs - lastTriggerAtMs < rule.cooldownMs) {
    return false;
  }
  return true;
}
