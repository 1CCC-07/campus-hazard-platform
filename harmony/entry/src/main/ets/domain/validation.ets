/**
 * 业务校验常量与函数：错误文案与 backend/app/services.py 保持一致。
 */
import { Config } from '../common/Config';
import { AppError } from './errors';

export function checkDescription(description: string): string {
  const text: string = description.trim();
  if (text.length === 0) {
    throw new AppError('请填写隐患描述', 40005);
  }
  if (text.length > Config.MAX_DESC_LEN) {
    throw new AppError('隐患描述不能超过 ' + Config.MAX_DESC_LEN.toString() + ' 字', 40006);
  }
  return text;
}

export function checkLocation(location: string): string {
  const text: string = location.trim();
  if (text.length > Config.MAX_LOCATION_LEN) {
    throw new AppError('位置补充不能超过 ' + Config.MAX_LOCATION_LEN.toString() + ' 字', 40007);
  }
  return text;
}

export function checkImageCount(count: number, forRectify: boolean): void {
  if (forRectify) {
    if (count < 1) {
      throw new AppError('请至少上传 1 张整改后照片', 40023);
    }
    if (count > Config.MAX_IMAGES) {
      throw new AppError('最多上传 ' + Config.MAX_IMAGES.toString() + ' 张整改后照片', 40024);
    }
    return;
  }
  if (count > Config.MAX_IMAGES) {
    throw new AppError('最多上传 ' + Config.MAX_IMAGES.toString() + ' 张图片', 40008);
  }
}

/** 与服务端 validate_uploads 一致：先限制大小再分配文件内存。 */
export function checkImageSize(size: number): void {
  if (!Number.isInteger(size) || size <= 0) {
    throw new AppError('照片为空或无法读取，请重新选择', 40012);
  }
  if (size > 8 * 1024 * 1024) {
    throw new AppError('照片超过 8 MB，请压缩后重新选择', 40013);
  }
}

/** 以实际文件头而非相册 URI 后缀确定上传格式，避免将 HEIC 等误标为 JPEG。 */
export function imageExtension(bytes: Uint8Array): string {
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
    return '.jpg';
  }
  if (bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47 &&
    bytes[4] === 13 && bytes[5] === 10 && bytes[6] === 26 && bytes[7] === 10) {
    return '.png';
  }
  if (bytes[0] === 0x47 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x38 &&
    (bytes[4] === 0x37 || bytes[4] === 0x39) && bytes[5] === 0x61) {
    return '.gif';
  }
  if (bytes[0] === 0x52 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x46 &&
    bytes[8] === 0x57 && bytes[9] === 0x45 && bytes[10] === 0x42 && bytes[11] === 0x50) {
    return '.webp';
  }
  if (bytes[0] === 0x42 && bytes[1] === 0x4d) {
    return '.bmp';
  }
  throw new AppError('不支持此照片格式（如 HEIC），请转为 JPG 或 PNG', 40014);
}

export function checkNote(note: string): string {
  const text: string = note.trim();
  if (text.length === 0) {
    throw new AppError('请填写整改说明', 40021);
  }
  if (text.length > Config.MAX_DESC_LEN) {
    throw new AppError('整改说明不能超过 ' + Config.MAX_DESC_LEN.toString() + ' 字', 40022);
  }
  return text;
}

export function checkComment(content: string): string {
  const text: string = content.trim();
  if (text.length === 0) {
    throw new AppError('补充说明不能为空', 40041);
  }
  if (text.length > Config.MAX_DESC_LEN) {
    throw new AppError('补充说明不能超过 ' + Config.MAX_DESC_LEN.toString() + ' 字', 40042);
  }
  return text;
}

export function checkRejectRemark(remark: string): string {
  const text: string = remark.trim();
  if (text.length === 0) {
    throw new AppError('驳回时必须填写驳回原因', 40032);
  }
  if (text.length > Config.MAX_DESC_LEN) {
    throw new AppError('验收意见不能超过 ' + Config.MAX_DESC_LEN.toString() + ' 字', 40033);
  }
  return text;
}

export function checkDispatchHours(hours: number): number {
  if (!Number.isInteger(hours) || hours < 1 || hours > 720) {
    throw new AppError('处置时限必须为 1–720 小时的整数', 40052);
  }
  return hours;
}

export function checkDepartment(department: string): string {
  const text: string = department.trim();
  if (text.length > 50) {
    throw new AppError('责任部门名称不能超过 50 字', 40054);
  }
  return text;
}
