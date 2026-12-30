/**
 * HTTP 基础能力：统一信封解析、Bearer 会话令牌携带、401 未认证回调、手工 multipart。
 * 失败统一抛 AppError；端上不保存任何大模型 Key，不记录明文令牌。
 */
import { http } from '@kit.NetworkKit';
import { deviceInfo } from '@kit.BasicServicesKit';
import { fileIo as fs } from '@kit.CoreFileKit';
import { util } from '@kit.ArkTS';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { Config } from '../common/Config';
import { UploadDraftFile } from '../domain/models';
import { AppError } from '../domain/errors';
import { checkImageSize, imageExtension } from '../domain/validation';

const TAG: string = 'HttpClient';

interface Envelope<T> {
  code: number;
  message: string;
  data: T;
}

export interface MultipartField {
  name: string;
  value: string;
}

let authToken: string = '';
let unauthorizedHandler: (() => void) | null = null;

/** 设置当前会话令牌（后续请求自动附带 Authorization: Bearer） */
export function setAuthToken(token: string): void {
  authToken = token.length > 0 ? token : '';
}

/** 清除当前会话令牌 */
export function clearAuthToken(): void {
  authToken = '';
}

export function getAuthToken(): string {
  return authToken;
}

/** 注册 401 未认证统一回调（会话过期/被吊销时清理登录态回登录页） */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

function logInfo(msg: string): void {
  if (Config.LOG_ENABLED) {
    hilog.info(0x0000, TAG, '%{public}s', msg);
  }
}

function buildAuthHeader(header: Record<string, string>, skipAuth: boolean): void {
  if (!skipAuth && authToken.length > 0) {
    header['Authorization'] = 'Bearer ' + authToken;
  }
}

/** API 23 起可禁止系统跟随重定向，避免登录请求、令牌、上传内容转发至其他来源。 */
function disableRedirects(options: http.HttpRequestOptions): void {
  if (deviceInfo.sdkApiVersion >= 23) {
    options.maxRedirects = 0;
  }
}

function notifyUnauthorized(skipUnauthorized: boolean, code: number): void {
  const handler: (() => void) | null = unauthorizedHandler;
  if (skipUnauthorized || code === 40110 || handler === null) {
    return;
  }
  try {
    handler();
  } catch (handlerErr) {
  }
}

function parseEnvelope<T>(text: string, responseCode: number, skipUnauthorized: boolean): T {
  let env: Envelope<T>;
  try {
    env = JSON.parse(text) as Envelope<T>;
  } catch (parseErr) {
    throw new AppError('服务返回异常（HTTP ' + responseCode.toString() + '）', responseCode);
  }
  if (env.code !== 0) {
    if (responseCode === 401) {
      notifyUnauthorized(skipUnauthorized, env.code);
    }
    // 旧网关可能只返回 HTTP 状态和 detail，不含业务信封。
    throw new AppError(env.message && env.message.length > 0 ? env.message : '请求失败', env.code ?? responseCode);
  }
  return env.data;
}

export async function rawRequest<T>(method: http.RequestMethod, path: string, bodyObj?: string,
  skipAuth?: boolean, skipUnauthorized?: boolean): Promise<T> {
  if (Config.USE_MOCK || Config.BASE_ORIGIN.trim().length === 0) {
    throw new AppError('未启用网络服务，请先配置服务根地址', -1);
  }
  const req: http.HttpRequest = http.createHttp();
  const url: string = Config.BASE_URL + path;
  const noAuth: boolean = skipAuth === true;
  const noUnauthorized: boolean = skipUnauthorized === true;
  const requestToken: string = authToken;
  try {
    logInfo('--> ' + method + ' ' + url);
    const header: Record<string, string> = { 'Content-Type': 'application/json' };
    buildAuthHeader(header, noAuth);
    const options: http.HttpRequestOptions = {
      method: method,
      header: header,
      expectDataType: http.HttpDataType.STRING,
      connectTimeout: Config.CONNECT_TIMEOUT,
      readTimeout: path.startsWith('/assistant/') || path.endsWith('/guidance') ?
        Config.AI_READ_TIMEOUT : Config.READ_TIMEOUT
    };
    if (bodyObj !== undefined) {
      options.extraData = bodyObj;
    }
    disableRedirects(options);
    const resp: http.HttpResponse = await req.request(url, options);
    const text: string = resp.result as string;
    logInfo('<-- ' + resp.responseCode);
    // 旧账号在途请求的 401 不得清掉新登录的会话。
    return parseEnvelope<T>(text, resp.responseCode, noUnauthorized || requestToken !== authToken);
  } catch (err) {
    if (err instanceof AppError) {
      throw err;
    }
    throw new AppError('网络请求失败，请检查后端地址与网络连接', -1);
  } finally {
    req.destroy();
  }
}

function encodeText(text: string): Uint8Array {
  const encoder: util.TextEncoder = new util.TextEncoder();
  return encoder.encodeInto(text);
}

function guessImageType(name: string): string {
  const lower: string = name.toLowerCase();
  if (lower.endsWith('.png')) {
    return 'image/png';
  }
  if (lower.endsWith('.webp')) {
    return 'image/webp';
  }
  if (lower.endsWith('.gif')) {
    return 'image/gif';
  }
  if (lower.endsWith('.bmp')) {
    return 'image/bmp';
  }
  return 'image/jpeg';
}

function readFileBytes(uri: string, headerOnly: boolean = false): Uint8Array {
  let file: fs.File | null = null;
  try {
    file = fs.openSync(uri, fs.OpenMode.READ_ONLY);
    const size: number = fs.statSync(file.fd).size;
    checkImageSize(size);
    const buffer: ArrayBuffer = new ArrayBuffer(headerOnly ? Math.min(12, size) : size);
    const readBytes: number = fs.readSync(file.fd, buffer);
    if (readBytes !== buffer.byteLength) {
      throw new AppError('读取照片失败，请重新选择', -3);
    }
    return new Uint8Array(buffer);
  } catch (err) {
    if (err instanceof AppError) {
      throw err;
    }
    throw new AppError('读取照片失败，请重新选择', -3);
  } finally {
    if (file !== null) {
      try {
        fs.closeSync(file);
      } catch (closeErr) {
      }
    }
  }
}

/** 选图即检查，不把超大文件载入内存；批量选择时保留合规项并逐张提示。 */
export function appendPickedImages(photos: UploadDraftFile[], uris: string[], prefix: string): string {
  const errors: string[] = [];
  for (let i = 0; i < uris.length && photos.length < Config.MAX_IMAGES; i++) {
    try {
      const ext: string = imageExtension(readFileBytes(uris[i], true));
      photos.push({ uri: uris[i], name: prefix + '_' + (photos.length + 1).toString() + ext });
    } catch (err) {
      errors.push('第' + (i + 1).toString() + '张：' + (err as Error).message);
    }
  }
  return errors.join('\n');
}

function buildMultipartBody(fieldParts: MultipartField[], files: UploadDraftFile[],
  fileField: string, boundary: string): ArrayBuffer {
  const chunks: Uint8Array[] = [];
  for (let i = 0; i < fieldParts.length; i++) {
    const part: MultipartField = fieldParts[i];
    chunks.push(encodeText('--' + boundary + '\r\nContent-Disposition: form-data; name="' +
      part.name + '"\r\n\r\n' + part.value + '\r\n'));
  }
  for (let i = 0; i < files.length; i++) {
    const item: UploadDraftFile = files[i];
    const bytes: Uint8Array = readFileBytes(item.uri);
    const filename: string = fileField + '_' + (i + 1).toString() + imageExtension(bytes);
    chunks.push(encodeText('--' + boundary + '\r\nContent-Disposition: form-data; name="' +
      fileField + '"; filename="' + filename + '"\r\nContent-Type: ' + guessImageType(filename) + '\r\n\r\n'));
    chunks.push(bytes);
    chunks.push(encodeText('\r\n'));
  }
  chunks.push(encodeText('--' + boundary + '--\r\n'));
  let total: number = 0;
  for (let i = 0; i < chunks.length; i++) {
    total += chunks[i].length;
  }
  const out: Uint8Array = new Uint8Array(total);
  let pos: number = 0;
  for (let i = 0; i < chunks.length; i++) {
    out.set(chunks[i], pos);
    pos += chunks[i].length;
  }
  return out.buffer;
}

export async function postMultipart<T>(path: string, fieldParts: MultipartField[],
  files: UploadDraftFile[], fileField: string, skipUnauthorized?: boolean): Promise<T> {
  if (Config.USE_MOCK || Config.BASE_ORIGIN.trim().length === 0) {
    throw new AppError('未启用网络服务，请先配置服务根地址', -1);
  }
  const boundary: string = '----CampusHazard' + Date.now().toString();
  const noUnauthorized: boolean = skipUnauthorized === true;
  let body: ArrayBuffer = new ArrayBuffer(0);
  try {
    body = buildMultipartBody(fieldParts, files, fileField, boundary);
  } catch (err) {
    if (err instanceof AppError) {
      throw err;
    }
    throw new AppError('读取照片失败，请重新选择', -3);
  }
  const req: http.HttpRequest = http.createHttp();
  const url: string = Config.BASE_URL + path;
  const requestToken: string = authToken;
  try {
    logInfo('--> MULTIPART ' + url + ' files=' + files.length);
    const header: Record<string, string> = {
      'Content-Type': 'multipart/form-data; boundary=' + boundary
    };
    buildAuthHeader(header, false);
    const options: http.HttpRequestOptions = {
      method: http.RequestMethod.POST,
      header: header,
      extraData: body,
      expectDataType: http.HttpDataType.STRING,
      connectTimeout: Config.CONNECT_TIMEOUT,
      readTimeout: Config.AI_READ_TIMEOUT
    };
    disableRedirects(options);
    const resp: http.HttpResponse = await req.request(url, options);
    const text: string = resp.result as string;
    logInfo('<-- ' + resp.responseCode);
    return parseEnvelope<T>(text, resp.responseCode, noUnauthorized || requestToken !== authToken);
  } catch (err) {
    if (err instanceof AppError) {
      throw err;
    }
    throw new AppError('提交失败，请检查后端地址与网络连接', -1);
  } finally {
    req.destroy();
  }
}

/** 判断图片是否为 mock 占位图 */
export function isMockImage(filePath: string): boolean {
  return filePath.startsWith('mock-image/');
}
