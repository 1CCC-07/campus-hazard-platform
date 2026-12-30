/**
 * Repository 工厂：页面统一经此获取实现，禁止直接依赖 Mock / HTTP 具体类。
 */
import { Config } from '../common/Config';
import { HazardRepository } from './HazardRepository';
import { MockRepository } from './MockRepository';
import { HttpRepository } from './HttpRepository';

let instance: HazardRepository | null = null;

export function getRepository(): HazardRepository {
  if (instance === null) {
    instance = Config.USE_MOCK ? new MockRepository() : new HttpRepository();
  }
  return instance;
}
