/**
 * 统一业务异常：code 与 message 与后端错误码/中文提示保持一致。
 * Mock 与 HTTP 实现均抛出 AppError，页面只需展示 message。
 */
export class AppError extends Error {
  code: number;

  constructor(message: string, code: number = 40000) {
    super(message);
    this.code = code;
  }
}
