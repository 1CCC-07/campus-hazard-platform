use std::ffi::OsStr;
use tauri::Url;

const INVALID: &str = "--backend 只接受 HTTP(S) 服务根地址，不能包含凭据、路径、查询或片段";

fn parse_origin(raw: &str) -> Result<String, &'static str> {
    let (_, authority) = raw.split_once("://").ok_or(INVALID)?;
    let authority = authority.strip_suffix('/').unwrap_or(authority);
    if authority.is_empty()
        || authority.contains(['/', '\\', '@', '?', '#'])
        || raw.chars().any(|c| c.is_control() || c.is_whitespace())
    {
        return Err(INVALID);
    }
    let url = Url::parse(raw).map_err(|_| INVALID)?;
    if !matches!(url.scheme(), "http" | "https") || !url.has_host() || url.port() == Some(0) {
        return Err(INVALID);
    }
    Ok(url.origin().ascii_serialization())
}

pub fn select_backend(
    args: impl IntoIterator<Item = impl AsRef<OsStr>>,
) -> Result<String, &'static str> {
    let mut origin = None;
    for arg in args {
        let arg = arg.as_ref().to_str().ok_or(INVALID)?;
        if let Some(value) = arg.strip_prefix("--backend=") {
            if origin.is_some() {
                return Err("请只指定一个后端服务");
            }
            origin = Some(parse_origin(value)?);
        }
    }
    origin.ok_or("启动时必须使用 --backend=服务根地址")
}

pub fn profile_name(origin: &str) -> String {
    // 将规范化的协议、主机、端口转换为 Windows 文件名安全字符，避免不同源共用会话。
    origin
        .replace("://", "-")
        .replace('_', "__")
        .replace(':', "_c")
        .replace('.', "_d")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn has_no_default_service() {
        assert!(select_backend(std::iter::empty::<&str>()).is_err());
        assert!(select_backend(["--backend"]).is_err());
        assert!(select_backend(["--backend="]).is_err());
    }

    #[test]
    fn refuses_relative_addresses() {
        assert!(select_backend(["--backend=/api/v1"]).is_err());
        assert!(select_backend(["--backend=../"]).is_err());
    }

    #[test]
    fn escapes_profile_separators_without_collisions() {
        assert_ne!(profile_name(":"), profile_name("_c"));
        assert_ne!(profile_name("."), profile_name("_d"));
    }
}
