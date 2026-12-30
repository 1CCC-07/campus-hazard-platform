//! 加载内嵌的 web/；服务根地址由启动程序显式指定。

mod backend;

use tauri::{Manager, WebviewWindowBuilder};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let config = app.config().app.windows[0].clone();
            let origin = backend::select_backend(std::env::args_os().skip(1))?;

            // 前端从内嵌资源加载，按运行时选定的后端源隔离会话和草稿。
            let profile = app
                .path()
                .app_local_data_dir()?
                .join(backend::profile_name(&origin));
            let encoded = serde_json::to_string(&origin)?;
            WebviewWindowBuilder::from_config(app, &config)?
                .data_directory(profile)
                .initialization_script(format!("window.CH_BACKEND = {encoded};"))
                .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
