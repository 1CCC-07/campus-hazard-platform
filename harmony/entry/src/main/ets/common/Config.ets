/**
 * 默认为离线演示。需要联网时请先配置可信服务根地址，再切换为真实请求。
 */
export class Config {
  /** true：使用 data/MockSeed.ets 内置演示数据；false：走真实 HTTP 请求 */
  static readonly USE_MOCK: boolean = true;

  /** 后端服务根地址（不含 /api/v1） */
  static readonly BASE_ORIGIN: string = '';

  /** API 前缀 */
  static readonly API_PREFIX: string = '/api/v1';

  /** 完整 Base URL：由 BASE_ORIGIN + API_PREFIX 派生，联调只需修改 BASE_ORIGIN */
  static readonly BASE_URL: string = Config.BASE_ORIGIN + Config.API_PREFIX;

  /** 是否输出请求日志（release 可关闭） */
  static readonly LOG_ENABLED: boolean = false;

  /** 网络超时（毫秒） */
  static readonly CONNECT_TIMEOUT: number = 15000;
  static readonly READ_TIMEOUT: number = 20000;
  /** 模型默认 20 秒才回退规则；给研判、上传及落库留出余量，避免客户端先报失败。 */
  static readonly AI_READ_TIMEOUT: number = 45000;

  /** 业务约束 */
  static readonly MAX_IMAGES: number = 3;
  static readonly MAX_DESC_LEN: number = 200;
  static readonly MAX_LOCATION_LEN: number = 100;
  static readonly PAGE_SIZE: number = 50;

  /** 演示环境固定管理员（人工派单 / 验收演示时使用） */
  static readonly DEMO_ADMIN_ID: number = 4;
}

/** 旧撤回草稿保存的是绝对地址；上传图片沿用 /uploads/ 路径，不沿用旧主机或协议。 */
export function resolveImageUrl(filePath: string): string {
  if (Config.USE_MOCK || Config.BASE_ORIGIN.length === 0) {
    return '';
  }
  const path: string = filePath.replace(/^(?:https?:)?\/\/[^/?#]+\/uploads\//i, '/uploads/');
  if (/^https:\/\//i.test(path)) {
    return path;
  }
  if (/^http:\/\//i.test(path)) {
    return '';
  }
  return Config.BASE_ORIGIN + (path.startsWith('/') ? path : '/' + path);
}
